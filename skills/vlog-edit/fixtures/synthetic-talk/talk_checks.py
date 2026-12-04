"""Talk-route gates on a rendered job (e2e_short.sh --talk step 6t). Measured on the EDL + the render, not on the code.

  talk_checks.py <job-dir> <render.mp4>      # render made with --keep-parts (reads <job>/work/<name>.parts/)

1 main track: gap-free, every segment role talk at scale 1.0, his audio at volume 1; no kept pause > max_pause_s.
2 captions: single-line card glyph centre at the style's text.caption.y (1491 px for -0.554) +/-4 px in the render's card layer.
3 insert windows: each overlay starts lead_s before its word (+/-1 frame) unless snapped onto a jump cut / trimmed.
4 his voice runs under every insert: render audio RMS over each overlay window > -35 dBFS.
5 hook-title: visible on frame 0 (glyph diff <= 40), gone on its clear frame; clears at a cut.
6 series-tag: starts within 1 frame of the sign-off's first word; the last frame shows the full tag and no cursor;
  a strip of the type-on frames is written next to the render (type-on.jpg) for eyes.
7 SFX: typing ticks == characters in the tag; reaction SFX <= the style max, each at its word + offset (+/-1 frame).
Exit 1 on any failure.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

job, mp4 = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))  # <skill>/fixtures/<fixture>/ -> <skill>/scripts
from assemble_short import vo_words  # noqa: E402
import stylecfg  # noqa: E402

edl = json.loads((job / "edit/edl.json").read_text())
plan = json.loads((job / "edit/inserts.json").read_text())
pace = json.loads((job / "edit/pacing.json").read_text())
# base (+ its layout for the EDL canvas) + this machine's layer + the job's overrides: what the render was asked for
style = stylecfg.load(edl["style"], job, frame=(edl["width"], edl["height"]) if edl.get("route") else None)
parts = job / "work" / f"{mp4.stem}.parts"
graph = (parts / "composite.filtergraph.txt").read_text()
W, H, FPS = edl["width"], edl["height"], edl["fps"]
fails = []


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))
    if not ok:
        fails.append(name)


import render as R_  # noqa: E402


def frame(t=None, n=None):
    sel = ["-vf", f"select=eq(n\\,{n})"] if n is not None else []
    pre = ["-ss", f"{t:.3f}"] if t is not None else []
    b = subprocess.run(["ffmpeg", "-v", "error", *pre, "-i", str(mp4), *sel, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                       capture_output=True).stdout
    return np.frombuffer(b, np.uint8).reshape(H, W, 3)


def card(x, k):
    b = subprocess.run(["ffmpeg", "-v", "error", "-i", str(parts / f"t_{x['id']}.mov"), "-vf", f"select=eq(n\\,{k})", "-frames:v", "1",
                        "-f", "rawvideo", "-pix_fmt", "rgba", "-"], capture_output=True).stdout
    return np.frombuffer(b, np.uint8).reshape(-1, W, 4)


def y0(x):
    k = sum(1 for s in edl["segments"] if s["track"] == "overlay") + edl["text"].index(x)
    return int(re.search(rf"\[l{k}\]overlay=x=0:y=(\d+):", graph).group(1))


def diff(fr_, c, y):
    m = c[..., 3] == 255
    return np.abs(fr_[y:y + c.shape[0]][m].astype(int) - c[..., :3][m].astype(int)).mean() if m.any() else 999


main = sorted((s for s in edl["segments"] if s["track"] == "main"), key=lambda s: s["t"])
over = sorted((s for s in edl["segments"] if s["track"] == "overlay"), key=lambda s: s["t"])
fs = [round(s["t"] * FPS) for s in main]
lens = [round((s["end"] - s["start"]) * FPS) for s in main]
check("1 main gap-free", all(fs[i] + lens[i] == fs[i + 1] for i in range(len(main) - 1)), f"{len(main)} segments")
check("1 main: take segments role talk at volume 1; other clips only as raw sound pieces (sound: true); all scale 1.0",
      all(s.get("scale", 1.0) == 1.0 and ((s.get("role") == "talk" and s.get("volume") == 1.0 and s["clip"] == plan["take"])
          or (s.get("role") == "raw" and s["clip"] != plan["take"] and s.get("volume", 0) > 0)) for s in main))
tags = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=color_range,color_space,color_transfer,color_primaries",
                       "-of", "csv=p=0", str(mp4)], capture_output=True, text=True).stdout.strip()
check("0 deliverable colour tags = bt709 SDR (tv, bt709 matrix/transfer/primaries)", tags.rstrip(",") == "tv,bt709,bt709,bt709", tags)
check("1 no kept pause > max_pause_s", pace["max_kept_pause_s"] <= style["pacing"]["max_pause_s"] + 1e-6, f"max {pace['max_kept_pause_s']}s")

caps = [x for x in edl["text"] if x["kind"] == "caption" and "\n" not in x["content"]]
cent = []
for x in caps:
    c = card(x, round(x["dur"] * 15))
    rows = np.where((c[..., 3] > 128).any(1))[0]
    cent.append(y0(x) + (rows[0] + rows[-1]) / 2)
cy = (1 - style["text"]["caption"]["y"]) * H / 2  # style y (block centre, -1 bottom .. 1 top) -> px; 1491.8 for his measured -0.554
check(f"2 single-line caption centre {cy:.0f} +/-4 px (style text.caption.y {style['text']['caption']['y']})", all(abs(v - cy) <= 4 for v in cent),
      f"{[round(v) for v in cent]}")

ws = vo_words(job / "transcript" / f"{plan['take']}.json")
tl = {}
for s in main:
    for i, w in enumerate(ws):
        if s["clip"] == plan["take"] and s["start"] - 1e-6 <= w["start"] < s["end"] and i not in tl:
            tl[i] = s["t"] + w["start"] - s["start"]
lead, snap = style["inserts"]["lead_s"], style["inserts"]["snap_s"]
bad = []
built = [x for x in plan["inserts"] if not (x["kind"] == "paper_card" and edl["width"] > edl["height"])]  # 16:9: no paper card
for o, x in zip(over, sorted(built, key=lambda x: x["word"])):
    want = tl[x["word"]] - lead
    f, fw = round(o["t"] * FPS), round(want * FPS)
    ok = abs(f - fw) <= 1 or (f in fs and abs(f - fw) <= round(snap * FPS)) or any(abs(f - round((p["t"] + p["end"] - p["start"]) * FPS)) <= 1 for p in over)
    bad += [] if ok else [f"{o['id']} at {o['t']:.2f}s, word {x['word']} wants {want:.2f}s"]
check("3 overlay starts = word - lead_s (+/-1 frame) or snapped to a cut", not bad, "; ".join(bad))

lv = []
for o in over:
    b = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{o['t']:.3f}", "-t", f"{o['end'] - o['start']:.3f}", "-i", str(mp4), "-map", "0:a",
                        "-ac", "1", "-f", "f32le", "-"], capture_output=True).stdout
    a = np.frombuffer(b, np.float32)
    lv.append(round(20 * np.log10(np.sqrt(np.mean(a ** 2)) + 1e-9), 1))
check("4 his voice under every insert (RMS > -35 dBFS)", all(v > -35 for v in lv), f"{lv} dBFS")

hook = next(x for x in edl["text"] if x["kind"] == "hook-title")
hc, hy = card(hook, 0), y0(hook)
cf = round((hook["t"] + hook["dur"]) * FPS)
d0, d1 = diff(frame(n=0), hc, hy), diff(frame(n=cf), hc, hy)
check("5 hook visible on frame 0, gone on its clear frame", hook["t"] == 0 and d0 <= 40 and d1 > 40, f"frame 0 diff {d0:.0f}, frame {cf} diff {d1:.0f}")
check("5 hook clears on a cut", cf in fs or cf in [round(o["t"] * FPS) for o in over], f"clear frame {cf}")

tag = next((x for x in edl["text"] if x["kind"] == "series-tag"), None)
phrase = style["series_phrase"].split()
nw = [re.sub(r"[^a-z0-9]", "", w["w"].lower()) for w in ws]
p0 = max(i for i in range(len(ws) - len(phrase) + 1) if nw[i:i + len(phrase)] == phrase)
check("6 series tag starts within 1 frame of the sign-off", tag is not None and abs(round(tag["t"] * FPS) - round(tl[p0] * FPS)) <= 1,
      f"tag {tag and tag['t']:.3f}s, '{ws[p0]['w']}' at {tl[p0]:.3f}s")
T = round((main[-1]["t"] + main[-1]["end"] - main[-1]["start"]) * FPS)
n_tag = T - round(tag["t"] * FPS)
full, last = card(tag, round(n_tag * 0.75)), card(tag, n_tag - 1)
dl = diff(frame(n=T - 1), last, y0(tag))
check("6 last frame: full tag, no cursor", dl <= 40 and np.array_equal(full[..., 3] > 0, last[..., 3] > 0), f"last-frame glyph diff {dl:.0f}")
in_f = min(round(style["text"]["series-tag"]["in_s"] * FPS), n_tag // 2)
strip = [Image.fromarray(card(tag, k)).convert("RGBA").resize((270, round(card(tag, k).shape[0] / 4))) for k in range(in_f + 1)]
sh = Image.new("RGBA", (270 * len(strip), strip[0].height), (40, 40, 40, 255))
for k, im in enumerate(strip):
    sh.alpha_composite(im, (270 * k, 0))
sh.convert("RGB").save(mp4.parent / "type-on.jpg", quality=85)

def sfx_pcm(s, hp=False):
    """The part of an EDL SFX that plays (its src_in/dur window if any), mono 24 kHz."""
    w = ["-ss", f"{s['src_in']:.3f}", "-t", f"{s['dur']:.3f}"] if "dur" in s else []
    b = subprocess.run(["ffmpeg", "-v", "error", *w, "-i", s["path"], "-ac", "1", "-ar", "24000", *(["-af", "highpass=f=1500"] if hp else []),
                        "-f", "f32le", "-"], capture_output=True).stdout
    return np.frombuffer(b, np.float32).astype(float)


def onset(s):
    """Seconds of silence before an SFX's onset (-30 dB re its peak); a CapCut library file is not trimmed."""
    x = np.abs(sfx_pcm(s))
    return int(np.argmax(x > x.max() * 10 ** (-30 / 20))) / 24000 if len(x) else 0.0


