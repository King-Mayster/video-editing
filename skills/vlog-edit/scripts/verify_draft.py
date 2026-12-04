"""Verify a vlog-edit CapCut draft against its EDL and the hash snapshot. PASS/FAIL per check.

verify_draft.py <draft-dir>                # right after capcut_draft.py
verify_draft.py <draft-dir> --after-open   # after the creator opened, edited and saved it in CapCut
"""

import argparse
import copy
import itertools
import json
import math
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from capcut_draft import (
    apply_staging,
    bounce,
    capcut_view,
    check_staged,
    pack_overlays,
    CACHE,
    FPS,
    LABEL_FONT,
    MAX_CLIP_GAIN,
    REQUIRED_VIDEO_REFS,
    STYLE,
    VO_LABEL,
    capcut_font,
    cc_anim,
    text_shadow,
    text_bold,
    style_json,
    dataless,
    fr,
    frame_us,
    hash_store,
    index,
    load_plain,
    lut_file,
    probe,
    route_style,
    seg_len,
    sha256,
    shift_edl,
    timeline_file,
    us,
)
from reframe import fit_frame
from reframe import frame as reframe_frame

FRAME_US = 1_000_000 / FPS
results = []
SNAP = {}


def check(name, ok, detail=""):
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ""))


def info(name, detail):
    print(f"INFO  {name}  — {detail}")


def lufs(f, a=0.0, b=None):
    win = ["-ss", f"{a:.3f}", "-t", f"{b - a:.3f}"] if b is not None else []
    r = subprocess.run(["ffmpeg", "-v", "info", "-nostats", *win, "-i", str(f), "-map", "0:a", "-af", "ebur128", "-f", "null", "-"],
                       capture_output=True, text=True).stderr
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", r)[-1])


def verify_mix(j, edl, render):
    """F41: offline bounce of what CapCut will play vs the render. Same windows as e2e step 6 (raw vs nearest VO)."""
    if not Path(render).is_file():
        check("--render: the render file exists", False, str(render))
        return
    wav = Path(render).with_suffix(".draft-bounce.wav")
    bounce(j, wav)
    i_d, i_r = lufs(wav), lufs(render)
    check("draft bounce integrated LUFS within 1 dB of the render (F41)", abs(i_d - i_r) <= 1, f"draft {i_d} vs render {i_r}; {wav}")
    rows, ok = [], True
    vo = edl.get("voiceover", [])
    for s in [s for s in edl["segments"] if s.get("role") == "raw" and vo]:
        a, b = s["t"], s["t"] + (s["end"] - s["start"]) / s.get("speed", 1.0)
        nb = [v for v in vo if v["t"] + v["dur"] <= a + 0.5][-1:] + [v for v in vo if v["t"] >= b - 0.5][:1]
        over = [lufs(f, a, b) - max(lufs(f, v["t"], v["t"] + v["dur"]) for v in nb) for f in (wav, render)]
        ok &= abs(over[0] - over[1]) <= 1
        rows.append(f"{s['id']} {over[0]:+.1f}/{over[1]:+.1f}")
    check("each raw beat over its nearest VO: draft within 1 dB of the render (draft/render)", ok, ", ".join(rows) or "no raw beats")


def overlay_pairs(j, I, edl, mine=lambda sg: True):
    """M1/M2/M7: (draft segment, EDL overlay) pairs per lane, from the writer's own packing. Returns (pairs, problems, lanes)."""
    over_e = sorted((s for s in edl["segments"] if s["track"] == "overlay"), key=lambda s: (s.get("z", 0), s["t"]))
    lanes = pack_overlays(over_e) if over_e else []
    vtracks = [t for t in j["tracks"] if t["type"] == "video"]
    pairs, bad = [], []
    n_lanes = max(lanes, default=-1) + 1
    # our lanes are the LAST n_lanes video tracks: the writer appends them after every base track in append mode (M6), where the
    # base may already carry overlay tracks of the creator's own; in a fresh draft that is simply vtracks[1:]
    otracks = vtracks[len(vtracks) - n_lanes:] if n_lanes else []
    if len(vtracks) < 1 + n_lanes:
        bad.append(f"{len(vtracks)} video tracks, need main + {n_lanes} lane(s)")
    for L in range(n_lanes):
        want = sorted((s for s, l in zip(over_e, lanes) if l == L), key=lambda s: fr(s["t"]))
        got = sorted((sg for sg in otracks[L]["segments"] if mine(sg)), key=lambda g: g["target_timerange"]["start"]) if L < len(otracks) else []
        if len(got) != len(want):
            bad.append(f"track {L + 2}: {len(got)} segments vs {len(want)} in the EDL's lane")
        for g, e in zip(got, want):
            if abs(g["target_timerange"]["start"] - frame_us(fr(e["t"]))) > 1 or I[g["material_id"]][1].get("path") != e["src"]:
                bad.append(f"track {L + 2}: {e['id']} expected at {e['t']:.3f}s ({Path(e['src']).name}), draft has {g['target_timerange']['start'] / 1e6:.3f}s "
                           f"({Path(I[g['material_id']][1].get('path', '')).name})")
            pairs.append((g, e))
        spans = [(g["target_timerange"]["start"], g["target_timerange"]["start"] + g["target_timerange"]["duration"]) for g in got]
        if any(b[0] < a[1] for a, b in zip(spans, spans[1:])):
            bad.append(f"track {L + 2}: two segments overlap")
    if len([sg for t in otracks for sg in t["segments"] if mine(sg)]) != len(over_e):
        bad.append(f"{len([sg for t in otracks for sg in t['segments'] if mine(sg)])} overlay segments in the draft vs {len(over_e)} in the EDL")
    return pairs, bad, n_lanes


