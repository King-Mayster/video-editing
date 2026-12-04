"""Turn the photos in one folder into short silent clips so every route treats them as footage.

usage: stills.py <folder> [--secs 3]
Each jpg/jpeg/png/heic/heif becomes <name>-photo.mp4 next to it (original size, long side capped at 1920, 30 fps);
the route's own reframe fits it to the canvas. HEIC goes through macOS sips first. Re-runs skip finished clips.
"""
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

PHOTOS = {".jpg", ".jpeg", ".png", ".heic", ".heif"}
FIT = "scale='min(1920\\,iw)':'min(1920\\,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,format=yuv420p"


def encode(src, out, secs):
    tmp = out.with_name(f".{out.name}.part")
    r = subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-loop", "1", "-framerate", "30", "-i", str(src),
                        "-t", str(secs), "-vf", FIT, "-c:v", "libx264", "-crf", "18", "-movflags", "+faststart",
                        "-f", "mp4", str(tmp)], capture_output=True, text=True)
    if r.returncode:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(r.stderr[-300:])
    tmp.rename(out)


def convert(photo, secs):
    out = photo.with_name(f"{photo.stem}-photo.mp4")
    if out.exists() and out.stat().st_mtime > photo.stat().st_mtime:
        return "kept"
    if photo.suffix.lower() in (".heic", ".heif"):
        with tempfile.TemporaryDirectory() as t:
            jpg = Path(t) / "p.jpg"
            r = subprocess.run(["sips", "-s", "format", "jpeg", str(photo), "--out", str(jpg)], capture_output=True, text=True)
            if r.returncode or not jpg.exists():
                raise RuntimeError("macOS could not open this HEIC photo")
            encode(jpg, out, secs)
    else:
        encode(photo, out, secs)
    return "made"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--secs", type=float, default=3)
    a = ap.parse_args()
    folder = Path(a.folder)
    if not folder.is_dir():
        sys.exit(f"stills: folder not found: {folder}")
    photos = sorted(p for p in folder.iterdir() if p.suffix.lower() in PHOTOS and not p.name.startswith("."))
    failed = 0
    for p in photos:
        try:
            print(f"  {p.name}: {convert(p, a.secs)}", flush=True)
        except RuntimeError as err:
            failed += 1
            print(f"  {p.name}: FAILED {err}", flush=True)
    print(f"stills: {len(photos)} photos, {failed} failed", flush=True)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