ty = next((s for s in edl["sfx"] if s["id"] == "sfx-typing"), None)
TY = style["audio"]["sfx_typing"]
check("7 typing = the keyboard-typing recording, starting start_offset_s before the tag (±1 frame)",
      ty is not None and (Path(ty["path"]).stem == TY["sample"] or ty["name"] == f"typing ({TY['sample']})") and abs(round((ty["t"] + onset(ty)) * FPS) - (round(tag["t"] * FPS) + round(TY["start_offset_s"] * FPS))) <= 1,
      ty and f"{Path(ty['path']).name} at {ty['t']:.3f}s, tag {tag['t']:.3f}s")
if ty is not None and "dur" in ty:  # a typing sound from this machine's lock plays only its keystroke window
    check("7 typing window = style sfx_typing.window_s (±0.05 s)", abs(ty["dur"] - TY.get("window_s", ty["dur"])) <= 0.05,
          f"src_in {ty['src_in']:.3f}s, dur {ty['dur']:.3f}s")
R = style["audio"]["sfx_reactions"]
rs = [s for s in edl["sfx"] if s["id"].startswith("sfx-") and s["name"] in R["library"]]
okr = len(rs) <= R["max_per_video"] and all(abs(round((s["t"] + onset(s)) * FPS) - round(max(0, tl[x["word"]] + R["offset_s"].get(x["name"], 0)) * FPS)) <= 1
                                            for s, x in zip(rs, plan.get("sfx", [])))
