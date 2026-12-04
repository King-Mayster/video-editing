"""Talk route (9:16 talking head + noun-timed inserts, style userenv.TALK_STYLE): edit/inserts.json (LLM, word indices and asset ids
only — prompts/inserts-plan.v3.md) -> edit/edl.json + edit/pacing.json.

  assemble_talk.py <job-dir> [--inserts edit/inserts.json] [--style <name>]

Everything with a time is code. The take's WhisperX words (transcript/<take>.json, punctuation-only tokens dropped as in
assemble_short.vo_words) are the index space. Kept words = all - kills; a new jump cut starts wherever a kill sits between two
kept words or the pause between them exceeds pacing.max_pause_s; pacing.breath_s is kept each side (never into another word);
an A-roll piece under min_shot_s is merged back into a contiguous neighbour. The talk track is main (role talk, volume 1,
scale 1.0, no punch-in); every insert is a full-frame overlay at volume 0 so his voice keeps running underneath.
Insert windows: lead_s before the word -> end of until_word, else end of the phrase clamped to inserts.run_s; edges within
snap_s of a jump cut snap onto it; < join_gap_s of A-roll between two inserts joins them; snapped to 30 fps.
Captions: one chunking pass (assemble_short.chunk) over the kept words after the hook clears, over everything incl. inserts.
hook-title: frame 0 -> the first cut at/after the hook end word (violation if that cut is > 0.17 s from the word's end).
series-tag: types from the first word of style.series_phrase with a trailing cursor, held to the last frame (tail extended
into the take's own silence to reach the middle of series-tag.on_s). SFX: one keyboard tick per typed character (one built
track, work/sfx/typing-<hash>.wav, from render.reveal_at) + <= sfx_reactions.max_per_video reaction SFX at word start +
the style's measured offset, both levelled against the take's speech loudness.

Refuses (exit 1, nothing written): unknown clip / still / tag or usable index / subject / SFX name; an anchor or until word
inside a kill or out of range; until_word < word; a kind not built yet (meme_grid, paper_card, logo: P1); a meme with no
frozen file or a stale pick (run memes.py); a respell on a killed/out-of-range word; more reaction SFX than the style allows; hook end word missing or killed.
Re-runnable proof: fixtures/synthetic-talk/refusals.py.
"""

import argparse
import hashlib
import json
import math
import re
import statistics
import subprocess
import sys
from pathlib import Path

import jsonschema
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import captionfix
import render
from assemble_short import BREAK, chunk, dur_of, find, fitv, fr, lufs, rx, speedv, text_item, usable, vo_words
import gfx_build
import logos
from memes import slug
import stylecfg
import userenv

SKILL = Path(__file__).resolve().parent.parent
REPO = userenv.REPO
FPS = 30
SFX_DIRS = (userenv.CONFIG / "assets/sfx", REPO / "assets/sfx")  # after the job's input/sfx: this machine's sounds, then the repo's
LOCK = userenv.CONFIG / "assets.lock.json"  # ve calibrate / ve assets: this machine's sound per SFX name


def sfx_file(job, name, exts):
    """(path, EDL extras, lead_s) for an SFX name: the job's input/sfx, then this machine's assets.lock (a sound from his
    CapCut library keeps its id + material fields, copied verbatim from his draft, so the draft references it by id), then
    <config>/assets/sfx, then the repo's assets/sfx. lead_s = silence before the sound's onset in the file (CapCut's cached
    files are not trimmed: "Mouse click 1" starts 0.28 s in); the SFX is placed that much earlier so the onset lands on the
    style's offset in both deliverables. No lock file: the old lookup, lead 0, unchanged."""
    p = find([job / "input/sfx"], name, exts)
    if p is None and LOCK.is_file():
        e = json.loads(LOCK.read_text()).get("slots", {}).get(name)
        if e and Path(e["file"]).is_file():
            cc = e.get("capcut")
            x = {"capcut_resource_id": cc["effect_id"], "capcut_material": cc} if cc else {}
            if e.get("window"):  # typing: its densest keystroke window (assets.lock, style sfx_typing.window_s); starts at the onset
                return Path(e["file"]), x | {"src_in": e["window"]["src_in"], "dur": e["window"]["dur"]}, 0.0
            return Path(e["file"]), x, e["measured"].get("lead_s", 0.0)
    return (p or find(list(SFX_DIRS), name, exts)), {}, 0.0


gfx_build.REPO = REPO  # taste root for the card texture/font (H10); set here because gfx_build's source text is part of every card's cache hash
BUILT = {"footage", "still", "meme", "paper_card", "logo"}
P1 = {"meme_grid"}


def mono(p):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-ac", "1", "-ar", "48000", "-f", "f32le", "-"], capture_output=True, check=True)
    return np.frombuffer(r.stdout, np.float32).astype(np.float64)


def peak_db(p):
    """10 ms RMS peak of an SFX file, dBFS (the level_ref the event table was measured with)."""
    x = mono(p)
    return 10 * np.log10(np.convolve(x ** 2, np.ones(480) / 480, "valid").max() + 1e-12)


