"""Per-clip HLG -> SDR conversion fitted to Apple's own (avconvert), for clips where the shared fitted LUT misbehaves.

  hlg_fit.py <job-dir> <clip> [<clip> ...]        # writes <job>/work/hlg/<clip>.cube + <clip>.json (cached)

Why (2026-10-03): render.hlg_lut was fitted on outdoor iPhone footage. On an indoor take (white wall, warm lamp) it came
out ~25 levels too bright (p50 219 vs Apple 193), clipped the wall (236/224/209 vs Apple 207/197/182) and was flatter (sat 0.149 vs
0.173): mean abs diff 16.8 vs Apple. iPhone HDR is tone-mapped by Apple per scene; one global curve cannot match every clip.
Method (measured, not a grade): Apple's conversion of 3 two-second sections (25/55/85% of the clip) is the target; base = the
same parametric HLG chain as render.hlg_lut with SDR white W and knee k from a small grid, then one monotone 1D curve per channel
(binned medians, 33 knots) fitted on two sections and scored on the held-out third; the best base is refit on all three and
baked with its curves into a 33^3 .cube. The json records the target, the errors (before / held-out / all) and the params.
render.py (load_hlg_fits) uses <job>/work/hlg/<clip>.cube for that clip instead of the shared LUT; other clips are unchanged.
"""

import itertools
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

W_, H_ = 270, 480
A_, B_, C_ = 0.17883277, 0.28466892, 0.55991073
LUM = np.array([0.2627, 0.6780, 0.0593])
M709 = np.array([[1.6605, -0.5876, -0.0728], [-0.1246, 1.1329, -0.0083], [-0.0182, -0.1006, 1.1187]])


def conv(e, W, k):
    lin = np.where(e <= 0.5, e * e / 3, (np.exp((e - C_) / A_) + B_) / 12)
    disp = 1000 / W * np.maximum(lin @ LUM, 1e-6)[..., None] ** 0.2 * lin
    y = disp @ LUM
    disp = disp * (np.where(y <= k, y, k + (1 - k) * np.tanh((y - k) / (1 - k))) / np.maximum(y, 1e-9))[..., None]
    return np.clip(disp @ M709.T, 0, 1) ** (1 / 2.4) * 255


def hlg_frame(src, t):
    b = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(src), "-frames:v", "1", "-vf",
                        f"scale=in_color_matrix=bt2020:in_range=tv,format=gbrp16le,scale={W_}:{H_}:flags=area", "-f", "rawvideo",
                        "-pix_fmt", "gbrp16le", "-"], capture_output=True, check=True).stdout
    p = np.frombuffer(b, np.uint16).reshape(3, H_, W_).astype(float) / 65535
    return np.stack([p[2], p[0], p[1]], -1)


def sdr_frame(src, t):
    b = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(src), "-frames:v", "1", "-vf",
                        f"scale={W_}:{H_}:flags=area:in_color_matrix=bt709:in_range=tv:out_range=pc,format=rgb24", "-f", "rawvideo", "-"],
                       capture_output=True, check=True).stdout
    return np.frombuffer(b, np.uint8).reshape(H_, W_, 3).astype(float)


def fit_curves(pairs, W, k):
    cur = []
    knots = np.linspace(0, 255, 33)
    for ch in range(3):
        xs = np.concatenate([conv(e, W, k)[..., ch].ravel() for e, _ in pairs])
        ys = np.concatenate([a[..., ch].ravel() for _, a in pairs])
        v = np.array([np.median(ys[np.abs(xs - kn) < 8]) if (np.abs(xs - kn) < 8).sum() > 50 else np.nan for kn in knots])
        ok = ~np.isnan(v)
        v = np.maximum.accumulate(np.interp(knots, knots[ok], v[ok]))
        cur.append(v.tolist())
    return knots.tolist(), cur


def apply(img, knots, cur):
    return np.stack([np.interp(img[..., c], knots, cur[c]) for c in range(3)], -1)