check("7 reaction SFX <= max, at word + measured offset", okr, ", ".join(f"{s['name']} {s['t']:.2f}s {s['gain_db']:+.1f} dB" for s in rs))
gp = job / "edit/gfx.json"
for g in (json.loads(gp.read_text()) if gp.is_file() else []):
    o = next(s for s in edl["segments"] if s["track"] == "overlay" and Path(s["src"]).name.startswith(g["id"] + "-"))
    PI = style["inserts"]["paper"]["items"]
    f0, n = round(o["t"] * FPS), round(g["dur_s"] * FPS)
    b = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{o['t']:.3f}", "-i", str(mp4), "-frames:v", str(n), "-vf", "format=gray",
                        "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
    fr_ = np.frombuffer(b, np.uint8).reshape(-1, H, W).astype(float)
    deltas = []
    for k, it in enumerate(g["items"]):
        cy = PI["first_centre_px"] + k * PI["pitch_px"]
        band = fr_[:, cy - 50:cy + 50, :]
        d = np.abs(band - band[0]).mean((1, 2))
        on = int(np.argmax(d > 0.15 * d.max()))
        deltas.append(on - round(it["t_rel"] * FPS))
    check(f"8 paper card {g['id']}: each item builds on its spoken word (render onset - word frame in [0, 2]; 4-frame fade)",
          all(0 <= x <= 2 for x in deltas), f"onset - word frame per item: {deltas}")
