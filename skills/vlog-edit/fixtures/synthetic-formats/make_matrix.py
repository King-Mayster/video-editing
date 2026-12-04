"""Footage matrix for the formats e2e: every source kind a creator brings, generated with ffmpeg lavfi (nothing ships).

  make_matrix.py <dir>      -> <dir>/src/<case>.<ext> + <dir>/cases.json; idempotent

Each patch clip is 5 vertical bars (x fifths): Y 71, 126, 180 (HLG reference white), a saturated red, Y 235; 2 s, silent
stereo audio. The bars are 8-bit limited-range code values; 10-bit cases carry the same values x4. Exit 4 (UNVERIFIED) when
this ffmpeg lacks an encoder a case needs: the case is reported missing, never passed.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

BARS = [(71, 128, 128), (126, 128, 128), (180, 128, 128), (100, 110, 200), (235, 128, 128)]
# name: (ext, encoder args, size, fps, tags (primaries, trc, matrix, range) or None, rotation, kind, expected)
# kind "patch" = the 5 bars; "flat" = one Y 180 field (rotation-invariant). expected: what a correct proxy shows
# (portrait / landscape) and the colour oracle: "apple" = avconvert's own SDR conversion of the same file (HDR only:
# avconvert passes wide-gamut SDR through as P3 / bt2020), "apple709" = Apple's decode of the file to BT.709 RGB
# (AVFoundation, export/plugin/oracles/apple709.swift in the source repo; for wide-gamut SDR), "self" = the source's own values (bt709 SDR).
X265 = ["-c:v", "libx265", "-pix_fmt", "yuv420p10le", "-tag:v", "hvc1"]
X264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "8", "-pix_fmt", "yuv420p"]
CASES = {
    "hlg": ("mov", X265, (1920, 1080), 30, ("bt2020", "arib-std-b67", "bt2020nc", "tv"), 0, "patch", "apple"),
    "pq": ("mov", X265, (1920, 1080), 30, ("bt2020", "smpte2084", "bt2020nc", "tv"), 0, "patch", "apple"),
    "p3": ("mov", X264, (1920, 1080), 30, ("smpte432", "bt709", "smpte170m", "pc"), 0, "patch", "apple709"),
    "sdr709": ("mp4", X264, (1920, 1080), 30, ("bt709", "bt709", "bt709", "tv"), 0, "patch", "self"),
    "untagged": ("mp4", X264, (1920, 1080), 30, None, 0, "patch", "self"),
    "bt2020sdr": ("mov", X265, (1920, 1080), 30, ("bt2020", "bt2020-10", "bt2020nc", "tv"), 0, "patch", "apple709"),
    "hlgrot": ("mov", X265, (1920, 1080), 30, ("bt2020", "arib-std-b67", "bt2020nc", "tv"), 90, "flat", "apple"),
    "uhd60": ("mp4", X264, (3840, 2160), 60, ("bt709", "bt709", "bt709", "tv"), 0, "patch", "self"),
    "prores": ("mov", ["-c:v", "prores_ks", "-profile:v", "3", "-pix_fmt", "yuv422p10le"], (1920, 1080), 30,
               ("bt709", "bt709", "bt709", "tv"), 0, "patch", "self"),
    "vp9": ("webm", ["-c:v", "libvpx-vp9", "-crf", "10", "-b:v", "0", "-pix_fmt", "yuv420p"], (1920, 1080), 30,
            ("bt709", "bt709", "bt709", "tv"), 0, "patch", "self"),
    "av1": ("mp4", ["-c:v", "libsvtav1", "-crf", "20", "-pix_fmt", "yuv420p"], (1920, 1080), 30,
            ("bt709", "bt709", "bt709", "tv"), 0, "patch", "self"),
}


def encoders():
    out = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    return {ln.split()[1] for ln in out.splitlines()[10:] if len(ln.split()) > 1}


def video(kind, size, fps):
    w, h = size
    if kind == "flat":
        return f"nullsrc=s={w}x{h}:r={fps}:d=2,format=yuv420p,geq=lum=180:cb=128:cr=128", 1
    bw = w // 5
    srcs = [f"nullsrc=s={bw}x{h}:r={fps}:d=2,format=yuv420p,geq=lum={y}:cb={u}:cr={v}" for y, u, v in BARS]
    return srcs, 5


def make(d, name, spec, have):
    ext, enc, size, fps, tags, rot, kind, oracle = spec
    out = d / "src" / f"{name}.{ext}"
    need = enc[enc.index("-c:v") + 1]
    if need not in have:
        return {"missing_encoder": need}
    if not out.is_file():
        srcs, n = video(kind, size, fps)
        srcs = [srcs] if isinstance(srcs, str) else srcs
        args = []
        for s in srcs:
            args += ["-f", "lavfi", "-i", s]
        args += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        chain = f"{''.join(f'[{i}:v]' for i in range(n))}hstack={n}" if n > 1 else "[0:v]null"
        hi = "10le" in " ".join(enc)
        chain += ",format=yuv420p10le" if hi else ""
        meta = []
        if tags:
            p, t, m, r = tags
            chain += f",setparams=range={r}:color_primaries={p}:color_trc={t}:colorspace={m}"
            meta = ["-color_primaries", p, "-color_trc", t, "-colorspace", m, "-color_range", r]
            if "libx265" in enc:
                meta += ["-x265-params", f"log-level=error:colorprim={p}:transfer={t}:colormatrix={m}:range={'full' if r == 'pc' else 'limited'}"]
        tmp = out.with_suffix(f".part.{ext}")
        acodec = ["-c:a", "libopus"] if ext == "webm" else ["-c:a", "aac"]
        subprocess.run(["ffmpeg", "-v", "error", "-y", *args, "-filter_complex", chain + "[v]", "-map", "[v]", "-map", f"{n}:a",
                        "-t", "2", *enc, *meta, *acodec, str(tmp)], check=True,
                       env={**os.environ, "SVT_LOG": "1"})
        if rot:
            # display rotation (phone portrait): coded landscape + a display matrix, as an iPhone writes it
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-display_rotation", str(rot), "-i", str(tmp), "-c", "copy", str(out)], check=True)
            tmp.unlink()
        else:
            tmp.rename(out)
    portrait = (size[1] > size[0]) != bool(rot % 180)
    return {"src": str(out), "kind": kind, "oracle": oracle, "portrait": portrait, "fps": fps,
            "transfer": tags[1] if tags else None, "display": [size[1], size[0]] if rot % 180 else list(size)}


def main():
    d = Path(sys.argv[1])
    (d / "src").mkdir(parents=True, exist_ok=True)
    have = encoders()
    cases = {name: make(d, name, spec, have) for name, spec in CASES.items()}
    (d / "cases.json").write_text(json.dumps(cases, indent=1))
    miss = {k: v["missing_encoder"] for k, v in cases.items() if "missing_encoder" in v}
    for k, v in cases.items():
        print(f"{k:10s} {'MISSING encoder ' + v['missing_encoder'] if 'missing_encoder' in v else v['src']}")
    if miss:
        print(f"UNVERIFIED: this ffmpeg cannot make {sorted(miss)}")
        sys.exit(4)


if __name__ == "__main__":
    main()