def fit(job, clip, src, dur):
    d = job / "work/hlg"
    d.mkdir(parents=True, exist_ok=True)
    cube, meta = d / f"{clip}.cube", d / f"{clip}.json"
    if cube.is_file() and meta.is_file() and cube.stat().st_mtime > Path(src).stat().st_mtime:
        return json.loads(meta.read_text())
    secs = {}
    for q in (0.25, 0.55, 0.85):
        a = round(max(0.0, min(dur - 2.2, dur * q)), 2)
        ref = d / f"{clip}-apple-{a:.2f}.mov"
        if not ref.is_file():
            subprocess.run(["avconvert", "-s", str(src), "-p", "Preset1920x1080", "-o", str(ref), "--start", str(a), "--duration", "2",
                            "--replace"], check=True, capture_output=True)
        secs[a] = [(hlg_frame(src, a + dt), sdr_frame(ref, dt)) for dt in (0.4, 1.0, 1.6)]
    allp = [p for v in secs.values() for p in v]
    before = float(np.mean([np.abs(conv(e, 600, 0.75) - s).mean() for e, s in allp]))
    scores = []
    for W, k in itertools.product([600, 700, 800, 900, 1000], [0.2, 0.35, 0.5, 0.65, 0.75]):
        ho = []
        for test in secs:
            kn, cur = fit_curves([p for a, v in secs.items() if a != test for p in v], W, k)
            ho.append(np.mean([np.abs(apply(conv(e, W, k), kn, cur) - s).mean() for e, s in secs[test]]))
        scores.append((float(np.mean(ho)), W, k))
    held, W, k = min(scores)
    kn, cur = fit_curves(allp, W, k)
    after = float(np.mean([np.abs(apply(conv(e, W, k), kn, cur) - s).mean() for e, s in allp]))
    n = 33
    g = np.linspace(0, 1, n)
    bb, gg, rr = np.meshgrid(g, g, g, indexing="ij")  # .cube order: R fastest
    e = np.stack([rr, gg, bb], -1).reshape(-1, 3)
    rgb = np.clip(apply(conv(e, W, k), kn, cur) / 255, 0, 1)
    cube.write_text(f"LUT_3D_SIZE {n}\n" + "\n".join(f"{x:.6f} {y:.6f} {z:.6f}" for x, y, z in rgb) + "\n")
    m = {"clip": clip, "src": str(src), "target": "Apple avconvert Preset1920x1080 (macOS HDR->SDR)", "sections_s": list(secs),
         "base": {"sdr_white_nits": W, "knee": k}, "mean_abs_diff_vs_apple": {"shared_lut_600_0.75": round(before, 2),
         "fit_held_out_section": round(held, 2), "fit_all_sections": round(after, 2)}, "curves": {"knots": kn, "rgb": cur}}
    meta.write_text(json.dumps(m, indent=1))
    return m


def main():
    job = Path(sys.argv[1]).resolve()
    man = {c["clip"]: c for c in json.loads((job / "input/manifest.json").read_text())["clips"]}
    for clip in sys.argv[2:]:
        c = man[clip]
        tr = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=color_transfer", "-of", "csv=p=0",
                             c["src"]], capture_output=True, text=True).stdout.strip().strip(",")
        if tr != "arib-std-b67":
            print(f"{clip}: not HLG ({tr}); skipped")
            continue
        m = fit(job, clip, c["src"], c["duration"])
        print(f"{clip}: base W {m['base']['sdr_white_nits']} knee {m['base']['knee']}; mean abs diff vs Apple "
              f"{m['mean_abs_diff_vs_apple']['shared_lut_600_0.75']} (shared LUT) -> {m['mean_abs_diff_vs_apple']['fit_held_out_section']} "
              f"(held-out) / {m['mean_abs_diff_vs_apple']['fit_all_sections']} (all)")


if __name__ == "__main__":
    main()
