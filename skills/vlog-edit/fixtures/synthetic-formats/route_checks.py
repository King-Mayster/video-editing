"""Per-format checks on a finished route e2e job (synthetic-short-e2e / synthetic-talk-e2e).

  route_checks.py <job> <vertical|youtube> <vo_short|talk>

Canvas (EDL + render), route key, frames = EDL, no blind crop flags, every text box inside this file's own safe rect
for the format, logo rect inside the canvas, paper_card at youtube skipped with a plain note. Exit 1 on any FAIL.
The safe rects are written here, not imported, so the check does not trust the code it checks.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

from PIL import Image

FRAMES = {"vertical": (1080, 1920), "youtube": (1920, 1080)}
# fractions of the frame kept clear: top, bottom, left, right
SAFE = {"vertical": (0.125, 0.25, 0.06, 0.13), "youtube": (0.05, 0.05, 0.05, 0.05)}
fails = []


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}")
    if not ok:
        fails.append(name)


def main():
    job, fmt, route = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    W, H = FRAMES[fmt]
    edl_p = job / "edit/edl.json"
    check("EDL exists", edl_p.is_file())
    if not edl_p.is_file():
        sys.exit(1)
    edl = json.loads(edl_p.read_text())
    check(f"EDL canvas {W}x{H}", (edl["width"], edl["height"]) == (W, H), f"{edl['width']}x{edl['height']}")
    check("EDL route", edl.get("route") == ("talk" if route == "talk" else "short"), edl.get("route"))
    mp4 = job / "work/e2e.mp4"
    check("render exists", mp4.is_file())
    if mp4.is_file():
        v = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                                       "-of", "json", str(mp4)], capture_output=True, text=True).stdout)["streams"][0]
        check(f"render canvas {W}x{H}", (v["width"], v["height"]) == (W, H), f"{v['width']}x{v['height']}")
    qc_p = job / "work/e2e.qc.txt"
    q = qc_p.read_text() if qc_p.is_file() else ""
    ef, rf = re.search(r"expected_frames: (\d+)", q), re.search(r"rendered_frames: (\d+)", q)
    check("frames = EDL", bool(ef and rf) and ef.group(1) == rf.group(1), f"{rf and rf.group(1)} vs {ef and ef.group(1)}")
    check("duration_ok", "duration_ok: yes" in q)
    log = (job / "out/render.log").read_text() if (job / "out/render.log").is_file() else ""
    blind = [ln.strip() for ln in log.splitlines() if "portrait at scale" in ln or "would show bars" in ln or "would letterbox" in ln]
    check("no blind crop / bars flags", not blind, blind[:3])
    boxes = [ln.split()[1:] for ln in q.splitlines() if ln.startswith("text_bbox:")]
    texts = [x for x in edl.get("text", [])]
    check("render reports a text_bbox per text item", texts == [] or len(boxes) >= len(texts), f"{len(boxes)} boxes, {len(texts)} texts")
    t, b, l_, r = SAFE[fmt]
    out = []
    for bx in boxes:
        tid, x0, y0, x1, y1 = bx[0], *map(float, bx[1:5])
        if x0 < l_ * W - 0.5 or x1 > (1 - r) * W + 0.5 or y0 < t * H - 0.5 or y1 > (1 - b) * H + 0.5:
            out.append(f"{tid} [{x0:.0f},{y0:.0f},{x1:.0f},{y1:.0f}]")
    check(f"text inside the {fmt} safe zone (t{t} b{b} l{l_} r{r})", not out, out[:4])
    if route == "vo_short":  # voiceover-short captions (2026-10-20 direction): centred calm captions on vertical, lower third on 16:9
        cid = {x["id"] for x in texts if x["kind"] == "caption"}
        cb = [tuple(map(float, bx[1:5])) for bx in boxes if bx[0] in cid]
        check("captions drawn", bool(cb), f"{len(cb)} caption boxes")
        if fmt == "vertical":
            off = [f"{(y0 + y1) / 2:.0f}" for x0, y0, x1, y1 in cb if not 0.45 * H <= (y0 + y1) / 2 <= 0.55 * H]
            check("vertical captions centred in the frame (box centre y in 45-55% of the height)", not off, off[:4])
            offx = [f"{(x0 + x1) / 2:.0f}" for x0, y0, x1, y1 in cb if abs((x0 + x1) / 2 - W / 2) > 0.02 * W]
            check("vertical captions centred left-right (+/-2% of the width)", not offx, offx[:4])
        else:
            off = [f"{(y0 + y1) / 2:.0f}" for x0, y0, x1, y1 in cb if (y0 + y1) / 2 < 0.75 * H]
            check("16:9 captions in the lower area (box centre below 75% of the height)", not off, off[:4])
        lock = [x for x in texts if x["kind"] in ("series-title", "series-day")]
        check("lockup present", bool(lock), len(lock))
        check("lockup in white (no gold accent)", all(x.get("color", "").upper() == "#FFFFFF" for x in lock), sorted({x.get("color") for x in lock}))
        check("lockup in sentence case, not all caps", all(any(ch.islower() for ch in x["content"]) for x in lock),
              sorted({x["content"] for x in lock}))
        caps = [x["content"] for x in texts if x["kind"] == "caption"]
        check("captions in sentence case, not all caps", caps and all(any(ch.islower() for ch in c) for c in caps if any(ch.isalpha() for ch in c)),
              caps[:3])
    for s in edl["segments"]:
        if s.get("rect"):
            im = Image.open(s["src"])
            dw = s["rect"]["w"] * W
            dh = dw * im.height / im.width
            left, top = W / 2 + s["rect"]["x"] * W / 2 - dw / 2, H / 2 - s["rect"]["y"] * H / 2 - dh / 2
            check(f"sticker {s['id']} inside the canvas", left >= 0 and top >= 0 and left + dw <= W and top + dh <= H,
                  f"[{left:.0f},{top:.0f},{left + dw:.0f},{top + dh:.0f}]")
    if route == "talk":
        paper = [s for s in edl["segments"] if "/gfx/paper-" in s["src"]]
        flags = json.loads((job / "edit/pacing.json").read_text()).get("flags", [])
        if fmt == "youtube":
            check("paper_card skipped at youtube", not paper, [s["id"] for s in paper])
            check("paper_card skip note in pacing flags", any("paper_card" in f and "skipped" in f for f in flags), flags)
        else:
            check("paper_card built at vertical", bool(paper))
    print(f"ROUTE CHECKS {route} {fmt} " + ("PASS" if not fails else f"FAIL ({len(fails)})"))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