def rms_ref(p):
    """Speech reference: 80th percentile of the take's 100 ms RMS, dBFS."""
    x = mono(p)
    return 10 * np.log10(np.percentile(np.convolve(x ** 2, np.ones(4800) / 4800, "valid")[::480], 80) + 1e-12)


EDGE = re.compile(r"^(\W*)(.*?)(\W*)$", re.S)
PRONOUN_I = re.compile(r"[Ii](['\u2019](m|ll|ve|d))?", re.I)  # I, I'm, I'll, I've, I'd: capital whatever the transcript says


def sentence_case(text, words):
    """Hook headline in sentence case (style hook-title case "sentence"): lower case with a capital first letter, except a word
    the transcript capitalises mid-sentence (a name, a fix like "CapCut") keeps that casing, the pronoun I and its contractions
    are always capital, and a word typed all in caps
    in a headline not typed all in caps stays (an acronym: "I Tried AI" -> "I tried AI"). An all-caps headline's acronym the
    transcript never capitalises is lowered (it cannot be told from a word)."""
    known, prev = {}, "."
    for w in words:
        core = EDGE.match(w["w"]).group(2)
        if core != core.lower() and not re.search(r"[.!?]$", prev):
            known[core.lower()] = core
        prev = w["w"] or prev
    caps = text.isupper()
    out = []
    for tok in re.split(r"(\s+)", text):
        a, core, b = EDGE.match(tok).groups()
        if PRONOUN_I.fullmatch(core):
            out.append(a + "I" + core[1:].lower() + b)
            continue
        out.append(a + known.get(core.lower(), core if core.isupper() and len(core) > 1 and not caps else core.lower()) + b)
    s = "".join(out)
    i = next((k for k, ch in enumerate(s) if ch.isalpha()), None)
    return s if i is None else s[:i] + s[i].upper() + s[i + 1:]


