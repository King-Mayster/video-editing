"""Contact sheets from proxies: 1 frame / 2 s (min 4 per clip), 3x3 tiles of 480x270,
clip id + clip-relative timestamp burned in. -> log/sheets/Cxxxx-NN.jpg. Idempotent."""

import argparse
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

TW, TH, COLS, ROWS, STEP, MIN_FRAMES = 480, 270, 3, 3, 2.0, 4
FONT = ImageFont.truetype("/System/Library/Fonts/Menlo.ttc", 30)
SMALL = ImageFont.truetype("/System/Library/Fonts/Menlo.ttc", 20)


STRIP = 36  # label strip under the frame when a tile size is given


def sheets_for(proxy, duration, out_dir, times=None, tile=None):
    """times: the sampled seconds (learn.plan_frames); default the 2 s grid above. tile: (w, h) of the frame area (learn.py
    passes (270, 480) for 9:16 sources); the id + time label then sits in a STRIP-px band under the frame, never over it.
    Default None = the 480x270 tiles with the label burned over the frame (shotlog, byte-identical)."""
    clip = proxy.stem
    existing = sorted(out_dir.glob(f"{clip}-*.jpg"))
    if existing and all(p.stat().st_mtime > proxy.stat().st_mtime for p in existing):
        return clip, 0
    if times is None:
        n = max(MIN_FRAMES, int(duration // STEP) + 1)
        times = [i * STEP for i in range(n)] if n > MIN_FRAMES else [duration * (i + 0.5) / n for i in range(n)]
    times = [min(t, max(duration - 0.05, 0)) for t in times]
    tw, th = tile or (TW, TH)
    ch = th + (STRIP if tile else 0)
    fit = f"scale={tw}:{th}:force_original_aspect_ratio=decrease,pad={tw}:{th}:(ow-iw)/2:(oh-ih)/2"
    frames = []
    for t in times:
        r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{t:.3f}", "-i", str(proxy),
                            "-frames:v", "1", "-vf", fit, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                           capture_output=True)
        img = (Image.frombytes("RGB", (tw, th), r.stdout) if len(r.stdout) == tw * th * 3
               else Image.new("RGB", (tw, th), (40, 0, 0)))
        label = f"{clip}  {int(t // 60):02d}:{t % 60:04.1f}"
        if tile:
            cell = Image.new("RGB", (tw, ch), (0, 0, 0))
            cell.paste(img, (0, 0))
            ImageDraw.Draw(cell).text((6, th + 6), label, font=SMALL, fill=(255, 235, 0))
            img = cell
        else:
            d = ImageDraw.Draw(img)
            x0, y0, x1, y1 = d.textbbox((10, 8), label, font=FONT)
            d.rectangle((x0 - 6, y0 - 4, x1 + 6, y1 + 4), fill=(0, 0, 0))
            d.text((10, 8), label, font=FONT, fill=(255, 235, 0))
        frames.append(img)
    for p in existing:
        p.unlink()
    per = COLS * ROWS
    for s in range(0, len(frames), per):
        sheet = Image.new("RGB", (tw * COLS, ch * ROWS), (16, 16, 16))
        for i, img in enumerate(frames[s:s + per]):
            sheet.paste(img, ((i % COLS) * tw, (i // COLS) * ch))
        sheet.save(out_dir / f"{clip}-{s // per + 1:02d}.jpg", quality=80)
    return clip, (len(frames) + per - 1) // per


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--jobs", type=int, default=6)
    a = ap.parse_args()
    job = Path(a.job)
    out = job / "log/sheets"
    out.mkdir(parents=True, exist_ok=True)
    dur = {c["clip"]: c["duration"] for c in json.loads((job / "input/manifest.json").read_text())["clips"]}
    proxies = [job / f"proxy/{c}.mp4" for c in dur if (job / f"proxy/{c}.mp4").exists()]
    with ThreadPoolExecutor(a.jobs) as ex:
        done = list(ex.map(lambda p: sheets_for(p, dur[p.stem], out), proxies))
    made = sum(1 for _, n in done if n)
    print(f"sheets: {len(proxies)} proxies, {made} clips (re)built, {len(list(out.glob('*.jpg')))} sheets total")


if __name__ == "__main__":
    main()