def verify_append(j, I, app, at_us):
    base = load_plain(timeline_file(Path(app["base"])))
    BI = index(base)
    out = {sg["id"]: (t["type"], sg) for t in j["tracks"] for sg in t["segments"]}
    canon = lambda x: json.dumps(x, sort_keys=True, ensure_ascii=False)
    diff, missing, grade = [], [], []
    for t in base["tracks"]:
        for sg in t["segments"]:
            if sg["target_timerange"]["start"] >= at_us - FRAME_US / 2:
                if sg["id"] in out:
                    diff.append(f"{sg['id'][:8]} (starts after at, should be dropped)")
                continue
            if sg["id"] not in out:
                missing.append(sg["id"][:8])
                continue
            ty, og = out[sg["id"]]
            a, b = copy.deepcopy(sg), copy.deepcopy(og)
            if ty in ("adjust", "effect", "filter") and a["target_timerange"] != b["target_timerange"]:
                grade.append(f"{ty} {a['target_timerange']['duration'] / 1e6:.1f}s→{b['target_timerange']['duration'] / 1e6:.1f}s")
                a["target_timerange"] = b["target_timerange"]
            a["track_render_index"] = b["track_render_index"]
            if canon(a) != canon(b):
                diff.append(sg["id"][:8])
                continue
            for mid in [sg["material_id"], *sg["extra_material_refs"]]:
                if mid in BI and (mid not in I or canon(BI[mid][1]) != canon(I[mid][1])):
                    diff.append(f"{sg['id'][:8]}:material {mid[:8]}")
    kept = sum(1 for t in base["tracks"] for sg in t["segments"] if sg["target_timerange"]["start"] < at_us - FRAME_US / 2)
    check(
        f"append: the creator's part byte-identical to the base ({kept} kept segments + every material they reference)",
        not diff and not missing,
        ", ".join((diff + missing)[:6]),
    )
    check("append: base draft folder unchanged by the write", app.get("base_tree_unchanged", False))
    if grade:
        info("append", f"the creator's grade layer extended to the new end: {', '.join(grade)}")