def norm(w):
    return re.sub(r"[^a-z0-9]", "", w.lower())


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("job", type=Path)
    ap.add_argument("--inserts", type=Path)
    ap.add_argument("--style", default=userenv.TALK_STYLE)
    a = ap.parse_args()
    job = a.job.resolve()
    plan = json.loads((a.inserts or job / "edit/inserts.json").read_text())
    fmt = stylecfg.format_of(job)  # vertical | youtube: edit/brief.json, else the remembered choice
    style = stylecfg.load(a.style, job, fmt=fmt)  # base (+ its layout for fmt) + user layer + per-job override
    so = job / "input/style_overrides.json"
    W, H = style["canvas"]["frame"]
    render.W, render.H = W, H
    P, I, A = style["pacing"], style["inserts"], style["audio"]
    manifest = {c["clip"]: c for c in json.loads((job / "input/manifest.json").read_text())["clips"]}
    take = plan.get("take") or next(iter(manifest))
    if take not in manifest:
        sys.exit(f"take {take!r} not in input/manifest.json")
    logs = [job / "log" / b for b in ("claude_frames", "claude", "gemini")]
    tags = {}
    for tf in sorted((job / "log/beats").glob("*.json")):
        for c, v in json.loads(tf.read_text()).get("clips", {}).items():
            if c in tags:
                sys.exit(f"{c} has beat tags in two files under log/beats; tag_idx would be ambiguous")
            tags[c] = v.get("tags", [])
    flags, violations = [], []
    if so.is_file():
        flags.append(f"job style override merged from input/style_overrides.json: {sorted(k for k in json.loads(so.read_text()) if not k.startswith('_'))}")

    def src_of(clip):
        if clip in manifest:
            return manifest[clip]["src"]
        px = job / "proxy" / f"{clip}.mp4"
        if not px.is_file():
            sys.exit(f"clip {clip} not in input/manifest.json and no proxy/{clip}.mp4")
        flags.append(f"{clip}: not in the manifest; cut from proxy/{clip}.mp4 (low-res in render AND draft)")
        return str(px.resolve())

    ws = vo_words(job / "transcript" / f"{take}.json")
    speech = lufs(job / "audio" / f"{take}.wav")
    speech_ref = rms_ref(job / "audio" / f"{take}.wav")  # event-SFX level reference (style audio.event_sfx.level_ref)
    N = len(ws)
    clen = manifest[take].get("duration") or dur_of(src_of(take))

    def idx(v, where):
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v < N:
            sys.exit(f"{where}: word {v!r} out of range (0..{N - 1})")
        return v

    killed = set()
    for k in plan.get("kills", []):
        f, t = idx(k.get("from"), "kill"), idx(k.get("to"), "kill")
        if t < f:
            sys.exit(f"kill {k}: to < from")
        killed |= set(range(f, t + 1))
    kept = [i for i in range(N) if i not in killed]
    if not kept:
        sys.exit("every word is killed")

    def live(v, where):
        idx(v, where)
        if v in killed:
            sys.exit(f"{where}: word {v} ('{ws[v]['w']}') is inside a kill")
        return v

    # ---- main track: kept-word runs -> jump-cut segments
    runs, cur = [], [kept[0]]
    for i in kept[1:]:
        if i != cur[-1] + 1 or ws[i]["start"] - ws[cur[-1]]["end"] > P["max_pause_s"]:
            runs.append(cur)
            cur = [i]
        else:
            cur.append(i)
    runs.append(cur)
    k = 0
    while k < len(runs):
        r = runs[k]
        if ws[r[-1]]["end"] - ws[r[0]]["start"] + 2 * P["breath_s"] < P["min_shot_s"]:
            nxt = k + 1 < len(runs) and runs[k + 1][0] == r[-1] + 1
            prv = k > 0 and runs[k - 1][-1] == r[0] - 1
            if nxt or prv:
                j = k if nxt else k - 1
                gap = ws[runs[j + 1][0]]["start"] - ws[runs[j][-1]]["end"]
                flags.append(f"A-roll piece '{' '.join(ws[i]['w'] for i in r)}' under {P['min_shot_s']}s merged into its neighbour "
                             f"(keeps a {gap:.2f}s pause)")
                runs[j:j + 2] = [runs[j] + runs[j + 1]]
                continue
            flags.append(f"A-roll piece '{' '.join(ws[i]['w'] for i in r)}' under {P['min_shot_s']}s between kills; kept")
        k += 1
    # sound: true: a footage insert's own audio plays for style inserts.sound_s right after until_word as a main-track raw piece (his voice stops there)
    sounds = {}
    for n, x in enumerate(plan.get("inserts", [])):
        if "sound_s" in x:
            sys.exit(f"insert {n}: sound_s is seconds from the plan; use \"sound\": true (code sets the length, inserts-plan.v2)")
        if x.get("sound") in (None, False):
            continue
        if x["sound"] is not True:
            sys.exit(f"insert {n}: sound must be true or absent (got {x['sound']!r})")
        if x.get("kind") != "footage" or "until_word" not in x:
            sys.exit(f"insert {n}: sound needs a footage insert with until_word")
        w = live(x["until_word"], f"insert {n} until_word")
        if not (job / "audio" / f"{x.get('clip')}.wav").is_file():
            sys.exit(f"insert {n}: sound needs audio/{x.get('clip')}.wav (the clip's own audio)")
        sounds[w] = n
        for k, r in enumerate(runs):
            if w in r and w != r[-1]:
                runs[k:k + 1] = [r[:r.index(w) + 1], r[r.index(w) + 1:]]
                break
    br = P["breath_s"]
    segs, tl = [], {}
    cur_f = 0
    for n, r in enumerate(runs):
        s0 = max(0.0, ws[r[0]]["start"] - br, ws[r[0] - 1]["end"] if r[0] > 0 else 0.0)
        s1 = min(clen - 0.05, ws[r[-1]]["end"] + br, ws[r[-1] + 1]["start"] if r[-1] + 1 < N else clen)
        nf = max(1, fr(s1 - s0))
        segs.append({"id": f"a{n + 1:02d}", "track": "main", "src": src_of(take), "clip": take, "start": round(s0, 4),
                     "end": round(s0 + nf / FPS, 4), "t": cur_f / FPS, "role": "talk", "volume": 1.0, "reframe_x": 0.0,
                     "_f0": cur_f, "_run": r})
        for i in r:
            tl[i] = (cur_f / FPS + ws[i]["start"] - s0, min(cur_f / FPS + ws[i]["end"] - s0, (cur_f + nf) / FPS))
        cur_f += nf
        if r[-1] in sounds:
            x = plan["inserts"][sounds[r[-1]]]
            sf = fr(I["sound_s"])
            segs.append({"id": f"r{n + 1:02d}", "track": "main", "src": src_of(x["clip"]), "clip": x["clip"], "start": 0.0,
                         "end": round(sf / FPS, 4), "t": cur_f / FPS, "role": "raw", "volume": 1.0, "_f0": cur_f, "_run": [],
                         "_sound": sounds[r[-1]], "reframe_x": rx(x, f"insert {sounds[r[-1]]}", style["reframe"])} | fitv(x, "sound"))
            cur_f += sf

    if not segs[-1]["_run"]:
        sys.exit(f"the video would end on {segs[-1]['id']}, an insert's sound piece; it must end on his own words "
                 f"(move that insert's until_word earlier or drop its sound)")

    # ---- series tag: last spoken occurrence of the sign-off; tail held into the take's own silence
    phrase = style["series_phrase"].split()
    kn = [norm(ws[i]["w"]) for i in kept]
    at = next((p for p in range(len(kept) - len(phrase), -1, -1) if kn[p:p + len(phrase)] == phrase
               and kept[p + len(phrase) - 1] - kept[p] == len(phrase) - 1), None)
    tag_spec = style["text"]["series-tag"]
    tag_f = None
    if at is None:
        flags.append(f"sign-off '{style['series_phrase']}' not spoken in the kept words; no series tag")
    else:
        tag_f = fr(tl[kept[at]][0])
        want = tag_f + fr(tag_spec["in_s"]) + fr(tag_spec["hold_after_typed_s"])
        last = segs[-1]
        if want > cur_f:
            nxt_word = ws[last["_run"][-1] + 1]["start"] if last["_run"][-1] + 1 < N else clen - 0.05
            room = fr(min(nxt_word, clen - 0.05) - last["end"])
            add = min(want - cur_f, max(0, room))
            last["end"] = round(last["end"] + add / FPS, 4)
            cur_f += add
            if cur_f < want:
                flags.append(f"series tag on {(cur_f - tag_f) / FPS:.2f}s, short of type-on + hold_after_typed_s: no more silence in the take")
    total_f = cur_f
    main_cuts = [s["_f0"] for s in segs[1:]]

    # ---- inserts -> overlay segments
    def phrase_end(i):
        for j in kept[kept.index(i):]:
            if BREAK.search(ws[j]["w"]):
                return j
        return kept[-1]

    def snap(f):
        c = min(main_cuts + [total_f], key=lambda c: abs(c - f), default=None)
        return c if c is not None and abs(c - f) <= fr(I["snap_s"]) else f

    over = []
    for n, x in enumerate(plan.get("inserts", [])):
        where = f"insert {n} ({x.get('kind')})"
        kind = x.get("kind")
        if kind in P1:
            sys.exit(f"{where}: kind '{kind}' is not built yet (P1)")
        if kind not in BUILT:
            sys.exit(f"{where}: unknown kind {kind!r} (built: {sorted(BUILT)})")
        w0 = live(x.get("word"), where)
        if "until_word" in x:
            w1 = live(x["until_word"], where)
            if w1 < w0:
                sys.exit(f"{where}: until_word {w1} < word {w0}")
            t1 = tl[w1][1]
            cap = I["montage_max_s"]
        else:
            t1 = tl[phrase_end(w0)][1]
            cap = I["run_s"][1]
        t0 = tl[w0][0] - I["lead_s"]
        t1 = min(max(t1, t0 + I["run_s"][0]), t0 + cap)
        f0, f1 = max(0, snap(fr(t0))), min(total_f, snap(fr(t1)))
        seg = {"id": f"i{n + 1:02d}", "track": "overlay", "volume": 0.0, "role": "cutaway", "_f0": f0, "_f1": f1, "_kind": kind,
               "_x": x, "_where": where}
        if kind == "footage":
            if "clip" not in x:
                sys.exit(f"{where}: footage needs clip + tag_idx|usable_idx")
            seg |= {"clip": x["clip"], "src": src_of(x["clip"]), "reframe_x": rx(x, where, style["reframe"])} | fitv(x, where)
            seg["_speed"] = speedv(x, where)
            seg["_win"] = usable(x, tags, logs)
        elif kind == "logo":
            sg = logos.slug(str(x.get("brand", "")))
            lp, lv = job / "input/logos" / f"{sg}.png", job / "input/logos/provenance.json"
            pv = json.loads(lv.read_text()).get(sg) if lv.is_file() else None
            if not sg or not lp.is_file() or pv is None or pv.get("sha256") != hashlib.sha256(lp.read_bytes()).hexdigest() \
                    or (x.get("commons_file") and pv.get("file") != x["commons_file"]):
                sys.exit(f"{where}: logo for brand {x.get('brand')!r} is not frozen in input/logos (run logos.py)")
            from PIL import Image
            with Image.open(lp) as im_:
                left, top, w_, h_ = logos.box(style["inserts"]["logo"], im_)
            seg |= {"clip": f"logo-{sg}", "src": str(lp), "still": True, "_logo": pv,
                    "rect": {"x": round((left + w_ / 2) / W * 2 - 1, 4), "y": round(1 - (top + h_ / 2) / H * 2, 4), "w": round(w_ / W, 4)}}
            if pv.get("low_contrast"):
                flags.append(f"{where}: {x['brand']} logo only reaches {pv['contrast_vs_wall']}:1 against the wall (best available)")
        elif kind == "paper_card":
            PP = style["inserts"]["paper"]
            if x.get("paper") not in PP["names"]:
                sys.exit(f"{where}: paper {x.get('paper')!r} is not one of {PP['names']}")
            if not str(x.get("heading", "")).strip():
                sys.exit(f"{where}: heading missing")
            items = x.get("items") or []
            if not 1 <= len(items) <= 4:
                sys.exit(f"{where}: 1-4 items, one per spoken word (got {len(items)})")
            if x.get("media"):
                sys.exit(f"{where}: media inside a paper card is not built yet")
            last = "until_word" in x and x["until_word"] or w0
            prev_w = -1
            for k, y in enumerate(items):
                wi = live(y.get("word"), f"{where} item {k}")
                if not str(y.get("text", "")).strip():
                    sys.exit(f"{where} item {k}: text missing")
                if wi <= prev_w:
                    sys.exit(f"{where} item {k}: items out of order (word {wi} after {prev_w})")
                if not w0 <= wi <= last:
                    sys.exit(f"{where} item {k}: word {wi} outside the card window ({w0}..{last})")
                prev_w = wi
            seg |= {"clip": f"gfx-{n + 1:02d}", "reframe_x": 0.0, "_paper": x}
            if fmt == "youtube":  # validated like any card above, then left out: no YouTube layout yet
                flags.append(f"{where} '{x['heading']}': paper_card skipped, it has no YouTube layout yet (the line plays on camera)")
                continue
        elif kind == "still":
            sp = find([job / "input/stills"], str(x.get("still_id")), ["png", "jpg", "jpeg", "webp"])
            if sp is None:
                sys.exit(f"{where}: still {x.get('still_id')!r} not in input/stills")
            seg |= {"clip": x["still_id"], "src": str(sp), "still": True, "reframe_x": rx(x, where, style["reframe"])} | fitv(x, where)
        else:
            sg = slug(x.get("query") or "")
            mp, pv = job / "input/memes" / f"{sg}.mp4", job / "input/memes/provenance.json"
            prov = json.loads(pv.read_text()).get(sg) if pv.is_file() else None
            if not sg or not mp.is_file() or prov is None or prov.get("rank") != x.get("pick") \
                    or prov.get("sha256") != hashlib.sha256(mp.read_bytes()).hexdigest():
                sys.exit(f"{where}: meme '{x.get('query')}' pick {x.get('pick')!r} is not frozen in input/memes (run memes.py)")
            seg |= {"clip": f"meme-{sg}", "src": str(mp), "reframe_x": rx(x, where, style["reframe"]), "_meme": prov}
            seg["_mdur"] = dur_of(mp)
        over.append(seg)
    over.sort(key=lambda o: o["_f0"])
    for p, o in zip(over, over[1:]):
        if o["_f0"] < p["_f1"]:
            flags.append(f"{p['id']} cut back to {o['id']}'s start (they overlapped)")
            p["_f1"] = o["_f0"]
        elif 0 < o["_f0"] - p["_f1"] < fr(I["join_gap_s"]) and "logo" not in (p["_kind"], o["_kind"]):
            flags.append(f"{p['id']} held to {o['id']} ({(o['_f0'] - p['_f1']) / FPS:.2f}s of A-roll between would flash his face)")
            p["_f1"] = o["_f0"]
    keep = []
    for o in over:
        nf = o["_f1"] - o["_f0"]
        if nf < 1:
            flags.append(f"{o['id']} ({o['_where']}) has no length left after overlap trimming; dropped")
            continue
        L = nf / FPS
        if o["_kind"] == "footage":
            u0, u1 = o.pop("_win")
            k_ = o.pop("_speed")
            need = L * k_
            cl = manifest.get(o["clip"], {}).get("duration") or dur_of(o["src"])
            st = u0 + max(0.0, (u1 - u0 - need) / 2)
            if u1 - u0 < need - 1e-6:
                flags.append(f"{o['id']}: {o['clip']} window is {u1 - u0:.2f}s, insert needs {need:.2f}s; runs past it")
            st = min(st, max(0.0, cl - need - 0.05))
            o |= {"start": round(st, 4), "end": round(st + need, 4)} | ({"speed": k_} if k_ != 1 else {})
        elif o["_kind"] == "meme" and L > o["_mdur"] - 0.05:
            nf = fr(o["_mdur"] - 0.05)
            flags.append(f"{o['id']}: meme file is {o['_mdur']:.2f}s; insert cut to {nf / FPS:.2f}s")
            o["_f1"] = o["_f0"] + nf
            o |= {"start": 0.0, "end": round(nf / FPS, 4)}
        else:
            o |= {"start": 0.0, "end": round(L, 4)}
        o["t"] = o["_f0"] / FPS
        keep.append(o)
    over = keep
    gfx = []
    for o in [o for o in over if o["_kind"] == "paper_card"]:
        x = o["_paper"]
        PP = style["inserts"]["paper"]
        spec = {"id": f"paper-{o['id']}", "kind": "paper_card", "dur_s": round((o["_f1"] - o["_f0"]) / FPS, 4),
                "paper": PP["colours"][PP["names"].index(x["paper"])], "heading": x["heading"].upper(),
                "items": [{"text": y["text"].upper(), "t_rel": round(max(0, fr(tl[y["word"]][0]) - o["_f0"]) / FPS, 4)} for y in x["items"]]}
        tmpl = (json.dumps({k: PP[k] for k in ("heading", "items", "texture")}, sort_keys=True) + Path(gfx_build.__file__).read_text()
                + hashlib.sha256((REPO / PP["texture"]).read_bytes()).hexdigest())
        spec["hash"] = hashlib.sha256((json.dumps(spec, sort_keys=True) + tmpl).encode()).hexdigest()[:12]
        o["src"] = str(gfx_build.build(job, spec, style))
        gfx.append(spec)
    for r_ in [s for s in segs if "_sound" in s]:
        o = next((o for o in over if o["id"] == f"i{r_['_sound'] + 1:02d}"), None)
        if o is None or o["_f1"] != r_["_f0"]:
            sys.exit(f"insert {r_['_sound']}: its sound piece needs the insert to run to until_word's end (it was cut short)")
        L = (r_["end"] - r_["start"])
        # the VIDEO stream's length: a -c copy trim can carry audio past its last picture (a fixture clip: 7.92 s file, 7.0 s video)
        vd = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=duration", "-of", "csv=p=0",
                             r_["src"]], capture_output=True, text=True).stdout.strip()
        cl = min(manifest.get(r_["clip"], {}).get("duration") or 1e9, float(vd) if vd not in ("", "N/A") else 1e9)
        st = min(o["end"], cl - L - 0.05)
        if st < o["end"] - 1e-6:
            flags.append(f"{r_['id']}: {r_['clip']} video ends at {cl:.2f}s; its sound starts {o['end'] - st:.2f}s before the insert's out point")
        r_["start"], r_["end"] = round(st, 4), round(st + L, 4)
        raw_l = lufs(job / "audio" / f"{r_['clip']}.wav", st, st + L)
        g = speech + I["sound_over_speech_db"] - raw_l
        r_["volume"] = round(min(10.0, 10 ** (g / 20)), 4)
        if 10 ** (g / 20) > 10:
            flags.append(f"{r_['id']}: sound gain {g:+.1f} dB capped at +20 dB (CapCut max)")
        flags.append(f"{r_['id']}: {o['id']}'s own sound, {L:.2f}s of {r_['clip']} {st:.2f}s at {20 * math.log10(r_['volume']):+.1f} dB")

    # ---- hook headline: frame 0 -> first cut at/after the hook end word
    hook = plan.get("hook") or {}
    he = live(hook.get("end_word"), "hook end_word")
    if not hook.get("headline"):
        sys.exit("hook: headline missing")
    full = [o for o in over if o["_kind"] != "logo"]  # logo stickers sit on his face: not cuts, not full-frame inserts
    early = [o["id"] for o in full if 0 < o["_f0"] < fr(tl[he][0])]
    if early:
        violations.append(f"insert(s) {early} start inside the hook sentence (the headline clears at the first cut)")
    cands = sorted(c for c in main_cuts + [o["_f0"] for o in full] if c >= fr(tl[he][0]))
    clear_f = cands[0] if cands else total_f
    hook_gap = clear_f / FPS - tl[he][1]
    for o in over:  # the hook headline owns frame 0 -> first cut, the series tag owns the sign-off -> end (review 2026-10-03)
        if o["_kind"] == "logo" and o["_f0"] < clear_f:
            sys.exit(f"{o['_where']}: logo sticker starts at {o['_f0'] / FPS:.2f}s, inside the hook headline (clears at {clear_f / FPS:.2f}s)")
        if tag_f is not None and o["_f1"] > tag_f:
            sys.exit(f"{o['_where']}: runs to {o['_f1'] / FPS:.2f}s, over the series tag (from {tag_f / FPS:.2f}s, the sign-off is on his face)")
    if not cands or abs(hook_gap) > 0.17:
        violations.append(f"hook: first cut {clear_f / FPS:.2f}s is {hook_gap:+.2f}s from the end of hook word {he} "
                          f"'{ws[he]['w']}' ({tl[he][1]:.2f}s); allowed +/-0.17 s — put an insert or a kill there")
    if hook.get("sub"):
        flags.append("hook.sub is P1 (hook-sub fade); not placed")

    # ---- text: caption fixes, captions only (by word index; timing and cuts untouched): the plan's respell list (refused on
    # a killed word) plus the creator's transcript fixes (edit/captions_fix.json), which win on the same word
    fixes = {}
    for r_ in plan.get("respell", []):
        w = live(r_.get("word"), "respell")
        if not str(r_.get("text", "")).strip():
            sys.exit(f"respell word {w}: empty text")
        fixes[w] = r_["text"].strip() + re.search(r"[,.!?:;]*$", ws[w]["w"]).group()
    fx, fl = captionfix.load(job, take, len(ws))
    flags.extend(fl)
    ws = captionfix.apply(ws, fixes | fx)
    cap_spec = dict(style["text"]["caption"])
    cap_spec["max_lines"] = stylecfg.max_lines(cap_spec, fmt)
    cap_font = render.short_font(cap_spec, cap_spec["cap_px"])

    def measure(s):
        return render.line_width(s, cap_font, cap_spec["cap_px"])

    cw = [dict(ws[i]) for i in kept if fr(tl[i][0]) >= clear_f]
    ct = {id(w): tl[i] for w, i in zip(cw, [i for i in kept if fr(tl[i][0]) >= clear_f])}
    caps = []
    for c, lines in chunk(cw, cap_spec, measure):
        if not any(lines):  # every word blanked by caption fixes: no empty caption, the one before holds (as C2)
            flags.append("a caption emptied by caption fixes was dropped")
            continue
        if "(too long after fix)" in lines:
            lines.remove("(too long after fix)")
            flags.append(f"caption {len(caps) + 1} '{' '.join(lines)}' is too long after your fix; shorten it")
        if "(overflow)" in lines:
            lines.remove("(overflow)")
            flags.append(f"caption '{' '.join(lines)}' wider than max_line_px (C1)")
        f = max(fr(ct[id(c[0])][0]), caps[-1]["f"] + 1 if caps else clear_f)
        if caps:
            caps[-1]["end"] = f
        caps.append({"f": f, "end": total_f, "lines": lines, "w0": ct[id(c[0])][0]})
    text = [text_item("caption", i + 1, "\n".join(c["lines"]), c["f"] / FPS, (c["end"] - c["f"]) / FPS, cap_spec, style, measure)
            for i, c in enumerate(caps)]
    hs = style["text"]["hook-title"]
    headline = hook["headline"].upper() if hs.get("case", "upper") == "upper" else sentence_case(hook["headline"], ws)
    text.append(text_item("hook-title", 1, headline, 0.0, max(1, clear_f) / FPS, hs, style, measure))
    sfx = []
    if tag_f is not None:
        it = text_item("series-tag", 1, tag_spec["content"], tag_f / FPS, (total_f - tag_f) / FPS, tag_spec, style, measure)
        text.append(it)
        # a real keyboard-typing recording (2026-10-03), from start_offset_s before the tag's first frame
        ty = A["sfx_typing"]
        tp, lib, lead = sfx_file(job, ty["sample"], ["wav"])
        if tp is None:
            sys.exit(f"typing sample '{ty['sample']}' not in input/sfx or assets/sfx (wav)")
        sfx.append({"id": "sfx-typing", "name": f"typing ({ty['sample'] if lib else tp.stem})", "path": str(tp), **lib,
                    "t": max(0, tag_f + fr(ty["start_offset_s"]) - fr(lead)) / FPS, "gain_db": round(speech_ref + ty["level_vs_speech_db"] - peak_db(tp), 1)})
    R = A["sfx_reactions"]
    rs = plan.get("sfx", [])
    if len(rs) > R["max_per_video"]:
        sys.exit(f"{len(rs)} reaction SFX; the style allows {R['max_per_video']}")
    for n, x in enumerate(rs):
        if x.get("name") not in R["library"]:
            sys.exit(f"reaction sfx {x.get('name')!r} is not in the style's library {R['library']}")
        p, lib, lead = sfx_file(job, x["name"], ["wav", "mp3", "m4a", "ogg", "aif"])
        if p is None:
            sys.exit(f"reaction sfx '{x['name']}' not found in input/sfx or assets/sfx")
        w = live(x.get("word"), f"reaction sfx {n}")
        t = max(0.0, tl[w][0] + R["offset_s"].get(x["name"], 0.0))
        sfx.append({"id": f"sfx-{x['name']}-{n + 1}", "name": x["name"], "path": str(p), **lib, "t": fr(max(0.0, t - lead)) / FPS,
                    "gain_db": round(speech + R["level_vs_speech_db"].get(x["name"], -10) - lufs(p), 1)})

    # event SFX (style audio.event_sfx, measured from his refs 2026-10-03): code places them from the overlays, never the plan
    EV = A["event_sfx"]

    def ev(name, t, level, tag):
        p, lib, lead = sfx_file(job, name, ["wav"])
        if p is None:
            sys.exit(f"event sfx '{name}' not in input/sfx or assets/sfx (wav)")
        t = max(0.0, t - lead)
        if any(x["name"] == name and abs(x["t"] - t) < 0.12 for x in sfx):
            return
        sfx.append({"id": f"sfx-{tag}", "name": name, "path": str(p), **lib, "t": fr(t) / FPS,
                    "gain_db": round(speech_ref + level - peak_db(p), 1)})

    gspec = {g["id"]: g for g in gfx}
    for o in over:
        t0 = o["_f0"] / FPS
        if o["_kind"] == "logo":
            E = EV["overlay_pop_in"]
            ev(E["sfx"], t0 + E["offset_s"], E["level_vs_speech_db"], f"{o['id']}-click")
        elif o["_kind"] == "paper_card":
            E = EV["card_in"]
            for k_, (nm, off, lv) in enumerate(zip(E["sfx"], E["offset_s"], E["level_vs_speech_db"])):
                ev(nm, t0 + off, lv, f"{o['id']}-in{k_}")
            E = EV["overlay_pop_in"]
            for k_, it in enumerate(gspec[f"paper-{o['id']}"]["items"]):
                ev(E["sfx"], t0 + it["t_rel"] + E["offset_s"], E["level_vs_speech_db"], f"{o['id']}-item{k_}")
    sfx.sort(key=lambda x: x["t"])

    markers = [{"t": o["t"], "title": f"meme: {o['_meme']['page_url']} (giphy {o['_meme']['giphy_id']}, query '{o['_meme']['query']}')"}
               for o in over if o["_kind"] == "meme"]
    # a logo whose licence asks for credit (CC BY / BY-SA / GFDL ...) carries it in both deliverables, like the memes
    markers += [{"t": o["t"], "title": f"logo: {o['_logo']['file']} by {o['_logo'].get('artist') or 'unknown'}, {o['_logo']['licence']} "
                                       f"({o['_logo']['page_url']})"}
                for o in over if o["_kind"] == "logo" and not re.search(r"public domain|^pd|cc0|cc-zero", o["_logo"].get("licence") or "", re.I)]
    clean = [{k_: v for k_, v in s.items() if not k_.startswith("_")} for s in segs + over]
    edl = {
        "job": job.name,
        "style": a.style,
        "route": "talk",
        "fps": FPS,
        "width": W,
        "height": H,
        "fixes": {"tighten_takes": False, "audio_norm": False, "font_lock": True, "title_answer_endscreen": False},
        "segments": clean,
        "text": text,
        "sfx": sfx,
        "voiceover": [],
        "markers": markers,
        "audio_target": A["audio_target"],
    }
    jsonschema.validate(edl, json.loads((SKILL / "schemas/edl.schema.json").read_text()))

    # ---- pacing report vs style.json
    T = total_f
    wins = sorted([(o["_f0"], o["_f1"]) for o in full] + [(s["_f0"], s["_f0"] + fr(s["end"] - s["start"])) for s in segs if "_sound" in s])
    cuts = sorted({c for c in main_cuts} | {f for w in wins for f in w if 0 < f < T})
    iv = [b - a_ for a_, b in zip([0] + cuts, cuts + [T])]
    # every cut (jump cut or insert edge) is a boundary; an A-roll run is a span between boundaries no insert covers
    aroll = [b - a_ for a_, b in zip([0] + cuts, cuts + [T]) if not any(w0 <= a_ < w1 for w0, w1 in wins)]
    jump = [c for c in main_cuts if not any(a_ <= c <= b for a_, b in wins)]
    gaps = [ws[j]["start"] - ws[i]["end"] for s in segs for i, j in zip(s["_run"], s["_run"][1:])]
    share = sum(b - a_ for a_, b in wins) / T
    ins_runs = [(b - a_) / FPS for a_, b in wins]
    lead = [c["f"] / FPS - c["w0"] for c in caps]
    rep = {
        "duration_s": round(T / FPS, 3),
        "hook_clear_s": round(clear_f / FPS, 3),
        "hook_cut_vs_end_word_s": round(hook_gap, 3),
        "median_cut_interval_s": round(statistics.median(iv) / FPS, 3),
        "cuts": len(cuts),
        "aroll_runs_s": [round(x / FPS, 2) for x in aroll],
        "longest_aroll_run_s": round(max(aroll) / FPS, 2) if aroll else 0,
        "aroll_jump_cuts": len(jump),
        "max_kept_pause_s": round(max(gaps), 3) if gaps else 0,
        "insert_share": round(share, 3),
        "inserts": len(over),
        "median_insert_run_s": round(statistics.median(ins_runs), 2) if ins_runs else 0,
        "memes": sum(o["_kind"] == "meme" for o in over),
        "captions": len(caps),
        "caption_starts_within_0.12s_of_word": round(sum(abs(x) <= 0.12 for x in lead) / len(lead), 3) if lead else None,
        "series_tag_on_s": round((T - tag_f) / FPS, 2) if tag_f is not None else None,
        "speech_lufs": round(speech, 1),
        "sfx": [{k_: s[k_] for k_ in ("id", "t", "gain_db")} for s in sfx],
    }
    chk = [
        (P["duration_s"][0] <= rep["duration_s"] <= P["duration_s"][1], f"duration {rep['duration_s']}s outside {P['duration_s']}"),
        (1.07 <= rep["hook_clear_s"] <= 4.17, f"hook clears at {rep['hook_clear_s']}s, refs 1.07-4.17"),
        (P["avg_shot_s"][0] <= rep["median_cut_interval_s"] <= P["avg_shot_s"][1],
         f"median cut interval {rep['median_cut_interval_s']}s outside {P['avg_shot_s']}"),
        (all(P["aroll_run_s"][0] - 1e-6 <= x / FPS <= P["aroll_run_s"][1] + 1e-6 for x in aroll),
         f"A-roll runs outside {P['aroll_run_s']}: {[r for r in rep['aroll_runs_s'] if not P['aroll_run_s'][0] <= r <= P['aroll_run_s'][1]]}"),
        (1 <= len(jump) <= 7, f"{len(jump)} A-roll jump cuts (refs 1-7)"),
        (rep["max_kept_pause_s"] <= P["max_pause_s"] + 1e-6, f"a kept pause of {rep['max_kept_pause_s']}s > {P['max_pause_s']}s"),
        (I["share"][0] <= share <= I["share"][1], f"insert share {share:.2f} outside {I['share']}"),
        (not ins_runs or 2 <= rep["median_insert_run_s"] <= 4, f"median insert run {rep['median_insert_run_s']}s outside 2-4"),
        (rep["memes"] <= 4, f"{rep['memes']} memes (max 4)"),
    ]
    violations += [m for ok, m in chk if not ok]
    rep |= {"violations": violations, "flags": flags, "ok": not violations}
    (job / "edit").mkdir(exist_ok=True)
    (job / "edit/edl.json").write_text(json.dumps(edl, indent=1, ensure_ascii=False))
    (job / "edit/gfx.json").write_text(json.dumps(gfx, indent=1, ensure_ascii=False))
    (job / "edit/pacing.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False))
    print(json.dumps({k_: v for k_, v in rep.items() if k_ not in ("flags", "violations", "aroll_runs_s", "sfx")}))
    for v in violations:
        print(f"VIOLATION {v}")
    for f in flags:
        print(f"FLAG {f}")


if __name__ == "__main__":
    main()