# 9 A-roll look: the render's talking head keeps the source's tone (source decoded through render.source_colour, the same
# conversion, no other curve): luma p5/p50/p95 within 12 of the source at 3 talk segments' midpoints
R_.W, R_.H = W, H
if style.get("colour", {}).get("hlg_fit"):
    R_.load_hlg_fits(job)
lt = []
cards = [(x["t"], x["t"] + x["dur"]) for x in edl.get("text", []) if x["kind"] != "caption"]  # headline / tag cover the head
free = [s for s in main if s.get("role") == "talk"
        and not any(o["t"] <= s["t"] + (s["end"] - s["start"]) / 2 < o["t"] + o["end"] - o["start"] for o in over)
        and not any(a <= s["t"] + (s["end"] - s["start"]) / 2 < b for a, b in cards)]
for s in free[::max(1, len(free) // 3)][:3]:
    m = s["t"] + (s["end"] - s["start"]) / 2
    ts = s["start"] + (s["end"] - s["start"]) / 2
    chain, _ = R_.source_colour(s, Path(s["src"]), job / "work")
    a_ = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{ts:.3f}", "-i", s["src"], "-frames:v", "1", "-vf",
                         ",".join(chain + [f"scale={W}:{H}:force_original_aspect_ratio=increase:out_range=tv:out_color_matrix=bt709", f"crop={W}:{H}",
                                           "format=gray"]), "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
    b_ = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{m:.3f}", "-i", str(mp4), "-frames:v", "1", "-vf", "format=gray", "-f", "rawvideo",
                         "-pix_fmt", "gray", "-"], capture_output=True).stdout
    pa, pb = (np.percentile(np.frombuffer(q, np.uint8)[: W * (H * 1300 // 1920)], [5, 50, 95]) for q in (a_, b_))  # above the caption band (1300 of 1920 rows)
    lt.append((round(m, 2), [round(float(x), 0) for x in pa], [round(float(x), 0) for x in pb]))
check("9 A-roll tone = source through its LUT (luma p5/p50/p95 within 12, at least one clean sample)",
      bool(lt) and all(abs(x - y) <= 12 for _, pa, pb in lt for x, y in zip(pa, pb)),
      "; ".join(f"{t}s src {pa} render {pb}" for t, pa, pb in lt))
# 10 logo stickers: visible in the render at their rect (render pixels under the logo's opaque pixels match it)
from reframe import rect_frame  # noqa: E402
lg = []
for o in [o for o in over if o.get("rect")]:
    im = Image.open(o["src"]).convert("RGBA")
    g = rect_frame(im.width, im.height, W, H, o["rect"])
    w, h = max(2, round(g["disp_w"] / 2) * 2), max(2, round(g["disp_h"] / 2) * 2)
    a = np.asarray(im.resize((w, h), Image.LANCZOS)).astype(int)
    x0, y0 = round(g["left"]), round(g["top"])
    f = frame(t=o["t"] + (o["end"] - o["start"]) / 2)[y0:y0 + h, x0:x0 + w]
    m = a[..., 3] == 255
    d = np.abs(f[m] - a[..., :3][m]).mean()
    lg.append((o["id"], round(float(d), 1), y0, round((y0 + h / 2) / H, 3)))
if lg:
    check("10 logo stickers visible at their rect (mean abs diff under opaque logo px <= 25)", all(d <= 25 for _, d, _, _ in lg),
          "; ".join(f"{i} diff {d}, top {y}px, centre {c:.0%} from top" for i, d, y, c in lg))
# 11 event SFX (style audio.event_sfx): every logo / paper card / card item has its SFX at the measured offset (±1 frame), and
# each is audible in the render (high-passed render audio vs the sample, normalised cross-correlation >= 0.3 near its time)
EV = style["audio"]["event_sfx"]
want = []
gsp = {g["id"]: g for g in (json.loads(gp.read_text()) if gp.is_file() else [])}
for o in over:
    if o.get("rect"):
        want.append((EV["overlay_pop_in"]["sfx"], o["t"] + EV["overlay_pop_in"]["offset_s"], o["id"]))
    g = next((g for k, g in gsp.items() if Path(o["src"]).name.startswith(k + "-")), None)
    if g:
        want += [(nm, o["t"] + off, o["id"]) for nm, off in zip(EV["card_in"]["sfx"], EV["card_in"]["offset_s"])]
        want += [(EV["overlay_pop_in"]["sfx"], o["t"] + it["t_rel"] + EV["overlay_pop_in"]["offset_s"], o["id"] + ("#item0" if k == 0 else ""))
                 for k, it in enumerate(g["items"])]
miss, quiet, ccs, exempt = [], [], [], []
# 2026-10-03 (style audio.event_sfx.card_in.first_item_click_may_be_masked): a card's FIRST item click that sounds inside
# that card's ruffle (ruffle onset .. onset + its active length) may be masked: still required at its offset, audibility not checked.
# Nothing else is exempt: other items, logos, the card-in click and the ruffle itself keep the NCC >= 0.3 rule.
MASK_OK = EV["card_in"].get("first_item_click_may_be_masked", False)


def in_ruffle(t, oid):
    for r in (x for x in edl["sfx"] if x["name"] == EV["card_in"]["sfx"][1] and x["id"].startswith(f"sfx-{oid}-in")):
        a = np.abs(sfx_pcm(r))
        act = np.where(a > a.max() * 10 ** (-40 / 20))[0] if len(a) else []
        if len(act) and r["t"] + act[0] / 24000 <= t <= r["t"] + act[-1] / 24000:
            return True
    return False
ab = subprocess.run(["ffmpeg", "-v", "error", "-i", str(mp4), "-ac", "1", "-ar", "24000", "-af", "highpass=f=1500", "-f", "f32le", "-"], capture_output=True).stdout
A_ = np.frombuffer(ab, np.float32).astype(float)
for nm, t, oid in want:
    on_ = {x["id"]: onset(x) for x in edl["sfx"] if x["name"] == nm}  # sound onset = EDL t + the file's lead silence
    hit = [x for x in edl["sfx"] if x["name"] == nm and abs(round((x["t"] + on_[x["id"]]) * FPS) - round(t * FPS)) <= 1]
    if not hit and not any(x["name"] == nm and abs(x["t"] + on_[x["id"]] - t) < 0.12 for x in edl["sfx"]):
        miss.append(f"{nm}@{t:.2f}({oid})")
        continue
    x = (hit or [x for x in edl["sfx"] if x["name"] == nm and abs(x["t"] + on_[x["id"]] - t) < 0.12])[0]
    lead = on_[x["id"]]
    if MASK_OK and oid.endswith("#item0") and in_ruffle(x["t"] + lead, oid.split("#")[0]):
        exempt.append(f"{nm}@{x['t'] + lead:.2f} ({oid.split('#')[0]} first item, inside its ruffle: audibility not checked, 2026-10-03)")
        continue
    tpl = sfx_pcm(x, hp=True)[int(lead * 24000):int(lead * 24000) + 4800]
    a0 = int((x["t"] + lead - 0.03) * 24000); w = A_[a0:a0 + len(tpl) + 1440]
    tz = (tpl - tpl.mean()) / (np.linalg.norm(tpl - tpl.mean()) + 1e-12)
    cc = max(float(np.dot(tz, w[k:k + len(tpl)]) / (np.linalg.norm(w[k:k + len(tpl)]) + 1e-12)) for k in range(0, len(w) - len(tpl), 24))
    ccs.append(round(cc, 2))
    if cc < 0.3:
        quiet.append(f"{nm}@{x['t']:.2f} ncc {cc:.2f}")
if want:
    check("11 event SFX: logo click, card click + ruffle, one click per card item, at the measured offsets (±1 frame) and audible (NCC >= 0.3)",
          not miss and not quiet, "; ".join(miss + quiet) or f"{len(want)} events, NCC {ccs}" + (f"; exempt: {'; '.join(exempt)}" if exempt else ""))
print("TALK CHECKS " + ("PASS" if not fails else f"FAIL: {fails}"))
sys.exit(1 if fails else 0)