def verify_features(j, I, edl, vtracks, segs, texts, mine=lambda sg: True):
    emain = sorted([x for x in edl["segments"] if x["track"] == "main"], key=lambda x: x["t"])
    talk = [(sg, e) for sg, e in zip(segs, emain) if e.get("role") in ("talk", "hang", "reflection")]
    off = [
        f"{e['id']}:{sg['volume']:.3f}≠{min(e.get('volume', 1.0), MAX_CLIP_GAIN):.3f}"
        for sg, e in talk
        if abs(sg["volume"] - min(e.get("volume", 1.0), MAX_CLIP_GAIN)) > 1e-6
        or abs(sg["last_nonzero_volume"] - (min(e.get("volume", 1.0), MAX_CLIP_GAIN) or 1.0)) > 1e-6
    ]
    boosted = sum(1 for _, e in talk if e.get("volume", 1.0) > 1.0)
    check(
        "talk segments: draft clip volume == EDL volume (clamped to 10.0 = +20 dB)",
        not off,
        ", ".join(off[:6]) or f"{len(talk)} talk, {boosted} boosted",
    )
    over_e = [s for s in edl["segments"] if s["track"] == "overlay"]
    pairs, bad_o, n_lanes = overlay_pairs(j, I, edl, mine)
    check("overlay segments == EDL, packed per lane in (z, t) order: one track per lane, no overlap within a track, every overlay placed once (M1/M2)",
          not bad_o and len(pairs) == len(over_e), "; ".join(bad_o[:5]) or f"{len(over_e)} overlays on {n_lanes} track(s)")
    loud = [e["id"] for sg, e in pairs if abs(sg["volume"] - e.get("volume", 1.0)) > 1e-6]
    check("overlay volumes match EDL (muted cutaways stay muted)", not loud, ", ".join(loud))

    want = [
        (i, x)
        for i, s in enumerate(sorted([s for s in edl["segments"] if s["track"] == "main"], key=lambda s: s["t"]))
        for x in edl.get("transitions", [])
        if x["after"] == s["id"]
    ]
    got = {i: [I[r][1] for r in sg["extra_material_refs"] if I[r][0] == "transitions"] for i, sg in enumerate(segs)}
    bad = [
        f"{x['after']}:{x['name']}"
        for i, x in want
        if len(got[i]) != 1 or got[i][0]["name"] != x["name"] or got[i][0]["duration"] != us(x["dur"]) or not got[i][0].get("effect_id")
    ]
    extra = sum(len(v) for v in got.values()) - len(want)
    check(
        "transitions on the right outgoing segment, name/duration/effect_id set", not bad and extra == 0, ", ".join(bad) or f"{len(want)}"
    )

    bad = []
    for sg, x in zip(sorted(texts, key=lambda s: s["target_timerange"]["start"]), sorted(edl.get("text", []), key=lambda x: x["t"])):
        anims = [a for r in sg["extra_material_refs"] if I[r][0] == "material_animations" for a in I[r][1]["animations"]]
        names = {(a["type"], a["name"]) for a in anims}
        exp = {(k, cc_anim(x, k)) for k in ("in", "out") if cc_anim(x, k)}
        if names != exp or any(not a.get("resource_id") or a["duration"] > sg["target_timerange"]["duration"] for a in anims):
            bad.append(x["id"])
        m = I[sg["material_id"]][1]
        if (
            m["text_color"].lower() != x.get("color", "#F5CE0A").lower()
            or m["font_path"] != capcut_font(x["kind"])["path"]
            or m["font_resource_id"] != capcut_font(x["kind"])["resource_id"]
        ):
            bad.append(f"{x['id']}:style")
    check("text animations = EDL (resource ids set, fit the text) + locked font/colour", not bad, ", ".join(bad))

    auds = [
        (I[sg["material_id"]][1], sg)
        for t in j["tracks"]
        if t["type"] == "audio" and t.get("name") != "VO"
        for sg in t["segments"]
        if mine(sg)
    ]
    music = [(m, sg) for m, sg in auds if m["type"] == "music"]
    sounds = [(m, sg) for m, sg in auds if m["type"] in ("sound", "extract_music")]
    check(
        "music / sfx segment counts == EDL",
        len(music) == len(edl.get("music", [])) and len(sounds) == len(edl.get("sfx", [])),
        f"music {len(music)}/{len(edl.get('music', []))}, sfx {len(sounds)}/{len(edl.get('sfx', []))}",
    )
    missing = [m["path"] for m, _ in auds if not Path(m["path"]).is_file() or Path(m["path"]).stat().st_size == 0]
    check("every audio path exists (cached library mp3)", not missing, "; ".join(missing))
    ids_ok = {m["music_id"] for m, _ in music} == {x.get("capcut_music_id") or "" for x in edl.get("music", [])} and {
        m["effect_id"] for m, _ in sounds if m["type"] == "sound"
    } == {x.get("capcut_resource_id") or "" for x in edl.get("sfx", []) if not (STYLE["short"] and not x.get("capcut_resource_id"))}
    check("library ids carried (music_id / sound effect_id)", ids_ok)

    sfx_e = {x["id"]: x for x in edl.get("sfx", [])}
    want = {}
    for x in edl.get("text", []):
        for sid in x.get("sfx", []):
            if x.get("anim_in") and round(sfx_e[sid]["t"] * FPS) == round(x["t"] * FPS):
                want[round(sfx_e[sid]["t"] * FPS)] = x
    bad = []
    for m, sg in sounds:
        x = want.get(round(sg["target_timerange"]["start"] * FPS / 1e6))
        if x is None:
            continue
        dur = sg["target_timerange"]["duration"] / 1e6
        tsg = next(t for t in texts if round(t["target_timerange"]["start"] * FPS / 1e6) == round(x["t"] * FPS))
        ain = next(
            a["duration"]
            for r in tsg["extra_material_refs"]
            if I[r][0] == "material_animations"
            for a in I[r][1]["animations"]
            if a["type"] == "in"
        )
        rule = SNAP.get("type_sfx") or {"fixed_s": None, "tail_s": 0.2}
        want_len = rule["fixed_s"] or ain / 1e6 + rule["tail_s"]
        if abs(dur - min(want_len, probe(m["path"])["duration"])) > 1.5 / FPS:
            bad.append(f"{m['name'][:20]}@{sg['target_timerange']['start'] / 1e6:.1f}s={dur:.2f}s")
    check(
        "type-on SFX trimmed per the style rule (in-animation + tail, or the job's fixed length)",
        not bad,
        ", ".join(bad[:6]) or f"{len(want)} trimmed",
    )

    bad = []
    beds = sorted(music, key=lambda x: x[1]["target_timerange"]["start"])
    for (m, sg), e in zip(beds, sorted(edl.get("music", []), key=lambda x: x["t"])):
        kfs = [k for kf in sg["common_keyframes"] if kf["property_type"] == "KFTypeVolume" for k in kf["keyframe_list"]]
        offs = [k["time_offset"] for k in kfs]
        lo, hi = sg["source_timerange"]["start"], sg["source_timerange"]["start"] + sg["source_timerange"]["duration"]
        if any(b <= a for a, b in itertools.pairwise(offs)) or any(not lo <= o <= hi for o in offs):
            bad.append(f"{m['name']}: offsets not monotonic/in range")
        if e.get("duck_under_speech_db") is not None:
            vals = [k["values"][0] for k in kfs]
            depths = [
                10 ** (d / 20) for d in [e["duck_under_speech_db"]] + [v.get("duck_music_db", -15.0) for v in edl.get("voiceover", [])]
            ]
            if not vals or all(abs(min(vals) / max(vals) - d) > 0.01 for d in depths):
                bad.append(f"{m['name']}: duck depth {vals and min(vals) / max(vals)}")
        fades = [I[r][1] for r in sg["extra_material_refs"] if I[r][0] == "audio_fades"]
        if (e.get("fade_in") or e.get("fade_out")) and not (
            fades and fades[0]["fade_in_duration"] == us(e.get("fade_in", 0)) and fades[0]["fade_out_duration"] == us(e.get("fade_out", 0))
        ):
            bad.append(f"{m['name']}: fades")
    check("music volume keyframes monotonic, on source clock, duck depth + fades = EDL", not bad, "; ".join(bad))

    vo = [v for v in edl.get("voiceover", []) if v["vo_pending"]]
    em = edl.get("markers", [])
    if em:
        got = {(mk["time_range"]["start"], mk["title"]) for mk in (j.get("time_marks") or {}).get("mark_items", [])}
        miss = [m["title"][:30] for m in em if (frame_us(fr(m["t"])), m["title"]) not in got]
        check("EDL markers present as CapCut timeline markers", not miss, ", ".join(miss) or f"{len(em)}")
    if vo:
        marks = (j.get("time_marks") or {}).get("mark_items", [])
        starts = {mk["time_range"]["start"] for mk in marks}
        names = [t.get("name") for t in j["tracks"] if t["type"] == "audio" and not t["segments"]]
        bad = [v["id"] for v in vo if frame_us(fr(v["t"])) not in starts or VO_LABEL not in names]
        for v in vo:
            T = v["t"] + v["dur"] / 2
            for m, sg in music:
                st, du = sg["target_timerange"]["start"] / 1e6, sg["target_timerange"]["duration"] / 1e6
                kfs = [k for kf in sg["common_keyframes"] if kf["property_type"] == "KFTypeVolume" for k in kf["keyframe_list"]]
                if not st <= T <= st + du or not kfs:
                    continue
                o = sg["source_timerange"]["start"] + (T - st) * 1e6
                pts = [(k["time_offset"], k["values"][0]) for k in kfs]
                g = next((a[1] + (b[1] - a[1]) * (o - a[0]) / (b[0] - a[0]) for a, b in itertools.pairwise(pts) if a[0] <= o <= b[0]), None)
                if g is None or abs(g - max(p[1] for p in pts) * 10 ** (v.get("duck_music_db", -15.0) / 20)) > 0.01 * max(
                    p[1] for p in pts
                ):
                    bad.append(f"{v['id']}: music not ducked ({g})")
        check("VO slots: marker at each start + named empty audio track + music ducked under it", not bad, ", ".join(bad) or f"{len(vo)}")

    if STYLE["short"]:
        verify_short(j, I, edl, segs, texts, mine)

    if edl.get("grade"):
        adj = [sg for t in j["tracks"] if t["type"] == "adjust" for sg in t["segments"]]
        main_end = segs[-1]["target_timerange"]["start"] + segs[-1]["target_timerange"]["duration"]
        luts = [I[r][1] for sg in adj for r in sg["extra_material_refs"] if I[r][1].get("type") == "lut"]
        ok = (
            len(adj) == 1
            and adj[0]["target_timerange"] == {"start": 0, "duration": main_end}
            and len(luts) == 1
            and abs(luts[0]["value"] - edl["grade"]["intensity"]) < 1e-6
            and lut_file(luts[0]).is_file()
        )
        check(
            "one adjustment layer over 100% of the main track, LUT file on disk, intensity = EDL",
            ok,
            luts and f"{lut_file(luts[0]).name} @ {luts[0]['value']}",
        )


def verify_short(j, I, edl, segs, texts, mine=lambda sg: True):
    """F34-F38 + recorded VO (F27): canvas, framing == reframe.py, VO track, text per kind on its own track, photos."""
    cc = j["canvas_config"]
    g = math.gcd(edl["width"], edl["height"])
    ratio = f"{edl['width'] // g}:{edl['height'] // g}"
    check(
        f"canvas = EDL ({ratio})",
        (cc["width"], cc["height"], cc["ratio"]) == (edl["width"], edl["height"], ratio),
        f"{cc['width']}x{cc['height']} {cc['ratio']}",
    )
    bad = []
    for sg, e in zip(segs, sorted([x for x in edl["segments"] if x["track"] == "main"], key=lambda x: x["t"])):
        m = I[sg["material_id"]][1]
        want = reframe_frame(m["width"], m["height"], edl["width"], edl["height"], e.get("scale", 1.0), e.get("reframe_x", 0.0))
        if e.get("fit"):
            want = fit_frame(m["width"], m["height"], edl["width"], edl["height"], 1.0 if e["fit"] is True else float(e["fit"]),
                             e.get("reframe_x", 0.0))
            if not any(I.get(r, (None, {}))[0] == "canvases" and I[r][1].get("type") == "canvas_blur" for r in sg["extra_material_refs"]):
                bad.append(f"{e['id']}: fit but no canvas_blur")
        got = sg["clip"]
        k = e.get("speed", 1.0)
        if abs(sg.get("speed", 1.0) - k) > 1e-6 or abs(sg["source_timerange"]["duration"] - sg["target_timerange"]["duration"] * k) > FRAME_US * k:
            bad.append(f"{e['id']}: speed {sg.get('speed')} src {sg['source_timerange']['duration']} vs EDL speed {k}")
        if (
            abs(got["scale"]["x"] - want["capcut_scale"]) > 1e-3
            or abs(got["scale"]["y"] - want["capcut_scale"]) > 1e-3
            or abs(got["transform"]["x"] - want["capcut_x"]) > 1e-3
            or got["transform"]["y"] != 0.0
        ):
            bad.append(
                f"{e['id']}: {got['scale']['x']:.3f}/{got['transform']['x']:.3f} vs {want['capcut_scale']:.3f}/{want['capcut_x']:.3f}"
            )
    rects = [x for x in sorted((x for x in edl["segments"] if x["track"] == "overlay"), key=lambda x: x["t"]) if x.get("rect")]
    if rects:
        from reframe import rect_frame
        pairs, _, _ = overlay_pairs(j, I, edl, mine)
        eo = [e for _, e in pairs]
        ovs = [g for g, _ in pairs]
        bad_r = []
        for g_, e in pairs:
            if not e.get("rect"):
                continue
            mt = I[g_["material_id"]]
            w_ = rect_frame(mt[1]["width"], mt[1]["height"], edl["width"], edl["height"], e["rect"])
            c_ = g_["clip"]
            if (mt[0] != "videos" or mt[1].get("type") != "photo" or abs(c_["scale"]["x"] - w_["capcut_scale"]) > 1e-3
                    or abs(c_["transform"]["x"] - w_["capcut_x"]) > 1e-3 or abs(c_["transform"]["y"] - w_["capcut_y"]) > 1e-3
                    or abs(g_.get("volume", 0)) > 1e-9):
                bad_r.append(f"{e['id']}: {mt[1].get('type')} {c_['scale']['x']:.3f}/{c_['transform']} vs {w_['capcut_scale']:.3f}/{w_['capcut_x']:.3f},{w_['capcut_y']:.3f}")
        check("inset stills (rect, logo stickers): photo material, clip.scale + transform x/y == reframe.rect_frame ±1e-3, muted",
              len(ovs) == len(eo) and not bad_r, "; ".join(bad_r) or f"{len(rects)} rect still(s)")
    alph = [x for x in sorted((x for x in edl["segments"] if x["track"] == "overlay"), key=lambda x: x["t"]) if x.get("alpha")]
    if alph:  # alpha overlays. [M] UNVERIFIED until the S0 open test: that CapCut shows the alpha (this checks the draft, not CapCut)
        pairs, _, _ = overlay_pairs(j, I, edl, mine)
        eo = [e for _, e in pairs]
        ovs = [g for g, _ in pairs]
        bad_a = []
        for g_, e in pairs:
            if not e.get("alpha"):
                continue
            mt = I[g_["material_id"]]
            c_ = g_["clip"]
            if (mt[1].get("path") != e["src"] or mt[1].get("type") != ("photo" if e.get("still") else "video")
                    or abs(c_["scale"]["x"] - 1) > 1e-3 or abs(c_["transform"]["x"]) > 1e-3 or abs(c_["transform"]["y"]) > 1e-3
                    or abs(g_.get("volume", 0)) > 1e-9):
                bad_a.append(f"{e['id']}: {mt[1].get('type')} {mt[1].get('path')} scale {c_['scale']['x']:.3f} {c_['transform']}")
        check("alpha overlays (full-frame alpha movies): EDL file (capcut_src else src), video/photo material, scale 1, no transform, muted "
              "[M: CapCut transparency unverified]", len(ovs) == len(eo) and not bad_a, "; ".join(bad_a) or f"{len(alph)} alpha overlay(s)")
    import subprocess as _sp
    hb = []
    for t in j["tracks"]:
        for sg in t["segments"] if t["type"] == "video" else []:
            m_ = I[sg["material_id"]][1]
            if m_.get("type") == "video" and m_.get("path") and Path(m_["path"]).is_file():
                tr = _sp.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=color_transfer", "-of", "csv=p=0",
                              m_["path"]], capture_output=True, text=True).stdout.strip().strip(",")
                want_m = 4 if tr == "arib-std-b67" and STYLE.get("talk") else (sg.get("hdr_settings") or {}).get("mode")
                if (sg.get("hdr_settings") or {}).get("mode") != want_m:
                    hb.append(f"{Path(m_['path']).name}: mode {(sg.get('hdr_settings') or {}).get('mode')}")
    if STYLE.get("talk"):
        check("HLG sources carry hdr_settings mode 4 (as CapCut writes on import; F39)", not hb, ", ".join(sorted(set(hb))[:5]))
    check(
        "every segment's clip.scale / transform.x == reframe.py (fill × EDL scale, reframe_x) ±1e-3; speed + source length == EDL speed",
        not bad,
        "; ".join(bad[:6]) or f"{len(segs)}",
    )
    stills = {x["src"] for x in edl["segments"] if x.get("still")}
    photos = {m["path"] for m in j["materials"]["videos"] if m["type"] == "photo"}
    check(
        "stills are photo materials, files on disk",
        photos == stills and all(Path(p).is_file() for p in photos),
        f"{len(photos)} photo / {len(stills)} still",
    )
    # raw beats whose audio rides an sfx clip (pre-limited and/or picture override): video muted + that audio at the
    # raw's start, from the same file
    mains = sorted([x for x in edl["segments"] if x["track"] == "main"], key=lambda x: x["t"])
    sfx_by = {x["id"]: x for x in edl.get("sfx", [])}
    auds = [sg for t in j["tracks"] if t["type"] == "audio" for sg in t["segments"]]
    bad = []
    for sg, e in zip(segs, mains):
        if not e.get("audio_sfx"):
            continue
        x = sfx_by.get(e["audio_sfx"])
        hit = x and any(I[a["material_id"]][1].get("path") == x["path"] and abs(a["target_timerange"]["start"] - e["t"] * 1e6) <= FRAME_US
                        for a in auds)
        if sg["volume"] != 0 or not hit:
            bad.append(f"{e['id']}: video volume {sg['volume']}, audio {'found' if hit else 'MISSING'}")
    check(
        "raw beats with split audio: video segment muted + their audio clip on an audio track at the raw's start",
        not bad,
        "; ".join(bad) or f"{sum(1 for e in mains if e.get('audio_sfx'))}",
    )
    rec = sorted([v for v in edl.get("voiceover", []) if not v["vo_pending"]], key=lambda v: v["t"])
    vt = [t for t in j["tracks"] if t["type"] == "audio" and t.get("name") == "VO"]
    got = sorted((sg for t in vt for sg in t["segments"]), key=lambda sg: sg["target_timerange"]["start"])
    bad = [
        v["id"]
        for v, sg in zip(rec, got)
        if abs(sg["target_timerange"]["start"] - v["t"] * 1e6) > FRAME_US
        or abs(sg["target_timerange"]["duration"] - v["dur"] * 1e6) > FRAME_US
        or abs(sg["source_timerange"]["start"] - v.get("src_in", 0.0) * 1e6) > 1
        or I[sg["material_id"]][1]["path"] != v["path"]
        or not Path(v["path"]).is_file()
    ]
    check(
        "recorded VO on the 'VO' track == voiceover[] (start/length ±1 frame, src_in, file on disk)",
        len(got) == len(rec) and not bad,
        ", ".join(bad) or f"{len(got)} vs {len(rec)}",
    )
    bad = []
    for kind in dict.fromkeys(x["kind"] for x in edl.get("text", [])):
        want = sorted((x for x in edl["text"] if x["kind"] == kind), key=lambda x: x["t"])
        tr = [t for t in j["tracks"] if t["type"] == "text" and t.get("name") == kind]
        got = sorted((sg for t in tr for sg in t["segments"]), key=lambda sg: sg["target_timerange"]["start"])
        if len(tr) != 1 or len(got) != len(want):
            bad.append(f"{kind}: {len(tr)} tracks, {len(got)}/{len(want)}")
            continue
        for x, sg in zip(want, got):
            content = json.loads(I[sg["material_id"]][1]["content"])["text"]
            if (
                abs(sg["target_timerange"]["start"] - frame_us(fr(x["t"]))) > FRAME_US
                or abs(sg["target_timerange"]["start"] + sg["target_timerange"]["duration"] - frame_us(fr(x["t"] + x["dur"]))) > FRAME_US
                or content != x["content"]
            ):
                bad.append(x["id"])
    check(
        "captions / lockup: one text track per kind, count + in/out ±1 frame + content (emoji intact) == EDL", not bad, ", ".join(bad[:8])
    )
    kinds = [k for k in dict.fromkeys(x["kind"] for x in edl.get("text", [])) if text_shadow(k) is not None]
    if kinds:
        bad = []
        for t in j["tracks"]:
            if t["type"] == "text" and t.get("name") in kinds:
                want = text_shadow(t["name"])
                for sg in t["segments"]:
                    m = I[sg["material_id"]][1]
                    sh = json.loads(m["content"])["styles"][0].get("shadows") or []
                    if (m["has_shadow"] != (want["alpha"] > 0) or bool(sh) != (want["alpha"] > 0)
                            or (want["alpha"] > 0 and (abs(m["shadow_alpha"] - want["alpha"]) > 1e-6 or abs(sh[0]["alpha"] - want["alpha"]) > 1e-6))):
                        bad.append(f"{t['name']}:{m['has_shadow']}/{m['shadow_alpha']}/{len(sh)} shadows")
        check("text shadow per kind == style + job override, material flag and content shadows[] (none where the style says "
              "shadow_alpha 0 or shadow_px 0)", not bad, ", ".join(bad[:6]) or ", ".join(f"{k} {text_shadow(k)['alpha']}" for k in kinds))
    bad, ekinds = [], {x["kind"] for x in edl.get("text", [])}
    for t in j["tracks"]:
        for sg in [sg for sg in t["segments"] if mine(sg)] if t["type"] == "text" and t.get("name") in ekinds else []:
            m = I[sg["material_id"]][1]
            st = style_json()["text"].get(t["name"], {})
            border = m["border_color"] != ""
            if json.loads(m["content"])["styles"][0].get("bold") != text_bold(t["name"], capcut_font(t["name"])["title"]) or (
                    "stroke_px" in st and border != (st["stroke_px"] > 0)):
                bad.append(f"{t['name']}: bold {json.loads(m['content'])['styles'][0].get('bold')} border '{m['border_color']}'")
    check("text weight per kind == style variation (CapCut bold only for Bold/ExtraBold/Black on a non-heavy font) and border "
          "on only where stroke_px > 0", not bad, ", ".join(sorted(set(bad))[:6]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("draft", type=Path)
    ap.add_argument("--after-open", action="store_true")
    ap.add_argument("--render", type=Path, help="the render of the same EDL: bounce the draft's audio and compare (F41)")
    a = ap.parse_args()
    d = a.draft.resolve()

    snaps = sorted(CACHE.glob("capcut-hashes-*.json"))
    global SNAP
    snap = next((s for s in (json.loads(p.read_text()) for p in reversed(snaps)) if s["draft_dir"] == str(d)), None)
    SNAP = snap or {}
    LABEL_FONT.clear()
    LABEL_FONT.update(SNAP.get("label_font") or {})
    check("hash snapshot found", snap is not None, str(CACHE))
    if not snap:
        sys.exit(1)
    edl = capcut_view(json.loads(Path(snap["edl"]).read_text())) if snap["edl"] else None
    staging = snap.get("staging") or {}
    if edl is not None and staging.get("map"):
        apply_staging(edl, staging["map"])  # S1: the draft references the staged twins; the EDL view follows the writer's map
    gen = edl is not None
    if gen:
        STYLE.update(route_style(edl))  # the writer's own rule: a routed 16:9 draft gets the short checks too
        so = Path(snap["edl"]).resolve().parent.parent / "input/style_overrides.json"
        STYLE["overrides"] = json.loads(so.read_text()) if STYLE["short"] and so.is_file() else None
    if edl is not None and snap.get("extra_markers"):
        edl["markers"] = snap["extra_markers"]["markers"]
        info("markers", f"EDL markers + {snap['extra_markers']['file']}: {len(edl['markers'])} expected")
    app = snap.get("append")
    at_us = frame_us(fr(app["at"])) if app else 0
    if app:
        edl = shift_edl(edl, app["at"])
        info("append", f"base {app['base']} kept before {app['at']:.3f}s; EDL checks apply from there on")

    def mine(sg):
        return sg["target_timerange"]["start"] >= at_us - FRAME_US / 2

    if not gen:
        info("clone", f"copy of {snap.get('clone_of')}: EDL, gap and font-lock checks do not apply")
    drafts = d.parent

    root, tl = d / "draft_info.json", timeline_file(d)
    j = load_plain(tl)
    if a.after_open and j is None and tl.is_file():
        check("CapCut re-saved the draft (file is now encrypted — CapCut wrote it)", True, str(tl))
        j = None
    else:
        check("draft_info.json parses (authoritative timeline file)", j is not None, str(tl.relative_to(d)))
    if not a.after_open:
        check("root and Timelines/<id> draft_info.json byte-identical", root.is_file() and tl.is_file() and sha256(root) == sha256(tl))

    if j:
        I = index(j)
        vtracks = [t for t in j["tracks"] if t["type"] == "video"]
        main = vtracks[0] if vtracks else {"segments": []}
        all_main = sorted(main["segments"], key=lambda s: s["target_timerange"]["start"])
        segs = [sg for sg in all_main if mine(sg)]
        emain = sorted([s for s in edl["segments"] if s["track"] == "main"], key=lambda s: s["t"]) if gen else []
        texts = [s for t in j["tracks"] if t["type"] == "text" for s in t["segments"] if mine(s)]
        if gen and not a.after_open:
            check("main-track segment count == EDL", len(segs) == len(emain), f"{len(segs)} vs {len(emain)}")
            check("text segment count == EDL", len(texts) == len(edl.get("text", [])), f"{len(texts)} vs {len(edl.get('text', []))}")
            e_end = max(
                [s["t"] + seg_len(s) for s in edl["segments"]]
                + [x["t"] + x["dur"] for x in edl.get("text", []) + edl.get("music", [])]
                + [x["t"] + (x["dur"] if "dur" in x else probe(x["path"])["duration"]) for x in edl.get("sfx", [])]
                + [v["t"] + v["dur"] for v in edl.get("voiceover", []) if not v["vo_pending"]]
            )
            check(
                "total duration within 1 frame of EDL",
                abs(j["duration"] - e_end * 1e6) <= FRAME_US or (app and j["duration"] > e_end * 1e6),
                f"{j['duration'] / 1e6:.4f}s vs {e_end:.4f}s",
            )
            drift = [
                s["id"]
                for s, e in zip(segs, emain)
                if abs(s["target_timerange"]["duration"] - (e["end"] - e["start"]) / e.get("speed", 1.0) * 1e6) > FRAME_US
            ]
            check("every segment within 1 frame of its EDL length", not drift, ", ".join(drift))
        gaps = [
            i
            for i in range(1, len(all_main))
            if (mine(all_main[i]) or not app)
            and all_main[i]["target_timerange"]["start"]
            != all_main[i - 1]["target_timerange"]["start"] + all_main[i - 1]["target_timerange"]["duration"]
        ]
        check("main track gap-free (no µs drift at joins)", not gaps or not gen, f"joins {gaps}" if gaps else f"{len(all_main)} segments")
        missing = []
        for s in segs:
            cats = {I[r][0] for r in s["extra_material_refs"] if r in I}
            missing += [f"{s['id'][:8]}:{c}" for c in REQUIRED_VIDEO_REFS if c not in cats]
            missing += [f"{s['id'][:8]}:dangling" for r in s["extra_material_refs"] if r not in I]
        for s in texts:
            if not any(I.get(r, (None,))[0] == "material_animations" for r in s["extra_material_refs"]):
                missing.append(f"{s['id'][:8]}:text material_animations")
        check(
            "every segment's aux refs resolve (speeds/canvases/sound_channel_mappings/vocal_separations/material_animations)",
            not missing or not gen,
            ", ".join(missing[:8]),
        )
        edge = [
            f"{t['type']}:{sg['id'][:8]}"
            for t in j["tracks"]
            for sg in t["segments"]
            if sg["material_id"] not in I or any(r not in I for r in sg["extra_material_refs"])
        ]
        check("every segment on every track: material + all extra refs resolve", not edge, ", ".join(edge[:8]))
        if gen and not a.after_open:
            sep = [
                f"{t['type']}:{sg['id'][:8]}"
                for t in j["tracks"]
                for sg in t["segments"]
                if mine(sg)
                for r in sg["extra_material_refs"]
                if I.get(r, (None,))[0] == "vocal_separations" and (I[r][1].get("choice") or I[r][1].get("production_path"))
            ]
            check("no vocal separation on any clip (F40: CapCut would strip the voice)", not sep, ", ".join(sep[:8]))
            lev = [
                f"{I[r][0]}:{sg['id'][:8]}"
                for t in j["tracks"]
                for sg in t["segments"]
                if mine(sg)
                for r in sg["extra_material_refs"]
                if (I.get(r, (None,))[0] == "loudnesses" and (I[r][1].get("enable") or I[r][1].get("target_loudness") or I[r][1].get("time_range") or I[r][1].get("file_id")))
                or (I.get(r, (None,))[0] == "realtime_denoises" and I[r][1].get("is_denoise"))
            ]
            check("no loudness normalisation / noise reduction on any clip (F40b: CapCut would re-level or denoise, undoing F41)", not lev, ", ".join(lev[:8]))
        if a.render:
            verify_mix(j, json.loads(Path(snap["edl"]).read_text()), a.render)
        if gen and not a.after_open:
            verify_features(j, I, edl, vtracks, segs, texts, mine)
        if app and not a.after_open:
            verify_append(j, I, app, at_us)
        paths = [m["path"] for m in j["materials"]["videos"]]
        if not a.after_open:
            dims = []
            for m in j["materials"]["videos"]:
                q = probe(m["path"]) if Path(m["path"]).is_file() and not dataless(m["path"]) else None
                if q and (q["width"], q["height"]) != (m["width"], m["height"]):
                    dims.append(Path(m["path"]).name)
            check("video material width/height = display dims (rotation applied, as CapCut stores them)", not dims, ", ".join(dims[:8]))
        bad = [p for p in paths if not Path(p).is_file() or Path(p).stat().st_size == 0]
        check("every media path exists (spaces/non-ASCII intact)", not bad and bool(paths), "; ".join(bad) or f"{len(paths)} files")
        if staging.get("mode") == "staged" and not a.after_open:
            sdir = Path(staging["dir"])
            bad_s = check_staged(staging["map"], sdir) if sdir.parent == drafts / "_media" else [f"{sdir} is not <drafts>/_media/<job>"]
            used = {m["path"] for m in j["materials"]["videos"]} | {m["path"] for m in j["materials"].get("audios", [])}
            unstaged = sorted(p_ for p_ in used if p_ and p_ not in staging["map"].values() and p_ not in staging.get("skipped", []))
            n = sum(1 for o, s_ in staging["map"].items() if o != s_)
            differ = [b for b in bad_s if "bytes differ" in b]
            links = [b for b in bad_s if "hardlink" in b]
            rest = [b for b in bad_s if b not in differ and b not in links] + [f"not staged: {u}" for u in unstaged]
            detail = "; ".join(
                ([f"{len(differ)} rewritten since staging: " + ", ".join(b.split(":")[0] for b in differ)] if differ else [])
                + ([f"{len(links)} hardlinks of their source (staged before clonefile, S11): " + ", ".join(b.split(":")[0] for b in links[:3]) + ("…" if len(links) > 3 else "")] if links else [])
                + rest[:5]
            )
            check("staged media: every draft file lives under <drafts>/_media/<job>, is its own inode and carries its EDL source's bytes "
                  "(sha256 equal; a source rewritten in place since staging FAILS here by name) (S1/S11)",
                  not bad_s and not unstaged, detail or f"{n} staged files verified")
        elif gen and not a.after_open:
            info("staging", f"mode {staging.get('mode', 'none')}: the draft references the original paths (CapCut may ask to relink)")
        meta = json.loads((d / "draft_meta_info.json").read_text())
        reg = {e["id"]: e["file_Path"] for g in meta["draft_materials"] for e in g["value"]}
        regp = set(reg.values())
        mine_ids = {sg["material_id"] for t in j["tracks"] for sg in t["segments"] if mine(sg)}
        unlinked = [
            m["path"]
            for m in j["materials"]["videos"]
            if m["id"] in mine_ids and (reg.get(m.get("local_material_id")) if gen else m["path"] in regp and m["path"]) != m["path"]
        ]
        saver = j.get("last_modified_platform", {}).get("app_version", "0")
        if a.after_open and tuple(int(v) for v in saver.split(".")[:2]) >= (9, 5):
            info("draft_meta_info.draft_materials", f"not checked: CapCut {saver} empties it on save (an app-saved 9.5 draft has the same shape)")
        else:
            check("media registered in draft_meta_info.draft_materials + linked by local_material_id", not unlinked, "; ".join(unlinked))
        if gen:
            kinds = {fr(x["t"]): x["kind"] for x in edl.get("text", [])}
            # short form writes one text track per kind (named by kind): key by track, since two kinds can start on the
            # same frame (last caption + series tag); long form keeps the start-frame lookup
            all_kinds = {x["kind"] for x in edl.get("text", [])}
            track_of = {sg["id"]: t.get("name") for t in j["tracks"] if t["type"] == "text" for sg in t["segments"]}
            used, bad_f = set(), []
            for s_ in texts:
                m = I[s_["material_id"]][1]
                kind = track_of.get(s_["id"]) if track_of.get(s_["id"]) in all_kinds else kinds.get(round(s_["target_timerange"]["start"] * FPS / 1e6))
                want = capcut_font(kind)
                used.add(f"{kind}: {want['title']} {want['resource_id']}")
                cfont = json.loads(m["content"])["styles"][0].get("font", {}).get("path")  # what CapCut renders the run with
                if (m["font_path"] != want["path"] or cfont != want["path"] or m["font_resource_id"] != want["resource_id"]
                        or not Path(m["font_path"]).is_file()):
                    bad_f.append(f"{kind}:{Path(m['font_path']).name}")
            check(
                "text font per kind = style lock or the job's label font (CapCut's own cached library font), file on disk",
                not bad_f,
                "; ".join(bad_f) or "; ".join(sorted(used)),
            )
        check("draft_meta_info names this folder", meta["draft_fold_path"] == str(d) and meta["draft_name"] == d.name)
        info(
            "schema markers",
            f"new_version {j.get('new_version')} (seed {snap['seed']} {snap['seed_new_version']}, app {snap['seed_app_version']})",
        )

    now = hash_store(drafts, exclude=d)
    changed = sorted(k for k in snap["before"] if snap["before"][k] != now.get(k))
    rm = str(drafts / "root_meta_info.json")
    others = [c for c in changed if c != rm]
    check(f"existing drafts byte-identical to pre-write snapshot ({len(snap['before'])} files)", not others, "; ".join(others[:5]))
    if a.after_open:
        idx = json.loads(Path(rm).read_text())
        listed = any(e.get("draft_fold_path") == str(d) for e in idx.get("all_draft_store", []))
        info(
            "root_meta_info.json",
            ("changed by CapCut; " if rm in changed else "unchanged; ")
            + ("our draft IS listed in the index" if listed else "our draft is NOT in the index"),
        )
        if j:
            cur = tl.stat().st_mtime
            resaved = sha256(tl) != snap["written"]["draft_info_sha256"] or j.get("new_version") != snap["written"]["new_version"]
            check(
                "CapCut re-saved the draft (content/new_version changed since write)",
                resaved,
                f"mtime {cur:.0f} vs written {snap['written']['draft_info_mtime']:.0f}, new_version {j.get('new_version')}",
            )
    else:
        check("root_meta_info.json byte-identical", rm not in changed)

    print(f"\n{'PASS' if all(results) else 'FAIL'}  {sum(results)}/{len(results)} checks")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
