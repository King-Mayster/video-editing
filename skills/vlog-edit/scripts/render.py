"""U7: EDL -> work/cut-vN.mp4 (1920x1080 or, for a short-form EDL, 1080x1920; 30 fps) + work/cut-vN.qc.txt.

  render.py EDL [--job DIR] [--until 120] [--name cut-v3]
  render.py EDL --review-times        timestamps a review sub-agent should extract

Video: every main/overlay segment is re-encoded from the ORIGINAL file (-ss before -i,
h264_videotoolbox, never -c copy), conformed to 30 fps, filled to 16:9 (vertical clips at
1.78x, no bars), then concatenated with identical parameters. Overlay cutaways and text
cards go on in one composite pass. An ffmpeg without libfreetype has no drawtext,
so text cards are drawn with Pillow in the style's lock font (style.json fonts) and overlaid as alpha movies; the typewriter
in-animation is one image per revealed character.

Audio: ONE filtergraph over projects/<job>/audio/<clip>.wav: sample-exact atrim/concat,
per-clip loudness levelling (fixes.audio_norm), music bed ducked under dialogue with
a per-segment gain envelope (deeper where quiet speech would be masked), SFX, then two-pass loudnorm to edl.audio_target. Muxed with -c:v copy.

Short form (EDL 1080x1920, a vertical style): every shot is filled + reframed by reframe.py (the same
numbers the CapCut writer uses), stills are looped images, caption / series-title / series-day cards are Pillow-drawn
from the EDL style's text block (emoji via Apple Color Emoji), recorded voiceover[] is mixed on the dialogue bus.

Anything in the EDL the render cannot build is printed and written to the qc file under
`flagged:` -- never silently dropped.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reframe import fit_frame
from reframe import frame as reframe_frame
from reframe import rect_frame
import stylecfg
import userenv

FPS = 30
SR = 48000
SPF = SR // FPS  # samples per frame, exact at 30 fps
W, H = 1920, 1080
ROOT = userenv.REPO
SCHEMA = Path(__file__).resolve().parents[1] / "schemas/edl.schema.json"
STYLE = ROOT / "styles/vlog/style.json"
# long-form defaults; an install without styles/vlog (talk route only) never reaches the code that needs them (H1)
_VLOG = json.loads(STYLE.read_text()) if STYLE.is_file() else {"fonts": {"lock": {"font": None}, "file": ""}, "canvas": {"vertical_clip_fill_scale": 1.0}}
_FONTS = _VLOG["fonts"]
LOCK_FONT = _FONTS["lock"]["font"]
FILL_SCALE = _VLOG["canvas"]["vertical_clip_fill_scale"]
FONT = ROOT / _FONTS["file"]
VENC = ["-c:v", "h264_videotoolbox", "-b:v", "16M", "-maxrate", "24M", "-bufsize", "32M", "-profile:v", "high",
        "-pix_fmt", "yuv420p", "-r", str(FPS), "-video_track_timescale", "15360"]
MIN_FREE_GB = 10  # intermediates are pruned during the render (peak ~2x output)
MIN_FREE_GB_AUDIO_ONLY = 10  # an audio-only pass peaks at ~1x output + mix wav; kept at the full floor

# CapCut size -> cap height in px at 1080p (location title 26-29 ~ 150-170 px, style.md)
CAP_PX_PER_CAPCUT = 5.75
KIND_DEFAULTS = {
    "location-title": {"size": 28, "color": "#F5CE0A", "shadow": True, "border": False, "in": "Typewriter", "in_s": 0.5},
    "section-label": {"size": 15, "color": "#F5CE0A", "shadow": True, "border": False, "in": "Typewriter", "in_s": 0.5},
    "context-line": {"size": 10, "color": "#FFFFFF", "shadow": False, "border": True, "in": "Typing Cursor", "in_s": 0.6},
}
OUT_FADE_S = 0.4
TEXT_SFX_TAIL_S = 0.2  # an SFX on a text card lasts the card's type-on + this (fade-out inside the tail)
DUCK_RELEASE_MS = 150
DUCK_ATTACK_MS = 15
DUCK_MAX_DB = -30.0  # deepest adaptive duck
SPEECH_OVER_MUSIC_DB = 10.0  # quiet words must sit at least this far above the ducked bed
DUCK_LOG = []
STYLE_EFFECTIVE = {}
# AudioToolbox AAC overshoots true peak ~0.3 dB on this mix; ffmpeg's native aac overshot 1.2 dB (cut-v2 -0.7 dBTP)
AENC = (["-c:a", "aac_at", "-b:a", "320k"] if "aac_at" in subprocess.run(["ffmpeg", "-hide_banner", "-encoders"],
        capture_output=True, text=True).stdout else ["-c:a", "aac", "-b:a", "320k"])
TP_LIMIT_MARGIN_DB = 1.0  # final limiter ceiling under audio_target.tp, leaves room for AAC inter-sample overshoot
BUS_LIMIT_DB = -3.0  # dialogue- and music-bus limiter ceiling (gain staging before the mix)
BUS_COMP_BELOW_I_DB = 8.0  # mix-bus compressor threshold under the measured pre-mix loudness (only when LRA > target)
EDL_SHA, EDL_SNAPSHOT = None, None
DUCK_PREROLL_S = 0.05
DUCK_MERGE_S = 0.1
CUT_FADE_S = 0.03  # audio fade in/out at every segment edge (talk cuts, jump cuts); kills seam clicks
FLAGS = []
TEXT_BBOX = []  # (id, x0, y0, x1, y1) of every drawn short-form text card, canvas px: qc `text_bbox:` lines
SAFE = None  # the EDL format's safe rect (stylecfg.FORMATS safe) when the EDL carries a route
SHORT = False
EMOJI_FONT = "/System/Library/Fonts/Apple Color Emoji.ttc"
SHORT_KINDS = ("caption", "series-title", "series-day", "hook-title", "series-tag")


def flag(msg):
    FLAGS.append(msg)
    print(f"FLAG: {msg}", flush=True)


def sh(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, **({"text": True} | kw))
    if r.returncode:
        sys.exit(f"command failed ({r.returncode}): {' '.join(map(str, cmd))[:400]}\n{r.stderr[-2000:]}")
    return r


def fr(t):
    return round(t * FPS)


def seg_len(s):
    return (s["end"] - s["start"]) / s.get("speed", 1.0)


def clip_id(s):
    return s.get("clip") or Path(s["src"]).stem


# ---------------------------------------------------------------- timeline

def plan(edl, until):
    main = sorted((s for s in edl["segments"] if s["track"] == "main"), key=lambda s: s["t"])
    end = fr(main[-1]["t"] + seg_len(main[-1]))
    T = min(end, fr(until)) if until else end
    items, cursor = [], 0
    for s in main:
        f0, f1 = fr(s["t"]), fr(s["t"] + seg_len(s))
        if f0 > cursor:
            flag(f"gap on main track {cursor / FPS:.3f}-{f0 / FPS:.3f}s filled with black")
            items.append({"id": f"gap{cursor}", "black": True, "f0": cursor, "f1": min(f0, T)})
        elif f0 < cursor:
            if cursor - f0 > 1:
                sys.exit(f"main track overlap at segment {s['id']} ({f0 / FPS:.3f}s < {cursor / FPS:.3f}s)")
            f0 = cursor
        if f0 >= T:
            break
        items.append({**s, "f0": f0, "f1": min(f1, T)})
        cursor = f1
    items = [i for i in items if i["f1"] > i["f0"]]
    overlays = []
    for s in sorted((s for s in edl["segments"] if s["track"] == "overlay"), key=lambda s: (s.get("z", 0), s["t"])):  # composite order = z, then t, then EDL order (later on top); the CapCut writer packs lanes on the same order
        f0, f1 = fr(s["t"]), min(fr(s["t"] + seg_len(s)), T)
        if f0 < T and f1 > f0:
            overlays.append({**s, "f0": f0, "f1": f1})
    return items, overlays, T


# ---------------------------------------------------------------- video

ROTATION_OVERRIDES = {}  # clip -> display rotation to use instead of the file's flag; from <job>/input/rotation_overrides.json


def is_portrait(src, clip=None):
    r = sh(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:stream_side_data=rotation",
            "-of", "json", str(src)])
    v = json.loads(r.stdout)["streams"][0]
    rot = next((int(d["rotation"]) for d in v.get("side_data_list", []) if "rotation" in d), 0)
    rot = ROTATION_OVERRIDES.get(clip, rot)
    w, h = (v["height"], v["width"]) if abs(rot) % 180 == 90 else (v["width"], v["height"])
    return h > w


def rotation_args(clip):
    """Some phone clips carry a wrong rotation flag (e.g. flagged 90, content is upright landscape).
    For a clip in ROTATION_OVERRIDES, ignore the flag and apply the listed rotation ourselves."""
    if clip not in ROTATION_OVERRIDES:
        return [], []
    rot = ROTATION_OVERRIDES[clip] % 360
    vf = {0: [], 90: ["transpose=2"], 180: ["hflip", "vflip"], 270: ["transpose=1"]}[rot]
    return ["-noautorotate"], vf


def video_filter(s, n, fade_in, fade_out):
    speed = s.get("speed", 1.0)
    vf = [f"setpts=(PTS-STARTPTS)/{speed}" if speed != 1.0 else "setpts=PTS-STARTPTS", f"fps={FPS}",
          f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos", f"crop={W}:{H}"]
    sc = s.get("scale", 1.0)
    if not s.get("_portrait") and clip_id(s) in ROTATION_OVERRIDES and abs(sc - FILL_SCALE) < 0.01:
        flag(f"segment {s['id']} {clip_id(s)}: scale {sc} was the vertical fill, but the clip is landscape after its "
             f"rotation override; rendered at 1.0 (EDL should carry scale 1.0)")
        sc = 1.0
    if s.get("_portrait"):
        # EDL scale is CapCut's: a vertical clip at FILL_SCALE (1.78) exactly fills 16:9, which the
        # force_original_aspect_ratio=increase above already does. Only scale beyond that is a punch-in.
        sc = sc / FILL_SCALE
        if sc < 0.99:
            flag(f"segment {s['id']} portrait at scale {s.get('scale', 1.0)} < {FILL_SCALE} would show bars; rendered as fill")
        sc = 1.0 if abs(sc - 1.0) < 0.01 else sc
    if sc > 1.0:
        vf += [f"crop=iw/{sc}:ih/{sc}", f"scale={W}:{H}:flags=lanczos"]
    elif sc < 1.0 and not s.get("_portrait"):
        flag(f"segment {s['id']} scale {sc} < 1 would letterbox; rendered at 1.0")
    vf += ["format=yuv420p", "tpad=stop_mode=clone:stop_duration=2"]
    if fade_in:
        vf.append(f"fade=t=in:st=0:d={fade_in}")
    if fade_out:
        vf.append(f"fade=t=out:st={n / FPS - fade_out:.4f}:d={fade_out}")
    return ",".join(vf)


def display_dims(src, clip=None):
    r = sh(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:stream_side_data=rotation",
            "-of", "json", str(src)])
    v = json.loads(r.stdout)["streams"][0]
    rot = ROTATION_OVERRIDES.get(clip, next((int(d["rotation"]) for d in v.get("side_data_list", []) if "rotation" in d), 0))
    return (v["height"], v["width"]) if abs(rot) % 180 == 90 else (v["width"], v["height"])


def hlg_lut(d):
    """HLG (BT.2100, bt2020) -> SDR BT.709 as a 33^3 .cube, since this ffmpeg has no zscale: inverse OETF, OOTF at 1000
    nits, 600 nits = SDR white (fitted to Apple's own HDR->SDR, avconvert: a source-repo fixture's hlg_compare.py; BT.2408's 203
    came out ~50 levels too bright), luminance shoulder above 0.75, bt2020->709 primaries, clip, 2.4 gamma encode."""
    return hdr_lut(d, "arib-std-b67")


def hdr_lut(d, trc):
    """HDR or wide-gamut SDR (bt2020) -> SDR BT.709 33^3 .cube. HLG: see hlg_lut. PQ (SMPTE ST 2084, HDR10): the PQ EOTF to display nits,
    203 nits = SDR white (BT.2408 reference white, which is also what fits Apple's own PQ->SDR, avconvert: 16-step ramp
    within 6 levels, colour patches within 2; fixtures/synthetic-formats), luminance shoulder above 0.30. Then the same
    bt2020->709 primaries, clip, 2.4 gamma encode as HLG."""
    p = d / {"arib-std-b67": "hlg-to-bt709.cube", "smpte2084": "pq-to-bt709.cube"}.get(trc, "sdr2020-to-bt709.cube")
    if p.is_file():
        return p
    import numpy as np

    n = 33
    g = np.linspace(0, 1, n)
    bb, gg, rr = np.meshgrid(g, g, g, indexing="ij")  # .cube order: R fastest
    e = np.stack([rr, gg, bb], -1).reshape(-1, 3)
    lum = np.array([0.2627, 0.6780, 0.0593])
    if trc == "arib-std-b67":
        a, b, c = 0.17883277, 0.28466892, 0.55991073
        lin = np.where(e <= 0.5, e * e / 3, (np.exp((e - c) / a) + b) / 12)
        disp = 1000 / 600 * np.maximum(lin @ lum, 1e-6)[:, None] ** 0.2 * lin
        k = 0.75
    elif trc != "smpte2084":  # wide-gamut SDR (bt2020 primaries, SDR transfer): BT.709 OETF decode, primaries, clip, OETF
        # encode, no shoulder. Matches Apple's own conversion (AVFoundation, 0 levels off), as the P3 branch does
        disp, k = np.where(e < 0.081, e / 4.5, ((e + 0.099) / 1.099) ** (1 / 0.45)), 1.0
    else:
        m1, m2, c1, c2, c3 = 2610 / 16384, 2523 / 4096 * 128, 3424 / 4096, 2413 / 4096 * 32, 2392 / 4096 * 32
        q = e ** (1 / m2)
        disp = 10000 * (np.maximum(q - c1, 0) / (c2 - c3 * q)) ** (1 / m1) / 203
        k = 0.30
    if k < 1:
        y = disp @ lum
        disp *= (np.where(y <= k, y, k + (1 - k) * np.tanh((y - k) / (1 - k))) / np.maximum(y, 1e-9))[:, None]
    m = np.array([[1.6605, -0.5876, -0.0728], [-0.1246, 1.1329, -0.0083], [-0.0182, -0.1006, 1.1187]])
    rgb = np.clip(disp @ m.T, 0, 1)
    rgb = rgb ** (1 / 2.4) if k < 1 else np.where(rgb < 0.018, 4.5 * rgb, 1.099 * rgb ** 0.45 - 0.099)
    p.write_text(f"LUT_3D_SIZE {n}\n" + "\n".join(f"{x:.6f} {y:.6f} {z:.6f}" for x, y, z in rgb) + "\n")
    return p


def ffpath(p):
    """A file path as a quoted value inside an ffmpeg filter string (lut3d=file=…, movie=…). ffmpeg's filter grammar breaks
    on ' and \\ inside the quotes, and its option parser splits on : and = even after the quotes come off (Finder's
    "shoot 10/20" is "shoot 10:20" on disk). So any path with a character outside a plain safe set is read through a
    symlink in a private temp dir (0700), named by the path's hash. The links are tiny and left for macOS to purge with
    the rest of TMPDIR; a stale one is replaced the next time its path is used."""
    p = Path(p).resolve()
    if re.search(r"[^A-Za-z0-9_./ ,+@%~-]", str(p)):
        import hashlib
        import tempfile

        d = Path(tempfile.gettempdir()) / "video-editor-ffpath"
        d.mkdir(mode=0o700, exist_ok=True)
        d.chmod(0o700)  # an older dir from before this rule
        q = d / f"{hashlib.sha256(str(p).encode()).hexdigest()[:16]}{p.suffix}"
        if not (q.is_symlink() and q.resolve() == p):
            q.unlink(missing_ok=True)
            try:
                q.symlink_to(p)
            except FileExistsError:  # another worker made it first: fine only if it points at the same file
                if q.resolve() != p:
                    sys.exit(f"cannot make a safe link for {p} (another file holds {q})")
        p = q
        if re.search(r"[^A-Za-z0-9_./ ,+@%~-]", str(p)):
            sys.exit(f"the temp folder {d} has a character ffmpeg filters cannot take; set TMPDIR to a plain path")
    return f"'{p}'"


HLG_CLIP_LUT = {}  # clip -> per-clip Apple-fitted cube (hlg_fit.py), loaded by load_hlg_fits(job)


def load_hlg_fits(job):
    """<job>/work/hlg/<clip>.cube (scripts/hlg_fit.py) replaces the shared HLG LUT for that clip only."""
    HLG_CLIP_LUT.update({p.stem: p for p in (Path(job) / "work/hlg").glob("*.cube")})
    return HLG_CLIP_LUT


def source_colour(s, src, lut_dir):
    """Short form: filters that bring a source to bt709 SDR before framing. HLG -> the fitted LUT; Display P3 SDR
    (iPhone smpte432 primaries, bt709 transfer, often smpte170m matrix + full range) -> colorspace primaries
    conversion, which the old chain skipped (dull, hue-shifted on two iPhone Display P3 SDR test clips, 2026-10-02). Returns (filters, family).
    family keys the per-camera colour match: gopro, iphone-hlg, iphone-sdr, kb, sony (cameras, by clip id), still, and
    other = anything that is not one of his cameras (Giphy memes, paper-card mp4s, renders): never corrected."""
    if s.get("still"):
        return [], "still"
    v = json.loads(sh(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                       "stream=width,height,color_transfer,color_primaries,color_space,color_range", "-of", "json", str(src)]).stdout)["streams"][0]
    c = clip_id(s)
    fam = ("gopro" if c.startswith("GX") else "kb" if c.startswith("KB_") else "sony" if c.startswith("C5")
           else ("iphone-hlg" if v.get("color_transfer") == "arib-std-b67" else "iphone-sdr") if c.startswith("IMG_")
           else "other")
    if v.get("color_transfer") == "arib-std-b67":
        return ["scale=in_color_matrix=bt2020:in_range=tv", "format=gbrp16le",
                f"lut3d=file={ffpath(HLG_CLIP_LUT.get(c) or hlg_lut(lut_dir))}:interp=tetrahedral"], fam
    if v.get("color_transfer") == "smpte2084":  # HDR10 (Android, many cameras): PQ, fitted the same way as HLG
        return ["scale=in_color_matrix=bt2020:in_range=tv", "format=gbrp16le",
                f"lut3d=file={ffpath(hdr_lut(lut_dir, 'smpte2084'))}:interp=tetrahedral"], fam
    if v.get("color_primaries") == "bt2020" and v.get("color_transfer") in ("bt709", "bt2020-10", "bt2020-12", "smpte170m"):
        # wide-gamut SDR (some Android phones): bt2020 primaries with an SDR transfer -> bt709. A LUT, not the colorspace
        # filter: that one leaves out-of-gamut colours unclipped (a bt2020 red came out 51/134/252 vs zimg 68/123/244)
        return [f"scale=in_color_matrix=bt2020:in_range={'pc' if v.get('color_range') == 'pc' else 'tv'}", "format=gbrp16le",
                f"lut3d=file={ffpath(hdr_lut(lut_dir, 'bt2020-sdr'))}:interp=tetrahedral"], fam
    if v.get("color_primaries") == "smpte432":
        sp = v.get("color_space") if v.get("color_space") in ("bt709", "smpte170m", "bt470bg", "bt2020nc") else "bt709"
        sp = {"bt2020nc": "bt2020ncl"}.get(sp, sp)
        return [f"colorspace=all=bt709:ispace={sp}:itrc=bt709:iprimaries=smpte432:irange={'pc' if v.get('color_range') == 'pc' else 'tv'}"
                ":range=tv:format=yuv420p"], fam
    if v.get("color_space") in (None, "unknown") and min(v.get("width", 0), v.get("height", 0)) >= 720:
        # untagged HD/4K (some exports, screen recordings): bt709, as players assume; scale would otherwise decode it as BT.601
        return ["setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709"], fam
    return [], fam


def colour_match(edl, items, work, lut_dir):
    """Short form. Per-camera-family correction derived from MEASUREMENT of this job's used windows, not taste
    (2026-10-02: iPhone HLG (after the LUT) and KB clips sat paler/flatter than the GoPro). For every main
    segment, 3 frames (25/50/75%) through the same source-colour chain, at 270 px wide, bt709 tv. Per family: mean
    chroma (RGB max-min), luma p5/p50/p95/p99. Correction for a family vs gopro (see the code: a 3-point luma curve p5/p50/p95 onto gopro's, plus a saturation boost only when the family
    measures less chroma after the curve, clamped 1.0-1.6). Written to work/colour-match.json
    (regenerable; reused while the set of windows is unchanged). Returns {family: eq filter string}.

    Reference (review 2026-10-02): the camera family with the most main-track seconds (>= COLOUR_REF_MIN_S, else no
    correction), so a short clip from another camera can never become the look; gopro on every job so far. Family `other`
    (non-camera media: Giphy memes, paper-card mp4s, renders) and stills are never measured or corrected."""
    import hashlib

    import numpy as np

    segs = [s for s in items if not s.get("black") and not s.get("still")]
    key = hashlib.sha256(json.dumps(sorted((clip_id(s), s["start"], s["end"]) for s in segs)).encode()).hexdigest()[:16]
    out = work / "colour-match.json"
    if out.is_file():
        old = json.loads(out.read_text())
        if old.get("key") == key:
            return {f: v["eq"] for f, v in old["families"].items() if v.get("eq")}
    w, h = 270, 480

    def grab(s, t, chain, eq=None):
        pre, rot_vf = rotation_args(clip_id(s))
        vf = ",".join(rot_vf + chain + [f"scale={w}:{h}:force_original_aspect_ratio=increase:out_range=tv:out_color_matrix=bt709",
                                         f"crop={w}:{h}", "format=yuv420p"] + ([eq, "scale=out_color_matrix=bt709:out_range=tv", "format=yuv420p"] if eq else []))
        b = sh(["ffmpeg", "-v", "error", *pre, "-ss", f"{t:.3f}", "-i", str(Path(s["src"])), "-frames:v", "1", "-vf", vf,
                "-f", "rawvideo", "-"], text=False).stdout
        return b

    def rgb(b):
        y = np.frombuffer(b[: w * h], np.uint8).reshape(h, w).astype(float)
        u = np.frombuffer(b[w * h : w * h * 5 // 4], np.uint8).reshape(h // 2, w // 2).repeat(2, 0).repeat(2, 1).astype(float) - 128
        v = np.frombuffer(b[w * h * 5 // 4 :], np.uint8).reshape(h // 2, w // 2).repeat(2, 0).repeat(2, 1).astype(float) - 128
        yy = (y - 16) * 255 / 219
        r, g_, bl = yy + 1.5748 * v * 255 / 224, yy - (0.1873 * u + 0.4681 * v) * 255 / 224, yy + 1.8556 * u * 255 / 224
        return np.clip(np.stack([r, g_, bl], -1), 0, 255)

    def stats(frames):
        px = np.concatenate([rgb(b).reshape(-1, 3) for b in frames])
        lum = px @ [0.2126, 0.7152, 0.0722]
        p = np.percentile(lum, [5, 50, 95, 99])
        return {"chroma": round(float((px.max(1) - px.min(1)).mean()), 2), "p5": round(float(p[0]), 1), "p50": round(float(p[1]), 1),
                "p95": round(float(p[2]), 1), "p99": round(float(p[3]), 1), "frames": len(frames)}

    fam_frames, chains, secs = {}, {}, {}
    for s in segs:
        chain, fam = source_colour(s, Path(s["src"]), lut_dir)
        if fam in ("other", "still"):
            continue
        secs[fam] = secs.get(fam, 0.0) + (s["f1"] - s["f0"]) / FPS
        L = s["end"] - s["start"]
        for q in (0.25, 0.5, 0.75):
            fam_frames.setdefault(fam, []).append((s, s["start"] + L * q, chain))
    fams = {f: {"before": stats([grab(s, t, c) for s, t, c in v]), "segments": sorted({clip_id(s) for s, _, _ in v})}
            for f, v in fam_frames.items()}
    ref_fam = max(secs, key=secs.get) if secs and max(secs.values()) >= COLOUR_REF_MIN_S else None
    ref = fams.get(ref_fam, {}).get("before")
    for f, d in fams.items():
        if f == ref_fam or not ref:
            continue
        b0 = d["before"]
        # tone: a monotone curve putting this family's luma p5/p50/p95 on gopro's (lifted blacks / hot highlights);
        # chroma: boost only when the family measures LESS chroma than gopro (whole-frame chroma is content-dependent,
        # so a lower ratio is not taken as a reason to desaturate)
        pts, last = [(0.0, 0.0)], (0.0, 0.0)
        for q in ("p5", "p50", "p95"):
            x, y = b0[q] / 255, ref[q] / 255
            if x > last[0] + 0.02 and y > last[1] + 0.02:
                pts.append((x, y))
                last = (x, y)
        pts.append((1.0, 1.0))
        curve = "curves=master='" + " ".join(f"{x:.3f}/{y:.3f}" for x, y in pts) + "'"
        mid = stats([grab(s, t, c, curve) for s, t, c in fam_frames[f]])
        sat = min(1.6, max(1.0, ref["chroma"] / max(1.0, mid["chroma"])))
        fix = curve + (f",eq=saturation={sat:.3f}" if sat > 1.001 else "")
        d |= {"eq": fix, "after": stats([grab(s, t, c, fix) for s, t, c in fam_frames[f]]) if sat > 1.001 else mid}
    out.write_text(json.dumps({"key": key, "reference": ref_fam, "method": colour_match.__doc__.split("\n\n")[0].strip(),
                               "families": fams}, indent=1))
    return {f: v["eq"] for f, v in fams.items() if v.get("eq")}


COLOUR_EQ = {}  # short form: family -> eq filter, from colour_match()
COLOUR_REF_MIN_S = 3.0  # a camera family needs this many main-track seconds to be the colour reference


def encode_short(s, src, out, n):
    """9:16: fill + punch-in + reframe_x from reframe.py, so the render frames each shot exactly as the CapCut draft does."""
    sw, sh_ = display_dims(src, clip_id(s))
    sc = s.get("scale", 1.0)
    if sc < 1.0:
        flag(f"segment {s['id']} scale {sc} < 1 would show bars; rendered at 1.0 (fill)")
        sc = 1.0
    f = reframe_frame(sw, sh_, W, H, sc, s.get("reframe_x", 0.0))
    dw, dh = round(f["disp_w"] / 2) * 2, round(f["disp_h"] / 2) * 2
    cx, cy = min(round(f["crop_x"]), dw - W), min(round(f["crop_y"]), dh - H)
    pre, rot_vf = rotation_args(clip_id(s))
    # every part conformed to bt709 limited range, SAR 1: mixed parts (GoPro full range, iPhone bt2020, jpg smpte170m)
    # made the composite pass re-init mid-stream and drop the text overlays in flight (e2e 2026-10-01)
    tone, fam = source_colour(s, src, out.parent)
    match = [COLOUR_EQ[fam]] if fam in COLOUR_EQ else []  # per-family colour match (work/colour-match.json)
    conform = "out_range=tv:out_color_matrix=bt709"
    # frame colour metadata too: -color_trc etc. on the output lost to an HLG source's frame tags (talk-route review F1:
    # the take's arib-std-b67/bt2020 tags rode through the LUT onto bt709 pixels, and concat copied them to the deliverable)
    tag709 = "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709"
    k_ = s.get("speed", 1.0)  # short-form speed k: the slot plays slot × k of source (video only)
    spts = f"setpts=(PTS-STARTPTS)/{k_}" if k_ != 1.0 else "setpts=PTS-STARTPTS"
    if s.get("fit"):
        # fit (beats.json "fit": true): the whole frame (contain) over a blurred cover of itself, as CapCut's
        # scale 1.0 + canvas_blur shows it; same blur as the baked meme fill (assemble_short.fit_still)
        c = reframe_frame(sw, sh_, W, H, 1.0, 0.0)
        bw, bh = round(c["disp_w"] / 2) * 2, round(c["disp_h"] / 2) * 2
        k = 1.0 if s["fit"] is True else float(s["fit"])
        g = fit_frame(sw, sh_, W, H, k, s.get("reframe_x", 0.0))
        fw, fh = round(g["disp_w"] / 2) * 2, round(g["disp_h"] / 2) * 2
        cw_, ch_ = min(W, fw), min(H, fh)
        head = ",".join(rot_vf + [spts, f"fps={FPS}", *tone])
        vf = (f"{head},split[a][b];[a]scale={bw}:{bh}:flags=bilinear:{conform},crop={W}:{H}:{(bw - W) // 2}:{(bh - H) // 2},"
              f"gblur=sigma=40[bg];[b]scale={fw}:{fh}:flags=lanczos:{conform},"
              f"crop={cw_}:{ch_}:{min(round(g['crop_x']), fw - cw_)}:{min(round(g['crop_y']), fh - ch_)}[fg];"
              f"[bg][fg]overlay=(W-w)/2:(H-h)/2,{''.join(m + ',' for m in match)}setsar=1,{tag709},format=yuv420p,tpad=stop_mode=clone:stop_duration=2")
        if sc != 1.0:
            flag(f"segment {s['id']}: fit ignores scale (use a fit number)")
    else:
        vf = ",".join(rot_vf + [spts, f"fps={FPS}", *tone,
                                f"scale={dw}:{dh}:flags=lanczos:{conform}", f"crop={W}:{H}:{cx}:{cy}", *match,
                                "setsar=1", tag709, "format=yuv420p", "tpad=stop_mode=clone:stop_duration=2"])
    tags = ["-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
    if s.get("still"):
        inp = ["-loop", "1", "-framerate", str(FPS), "-i", str(src)]
    else:
        inp = [*pre, "-ss", f"{s['start']:.4f}", "-t", f"{n / FPS * s.get('speed', 1.0) + 0.5:.4f}", "-i", str(src)]
    sh(["ffmpeg", "-y", "-v", "error", *inp, "-an", "-vf", vf, "-frames:v", str(n), *VENC, *tags, str(out)])


def encode_rect(s, out):
    """Short form: a still with alpha (logo sticker) at its EDL rect, as an alpha movie (same path as the text cards).
    Returns the overlay position."""
    im = Image.open(s["src"]).convert("RGBA")
    g = rect_frame(im.width, im.height, W, H, s["rect"])
    w, h = max(2, round(g["disp_w"] / 2) * 2), max(2, round(g["disp_h"] / 2) * 2)
    png = out.with_suffix(".png")
    im.resize((w, h), Image.LANCZOS).save(png)
    sh(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-framerate", str(FPS), "-i", str(png), "-frames:v", str(s["f1"] - s["f0"]),
        "-c:v", "qtrle", str(out)])
    return round(g["left"]), round(g["top"])


def encode_segment(s, out, fade_in=0.0, fade_out=0.0):
    n = s["f1"] - s["f0"]
    if s.get("black"):
        sh(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=black:s={W}x{H}:r={FPS}", "-frames:v", str(n),
            *VENC, str(out)])
        return
    src = Path(s["src"])
    if not src.exists():
        sys.exit(f"source missing for {s['id']}: {src} (is the drive mounted?)")
    if SHORT:
        if s.get("rect"):
            flag(f"segment {s['id']}: inset (rect) not built yet; rendered full-frame")
        return encode_short(s, src, out, n)
    s = {**s, "_portrait": is_portrait(src, clip_id(s))}
    pre, rot_vf = rotation_args(clip_id(s))
    need = n / FPS * s.get("speed", 1.0) + 0.5
    # Software decode on purpose: videotoolbox decode of these long-GOP sources fails on the first
    # pictures after a seek ("hardware accelerator failed to decode picture") and emits a macroblocked
    # first frame (review v1 T1, s0006/s0039). Encoding stays on videotoolbox.
    vf = ",".join(rot_vf + [video_filter(s, n, fade_in, fade_out)])
    sh(["ffmpeg", "-y", "-v", "error", *pre, "-ss", f"{s['start']:.4f}", "-t", f"{need:.4f}",
        "-i", str(src), "-an", "-vf", vf, "-frames:v", str(n), *VENC, str(out)])


def transitions_map(edl, items):
    ids = [i["id"] for i in items]
    fades = {}
    for tr in edl.get("transitions", []):
        name = tr["name"].lower()
        if tr["after"] not in ids:
            continue
        k = ids.index(tr["after"])
        if "black" in name or name.strip() == "fade out":
            half = round(tr["dur"] / 2, 3)
            fades.setdefault(tr["after"], [0, 0])[1] = half if "black" in name else tr["dur"]
            if "black" in name and k + 1 < len(ids):
                fades.setdefault(ids[k + 1], [0, 0])[0] = half
        else:
            flag(f"transition '{tr['name']}' after {tr['after']} not rendered (hard cut); the CapCut draft carries it")
    return fades


# ---------------------------------------------------------------- text

def _font_for_cap(cap_px, path=None):
    probe = ImageFont.truetype(str(path or FONT), 200)
    x0, y0, x1, y1 = probe.getbbox("H")
    return ImageFont.truetype(str(path or FONT), max(8, round(200 * cap_px / (y1 - y0))))


def _wrap2(words):
    best = None
    for k in range(1, len(words)):
        a, b = " ".join(words[:k]), " ".join(words[k:])
        cost = abs(len(a) - len(b))
        if best is None or cost < best[0]:
            best = (cost, [a, b])
    return best[1]


def text_style(x, style):
    d = dict(KIND_DEFAULTS[x["kind"]])
    # a job style may give some text kinds their own font (e.g. a heavy display face for labels, fonts.label)
    lab = style.get("fonts", {}).get("label", {})
    lock_name, d["font_path"] = style.get("fonts", {}).get("lock", {}).get("font", LOCK_FONT), None
    if x["kind"] in lab.get("applies_to", []) and lab.get("capcut", {}).get("path"):
        fp = Path(os.path.expanduser(lab["capcut"]["path"]))
        if fp.exists():
            lock_name, d["font_path"] = lab["capcut"].get("title", lock_name), fp
        else:
            flag(f"text {x['id']}: style label font file missing ({fp}); rendered in {lock_name}")
    font = x.get("font", lock_name)
    if font != lock_name:
        flag(f"text {x['id']} font {font} replaced by {lock_name} (font lock)")
    col = (x.get("color") or d["color"]).upper()
    allowed = [c.upper() for c in style["fonts"]["lock"]["colours"]]
    if col not in allowed:
        flag(f"text {x['id']} colour {col} not in font-lock palette {allowed}; rendered {d['color']}")
        col = d["color"]
    if col == "#FFFFFF" and x["kind"] not in style["fonts"]["lock"]["white_allowed_for"]:
        flag(f"text {x['id']} is white but kind {x['kind']} must be #F5CE0A (font lock); rendered yellow")
        col = "#F5CE0A"
    d["color"] = col
    d["size"] = x.get("size") or d["size"]
    if x.get("anim_in") is None:
        d["in"] = d["in"]  # null in the EDL = style default for the kind
    elif not re.search(r"typ|retro", x["anim_in"], re.I):
        flag(f"text {x['id']} anim_in '{x['anim_in']}' not rendered; typewriter used")
    if x.get("anim_out") and not re.search(r"fade|blur", x["anim_out"], re.I):
        flag(f"text {x['id']} anim_out '{x['anim_out']}' not rendered; fade used")
    return d


def layout_text(x, st):
    """Returns (lines[(text, font, y_top)], x_left per line) laid out on a 1920x1080 canvas."""
    cap = st["size"] * CAP_PX_PER_CAPCUT
    safe_w = W * 0.8
    main_font = _font_for_cap(cap, st.get("font_path"))
    lines = [x["content"]]
    tmp = ImageDraw.Draw(Image.new("L", (1, 1)))

    def width(s, f):
        b = tmp.textbbox((0, 0), s, font=f)
        return b[2] - b[0]

    if width(lines[0], main_font) > safe_w and len(x["content"].split()) > 1:
        lines = _wrap2(x["content"].split())
        flag(f"text {x['id']} wider than title-safe; wrapped to 2 lines")
    while max(width(l, main_font) for l in lines) > safe_w:
        cap *= 0.95
        main_font = _font_for_cap(cap, st.get("font_path"))
    if cap < st["size"] * CAP_PX_PER_CAPCUT * 0.999:
        flag(f"text {x['id']} shrunk to {cap:.0f}px cap height to stay title-safe")
    rows = [(l, main_font) for l in lines]
    if x.get("sub"):
        rows.append((x["sub"], _font_for_cap(cap * 0.3, st.get("font_path"))))
    heights = []
    for s, f in rows:
        b = tmp.textbbox((0, 0), s, font=f)
        heights.append((b[1], b[3] - b[1]))
    gap = cap * 0.25
    total = sum(h for _, h in heights) + gap * (len(rows) - 1)
    cy = H / 2 - (x.get("y") or 0.0) * H / 2
    y = cy - total / 2
    out = []
    for (s, f), (off, h) in zip(rows, heights):
        b = tmp.textbbox((0, 0), s, font=f)
        out.append((s, f, (W - (b[2] - b[0])) / 2 - b[0], y - off))
        y += h + gap
    top, bottom = cy - total / 2, cy + total / 2
    if top < H * 0.1 or bottom > H * 0.9:
        flag(f"text {x['id']} extends outside the 10% title-safe band (y={x.get('y')})")
    return out, cap


def draw_card(rows, st, cap, reveal=None, cursor=False, alpha=1.0):
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    left = reveal
    for s, f, x, y in rows:
        if left is not None:
            s, left = s[:left], max(0, left - len(s))
            if cursor and left == 0 and s:
                s = s + "|"
                cursor = False
        if not s:
            continue
        if st["shadow"]:
            off = max(3, round(cap * 0.04))
            d.text((x + off, y + off), s, font=f, fill=(0, 0, 0, 230))
        stroke = max(2, round(cap * 0.07)) if st["border"] else 0
        d.text((x, y), s, font=f, fill=st["color"], stroke_width=stroke, stroke_fill="#000000")
    if alpha < 1.0:
        im.putalpha(im.getchannel("A").point(lambda v: round(v * alpha)))
    return im


def render_card(x, style, out, until_f):
    st = text_style(x, style)
    rows, cap = layout_text(x, st)
    f0 = fr(x["t"])
    n = min(fr(x["t"] + x["dur"]), until_f) - f0
    full = draw_card(rows, st, cap)
    box = full.getchannel("A").getbbox()
    pad = 4
    box = (max(0, box[0] - pad) & ~1, max(0, box[1] - pad) & ~1, min(W, box[2] + pad), min(H, box[3] + pad))
    bw, bh = (box[2] - box[0]) & ~1, (box[3] - box[1]) & ~1
    box = (box[0], box[1], box[0] + bw, box[1] + bh)
    nchars = sum(len(s) for s, *_ in rows)
    in_f = min(fr(st["in_s"]), n // 3)
    out_f = min(fr(OUT_FADE_S), n // 3)
    cache = {}
    p = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{bw}x{bh}", "-r", str(FPS),
         "-i", "-", "-c:v", "qtrle", str(out)],
        stdin=subprocess.PIPE,
    )
    for k in range(n):
        reveal = min(nchars, (k + 1) * nchars // in_f) if k < in_f else None
        alpha = 1.0 if k < n - out_f else (n - k) / (out_f + 1)
        key = (reveal, round(alpha, 3), k < in_f)
        if key not in cache:
            im = draw_card(rows, st, cap, reveal=reveal, cursor=st["in"] == "Typing Cursor" and k < in_f, alpha=alpha)
            cache[key] = im.crop(box).tobytes()
        p.stdin.write(cache[key])
    p.stdin.close()
    if p.wait():
        sys.exit(f"text card {x['id']} encode failed")
    return {"x": box[0], "y": box[1], "f0": f0, "n": n}


# ---------------------------------------------------------------- short-form text (caption / series-title / series-day)

def is_emoji(ch):
    return ord(ch) >= 0x1F000 or 0x2600 <= ord(ch) <= 0x27BF or ord(ch) in (0xFE0F, 0x200D)


def short_font(spec, cap_px):
    """The style text block's font at the size whose 'H' cap height is cap_px (variable fonts set to spec.variation)."""
    path = stylecfg.font_path(spec["font"], "text font")

    def load(size):
        f = ImageFont.truetype(str(path), size)
        if spec.get("variation"):
            f.set_variation_by_name(spec["variation"])
        return f

    b = load(200).getbbox("H")
    return load(max(8, round(200 * cap_px / (b[3] - b[1]))))


def _runs(line):
    out = []
    for ch in line:
        e = is_emoji(ch)
        if out and out[-1][0] == e:
            out[-1][1] += ch
        else:
            out.append([e, ch])
    return out


def _emoji_img(seq, cap_px):
    f = ImageFont.truetype(EMOJI_FONT, 160)
    im = Image.new("RGBA", (200 * len(seq), 200), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((0, 0), seq, font=f, embedded_color=True)
    im = im.crop(im.getbbox())
    side = round(cap_px * 1.15)
    return im.resize((max(1, round(im.width * side / im.height)), side), Image.LANCZOS)


def line_width(line, font, cap_px):
    w = 0.0
    for e, t in _runs(line):
        w += _emoji_img(t, cap_px).width + cap_px * 0.1 if e else font.getlength(t)
    return w


def reveal_at(k, nchars, in_f):
    """Typewriter: characters visible on frame k of an in_f-frame type-on (assemble_talk times one keyboard tick per new
    character from this same formula)."""
    return (k + 1) * nchars // in_f


def draw_short(spec, lines, font, cap_px, reveal=None, cursor=None):
    """Full-canvas RGBA of the block: lines centred on (x, y) (normalised, up = +y), each line aligned per spec align.
    reveal = number of visible characters (typewriter), emoji count as one each. cursor = a glyph drawn right after the
    last visible character (talk route series tag, typing frames only); the layout never moves."""
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    soft = spec.get("shadow_px") and spec.get("shadow_blur_px")  # job override (e.g. cream on a white wall): blurred shadow layer
    if soft:
        sl = Image.new("L", (W, H), 0)
        sd = ImageDraw.Draw(sl)
    pitch = cap_px * spec.get("line_pitch", 1.2)
    widths = [line_width(l, font, cap_px) for l in lines]
    bw = max(widths)
    cx, cy = W / 2 + spec["x"] * W / 2, H / 2 - spec["y"] * H / 2
    top = cy - (cap_px + pitch * (len(lines) - 1)) / 2
    asc = font.getbbox("H")[1]
    left = reveal
    at = None
    for k, (line, lw) in enumerate(zip(lines, widths)):
        x = {"left": cx - bw / 2, "center": cx - lw / 2, "right": cx + bw / 2 - lw}[spec.get("align", "center")]
        y = top + k * pitch
        if at is None or (left and cursor):
            at = (x, y)
        for e, t in _runs(line):
            if left is not None:
                t, left = t[:left], max(0, left - len(t))
            if not t:
                continue
            if e:
                em = _emoji_img(t, cap_px)
                im.alpha_composite(em, (round(x + cap_px * 0.05), round(y - cap_px * 0.075)))
                x += em.width + cap_px * 0.1
                continue
            if soft:
                o = spec["shadow_px"]
                sd.text((x + o, y - asc + o), t, font=font, fill=255)
            elif spec.get("shadow_px"):
                o = spec["shadow_px"]
                d.text((x + o, y - asc + o), t, font=font, fill=(0, 0, 0, 200))
            d.text((x, y - asc), t, font=font, fill=spec["color"], stroke_width=spec.get("stroke_px", 0), stroke_fill="#000000")
            x += font.getlength(t)
            at = (x, y)
    if cursor and reveal is not None:
        d.text((at[0], at[1] - asc), cursor, font=font, fill=spec["color"])
        if soft:
            sd.text((at[0] + spec["shadow_px"], at[1] - asc + spec["shadow_px"]), cursor, font=font, fill=255)
    if soft:
        a = sl.filter(ImageFilter.GaussianBlur(spec["shadow_blur_px"])).point(lambda v: round(v * spec.get("shadow_alpha", 0.25)))
        sh_ = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sh_.putalpha(a)
        im = Image.alpha_composite(sh_, im)
    return im


def fit_cap(spec, lines, max_frac=0.94, words=True):
    """Style cap height, shrunk 3% at a time until the widest line fits max_frac of the canvas (wide display fonts) and, with
    words, until a line that is one word (wrap cannot break it) fits the style's max_line_px (C1: learned hooks up to 128 px)."""
    lim = spec.get("max_line_px") if words else None

    def over(cap):
        f = short_font(spec, cap)
        return any((w := line_width(ln, f, cap)) > W * max_frac or (lim and " " not in ln.strip() and w > lim) for ln in lines)

    cap = spec["cap_px"]
    while over(cap) and cap > 8:
        cap *= 0.97
    return cap


def render_short_card(x, style, out, until_f):
    spec = dict(style["text"][x["kind"]]) | {k: x[k] for k in ("x", "y", "align") if k in x}
    if (x.get("color") or spec["color"]).upper() != spec["color"].upper():
        flag(f"text {x['id']} colour {x.get('color')} is not the style's {spec['color']}; rendered {spec['color']}")
    lines = x["content"].split("\n")
    cap = fit_cap(spec, lines)
    if cap < spec["cap_px"]:
        flag(f"text {x['id']} {x['kind']} shrunk to {cap:.0f}px caps (style {spec['cap_px']}) to fit the width")
    font = short_font(spec, cap)
    f0 = fr(x["t"])
    n = min(fr(x["t"] + x["dur"]), until_f) - f0
    anim = x.get("anim_in")
    in_f = min(fr(spec.get("in_s", 0.0)), n // 2) if anim else 0
    full = draw_short(spec, lines, font, cap)
    bb = full.getchannel("A").getbbox()
    TEXT_BBOX.append((x["id"], *bb))
    if SAFE and (bb[0] < W * SAFE[2] or bb[2] > W * (1 - SAFE[3]) or bb[1] < H * SAFE[0] or bb[3] > H * (1 - SAFE[1])):
        flag(f"text {x['id']} {x['kind']} reaches into the platform UI / title-safe margin: {bb}")
    if bb[0] < W * 0.03 or bb[2] > W * 0.97 or bb[1] < H * 0.05 or bb[3] > H * 0.95:
        flag(f"text {x['id']} {x['kind']} reaches outside the 3% / 5% safe margin: {bb}")
    pad = 24 + (round(3 * spec["shadow_blur_px"]) + spec["shadow_px"] if spec.get("shadow_blur_px") else 0)
    y0, y1 = max(0, bb[1] - pad) & ~1, min(H, bb[3] + pad + 1) & ~1
    nchars = sum(len(l) for l in lines)
    cache = {}
    p = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{y1 - y0}", "-r", str(FPS),
         "-i", "-", "-c:v", "qtrle", str(out)],
        stdin=subprocess.PIPE,
    )
    for k in range(n):
        key = k if k < in_f else -1
        if key not in cache:
            if k >= in_f:
                im = full
            elif anim in ("typewriter", "typewriter-cursor"):
                im = draw_short(spec, lines, font, cap, reveal=reveal_at(k, nchars, in_f),
                                cursor=spec.get("cursor", "_") if anim == "typewriter-cursor" else None)
            else:
                flag(f"text {x['id']} anim_in '{anim}' not rendered; hard cut")
                im, in_f = full, 0
            cache[key] = im.crop((0, y0, W, y1)).tobytes()
        p.stdin.write(cache[key])
    p.stdin.close()
    if p.wait():
        sys.exit(f"text card {x['id']} encode failed")
    return {"x": 0, "y": y0, "f0": f0, "n": n}


# ---------------------------------------------------------------- audio

def clip_gain_db(wav, cache):
    if wav in cache:
        return cache[wav]
    r = subprocess.run(["ffmpeg", "-v", "info", "-nostats", "-i", str(wav), "-af", "ebur128", "-f", "null", "-"],
                       capture_output=True, text=True)
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)
    i = float(m[-1]) if m else -70.0
    cache[wav] = 0.0 if i < -60 else max(-9.0, min(15.0, -20.0 - i))
    return cache[wav]


def find_sfx(sx):
    if sx.get("path") and Path(sx["path"]).exists():
        return Path(sx["path"])
    for ext in ("wav", "mp3", "m4a", "aif"):
        p = ROOT / f"assets/sfx/{sx['name']}.{ext}"
        if p.exists():
            return p
    return None


def _wav_mono(path, a, b):
    """Mono float samples of a 16-bit PCM wav between a and b seconds (the ingest wavs are 48 kHz s16)."""
    import wave
    import numpy as np
    with wave.open(str(path)) as w:
        sr, ch = w.getframerate(), w.getnchannels()
        w.setpos(max(0, min(w.getnframes(), round(a * sr))))
        buf = w.readframes(max(0, round((b - a) * sr)))
    x = np.frombuffer(buf, "<i2").astype(np.float32) / 32768
    return x.reshape(-1, ch).mean(1) if ch > 1 and x.size else x, sr


def _db(x):
    import numpy as np
    return 20 * np.log10(np.sqrt(np.mean(np.square(x))) + 1e-9) if len(x) else -120.0


def speech_words_db(s, audio_dir, gain_db):
    """[(timeline_start_s, timeline_end_s, level_db)] for each transcript word inside the segment's used range,
    as heard in the mix (segment volume and per-clip levelling applied). [] if there is no transcript."""
    import numpy as np
    tj = audio_dir.parent / "transcript" / f"{clip_id(s)}.json"
    wav = audio_dir / f"{clip_id(s)}.wav"
    if not tj.exists() or not wav.exists():
        return []
    words = [w for w in json.loads(tj.read_text()).get("word_segments", [])
             if "start" in w and w["start"] >= s["start"] - 0.05 and w["end"] <= s["end"] + 0.05 and w["end"] > w["start"]]
    x, sr = _wav_mono(wav, s["start"], s["end"])
    off = 20 * np.log10(max(s.get("volume", 1.0), 1e-6)) + gain_db
    t0 = s["f0"] / FPS
    return [(t0 + w["start"] - s["start"], t0 + w["end"] - s["start"],
             _db(x[max(0, round((w["start"] - s["start"]) * sr)): round((w["end"] - s["start"]) * sr)]) + off)
            for w in words]


def music_bus_level(edl, T, gains, norm, rate=8000):
    """Unducked music bus (sum of beds at their EDL gain, fades ignored) as a mono array at `rate`, for level checks."""
    import numpy as np
    bus = np.zeros(int(T / FPS * rate) + rate, np.float32)
    for m in edl.get("music", []):
        if not m.get("path") or not Path(m["path"]).exists() or m["t"] >= T / FPS:
            continue
        dur = min(m["dur"], T / FPS - m["t"])
        r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{m['src_in']:.3f}", "-t", f"{dur:.3f}", "-i", m["path"],
                            "-ac", "1", "-ar", str(rate), "-f", "f32le", "-"], capture_output=True)
        x = np.frombuffer(r.stdout, "<f4")
        g = 10 ** ((m.get("gain_db", 0) + (clip_gain_db(Path(m["path"]), gains) if norm else 0.0)) / 20)
        i0 = round(m["t"] * rate)
        n = min(x.size, bus.size - i0)
        bus[i0: i0 + n] += x[:n] * g
    return bus, rate


def duck_windows(edl, items, overlays, T, duck_db, audio_dir, gains, norm):
    """[(start_s, end_s, depth_db, label)] where music ducks: clip audio with volume > 0, plus every edl.voiceover[]
    slot [t, t+dur) at its duck_music_db (a pending slot is silence by design, not an error). Speech windows start at
    duck_db and go deeper (to DUCK_MAX_DB) when the segment's quieter words would sit < SPEECH_OVER_MUSIC_DB above the
    ducked bed (review v4 T8: quiet street speech masked). Every deepened window is logged in DUCK_LOG."""
    bus, rate = music_bus_level(edl, T, gains, norm)
    w = []
    for s in list(items) + list(overlays):
        if s.get("black") or s.get("volume", 1.0) <= 0:
            continue
        a, b = max(0.0, s["f0"] / FPS - DUCK_PREROLL_S), s["f1"] / FPS
        depth = duck_db
        g = clip_gain_db(audio_dir / f"{clip_id(s)}.wav", gains) if norm else 0.0
        # per word: how deep must the bed under THIS word go for the word to sit SPEECH_OVER_MUSIC_DB above it
        needs = []
        for wa, wb, lv in speech_words_db(s, audio_dir, g):
            mu = _db(bus[round(wa * rate): round(wb * rate)])
            if mu > -80:
                needs.append((lv - mu - SPEECH_OVER_MUSIC_DB, lv, mu))
        if needs:
            needs.sort()
            need, lv, mu = needs[len(needs) // 10]  # 10th percentile: one breath or cough does not set the depth
            if need < duck_db:
                depth = max(DUCK_MAX_DB, need)
                DUCK_LOG.append(f"  {s['id']} {clip_id(s)} @ {s['f0'] / FPS:.2f}s: p10 word {lv:.1f} dBFS over local bed "
                                f"{mu:.1f} dBFS -> duck {depth:.1f} dB ({len(needs)} words"
                                f"{', capped at ' + str(DUCK_MAX_DB) if need < DUCK_MAX_DB else ''})")
        w.append((a, b, depth, s["id"]))
    for v in edl.get("voiceover", []):
        a, b = v["t"], min(v["t"] + v["dur"], T / FPS)
        if a >= T / FPS:
            continue
        w.append((max(0.0, a - DUCK_PREROLL_S), b, v.get("duck_music_db", -15), v["id"]))
        if v.get("vo_pending"):
            flag(f"voiceover {v['id']} pending: {a:.2f}-{b:.2f}s is ducked music with no voice (expected, vo_pending); "
                 f"loudness in this window reads low until the VO is recorded")
            muted = [f"{s['id']} ({clip_id(s)} '{s['text']}' @ {s['f0'] / FPS:.2f}s)" for s in items
                     if not s.get("black") and s.get("text") and s.get("volume", 1.0) == 0
                     and a <= s["f0"] / FPS < b]
            if muted:
                flag(f"while {v['id']} vo_pending, stingers muted under the slot: {', '.join(muted)}")
    w.sort()
    # bridge gaps shorter than DUCK_MERGE_S so the bed does not bob up between back-to-back speech
    out = []
    for a, b, d, lab in w:
        if out and a - out[-1][1] < DUCK_MERGE_S:
            pa, pb, pd, pl = out[-1]
            out[-1] = (pa, a, pd, pl)
        out.append((a, b, d, lab))
    return out


def duck_envelope(wins, T, path, rate=1000):
    """Music gain envelope (linear, mono float wav at `rate`): 0 dB outside windows, each window's depth inside,
    DUCK_ATTACK_MS ramp in and DUCK_RELEASE_MS ramp out (linear in dB). Overlaps take the deeper value."""
    import wave
    import numpy as np
    n = int(T / FPS * rate) + 1
    g = np.zeros(n, np.float64)
    att, rel = DUCK_ATTACK_MS * rate // 1000, DUCK_RELEASE_MS * rate // 1000
    for a, b, d, _ in wins:
        i0, i1 = round(a * rate), round(b * rate)
        seg = np.full(i1 - i0 + att + rel, d, np.float64)
        seg[:att] = np.linspace(0, d, att, endpoint=False)
        seg[len(seg) - rel:] = np.linspace(d, 0, rel)
        j0 = i0 - att
        lo, hi = max(0, j0), min(n, j0 + len(seg))
        g[lo:hi] = np.minimum(g[lo:hi], seg[lo - j0: hi - j0])
    lin = (10 ** (g / 20)).astype("<f4")
    # 32-bit float wav, written by hand (wave only does PCM)
    import struct
    data = lin.tobytes()
    hdr = (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 3, 1, rate, rate * 4, 4, 32)
           + b"data" + struct.pack("<I", len(data)))
    Path(path).write_bytes(hdr + data)
    return path


def bus_limit():
    """Per-bus gain staging (style: 'per-clip normalisation plus a limiter'): a 4x-oversampled limiter at
    BUS_LIMIT_DB on the dialogue and music buses, so per-clip levelling (up to +15 dB on quiet clips) and 0 dB
    sound-up beds cannot put transients far over full scale before loudnorm (one long-form job measured +8.4 dBTP pre-norm)."""
    return (f"aresample={SR * 4},alimiter=limit={10 ** (BUS_LIMIT_DB / 20):.4f}:attack=2:release=80:level=0,"
            f"aresample={SR}")


merge_style = stylecfg.merge


def audio_graph(edl, items, overlays, T, audio_dir, norm, env_path=None):
    # Every segment opens its own input with -ss/-t on the wav (PCM seeks are sample-exact) instead of
    # sharing one input per clip: a shared input feeding hundreds of atrim branches buffers whole wavs.
    inputs, graph = [], []

    def inp(args):
        inputs.extend(args)
        return sum(1 for a in inputs if a == "-i") - 1

    gains = {}
    main_labels = []
    for k, s in enumerate(items):
        n = (s["f1"] - s["f0"]) * SPF
        wav = None if s.get("black") else audio_dir / f"{clip_id(s)}.wav"
        vol = 0.0 if s.get("black") else s.get("volume", 1.0)
        if vol > 0 and wav is not None and not wav.exists():
            flag(f"no wav for {s['id']} ({wav.name}); segment silent")
            vol = 0.0
        if vol == 0:
            graph.append(f"anullsrc=r={SR}:cl=stereo,atrim=end_sample={n}[a{k}]")
        else:
            j = inp(["-ss", f"{s['start']:.6f}", "-t", f"{s['end'] - s['start'] + 0.05:.6f}", "-i", str(wav)])
            g = clip_gain_db(wav, gains) if norm else 0.0
            speed = s.get("speed", 1.0)
            chain = [f"[{j}:a]aformat=sample_rates=48000:channel_layouts=stereo",
                     f"atrim=end_sample={round((s['end'] - s['start']) * SR)}", "asetpts=N/SR/TB"]
            if speed != 1.0:
                chain.append(f"atempo={speed}" if 0.5 <= speed <= 2 else "volume=0")
                if not 0.5 <= speed <= 2:
                    flag(f"segment {s['id']} speed {speed}: clip audio muted (timelapse)")
            # fades sit on the real source audio, before padding to the frame-rounded length; otherwise a
            # source a few ms shorter than its frames is cut at partial gain (review v3 T7)
            src_n = min(n, round((s["end"] - s["start"]) / speed * SR))
            chain += [f"volume={vol}", f"volume={g:.2f}dB", f"atrim=end_sample={src_n}",
                      f"afade=t=in:d={CUT_FADE_S}", f"afade=t=out:st={src_n / SR - CUT_FADE_S:.5f}:d={CUT_FADE_S}",
                      "apad", f"atrim=end_sample={n}", "asetpts=N/SR/TB"]
            graph.append(",".join(chain) + f"[a{k}]")
        main_labels.append(f"[a{k}]")
    graph.append(f"{''.join(main_labels)}concat=n={len(main_labels)}:v=0:a=1[mainA]")
    dlg = ["[mainA]"]
    for k, s in enumerate(overlays):
        vol = s.get("volume", 1.0)
        wav = audio_dir / f"{clip_id(s)}.wav"
        if vol == 0 or not wav.exists():
            continue
        n = (s["f1"] - s["f0"]) * SPF
        j = inp(["-ss", f"{s['start']:.6f}", "-t", f"{n / SR + 0.05:.6f}", "-i", str(wav)])
        g = clip_gain_db(wav, gains) if norm else 0.0
        src_n = min(n, round((s["end"] - s["start"]) * SR))
        graph.append(f"[{j}:a]aformat=sample_rates=48000:channel_layouts=stereo,atrim=end_sample={src_n},"
                     f"asetpts=N/SR/TB,volume={vol},volume={g:.2f}dB,"
                     f"afade=t=in:d={CUT_FADE_S},afade=t=out:st={src_n / SR - CUT_FADE_S:.5f}:d={CUT_FADE_S},"
                     f"apad,atrim=end_sample={n},adelay={s['f0'] * SPF}S:all=1[o{k}]")
        dlg.append(f"[o{k}]")
    for k, v in enumerate(edl.get("voiceover", [])):
        if v.get("vo_pending") or v["t"] >= T / FPS:
            continue
        if not v.get("path") or not Path(v["path"]).exists():
            flag(f"voiceover {v['id']} file missing: {v.get('path')}; slot silent")
            continue
        n = round(min(v["dur"], T / FPS - v["t"]) * SR)
        j = inp(["-ss", f"{v.get('src_in', 0.0):.6f}", "-t", f"{n / SR + 0.05:.6f}", "-i", v["path"]])
        graph.append(f"[{j}:a]aformat=sample_rates=48000:channel_layouts=stereo,asetpts=N/SR/TB,atrim=end_sample={n},"
                     f"volume={v.get('gain_db', 0.0):.2f}dB,afade=t=out:st={n / SR - CUT_FADE_S:.5f}:d={CUT_FADE_S},"
                     f"apad,atrim=end_sample={n},adelay={round(v['t'] * SR)}S:all=1[v{k}]")
        dlg.append(f"[v{k}]")
    # short form: no per-clip levelling, raw beats deliberately sit raw_over_vo_db over the VO; the bus limiter would
    # shave exactly those peaks. The post-loudnorm true-peak limiter still guards the output.
    lim = "anull" if SHORT else bus_limit()
    if len(dlg) > 1:
        graph.append(f"{''.join(dlg)}amix=inputs={len(dlg)}:normalize=0:duration=first,{lim}[dlg]")
    else:
        graph.append(f"[mainA]{lim}[dlg]")

    mus, duck_db = [], None
    for k, m in enumerate(edl.get("music", [])):
        if m["t"] >= T / FPS:
            continue
        if not m.get("path"):
            print(f"music {m['id']}: path is null -> rendering without this track")
            flag(f"music {m['id']} has no path; rendered without it")
            continue
        if not Path(m["path"]).exists():
            flag(f"music {m['id']} file missing: {m['path']}; rendered without it")
            continue
        dur = min(m["dur"], T / FPS - m["t"])
        flen = float(sh(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", m["path"]]).stdout)
        if m["src_in"] + dur > flen + 0.05:
            flag(f"music {m['id']} asks for {m['src_in']:.1f}-{m['src_in'] + dur:.1f}s but the file is {flen:.1f}s long: "
                 f"no bed from {m['t'] + flen - m['src_in']:.1f}s to {m['t'] + dur:.1f}s (v5 T13)")
        j = inp(["-ss", f"{m['src_in']:.3f}", "-t", f"{dur:.3f}", "-i", m["path"]])
        # levelled to the same -20 LUFS reference as the dialogue, so gain_db 0 = "full level" means level with speech
        lev = clip_gain_db(Path(m["path"]), gains) if norm else 0.0
        ch = [f"[{j}:a]aformat=sample_rates=48000:channel_layouts=stereo", "asetpts=N/SR/TB",
              f"volume={m.get('gain_db', 0) + lev:.2f}dB"]
        if m.get("fade_in"):
            ch.append(f"afade=t=in:d={m['fade_in']}")
        if m.get("fade_out"):
            ch.append(f"afade=t=out:st={max(0, dur - m['fade_out']):.3f}:d={m['fade_out']}")
        ch.append(f"adelay={round(m['t'] * SR)}S:all=1")
        graph.append(",".join(ch) + f"[m{k}]")
        mus.append(f"[m{k}]")
        if m.get("duck_under_speech_db") is not None:
            duck_db = m["duck_under_speech_db"] if duck_db is None else min(duck_db, m["duck_under_speech_db"])
    sfx = []
    for k, sx in enumerate(edl.get("sfx", [])):
        if sx["t"] >= T / FPS:
            continue
        p = find_sfx(sx)
        if p is None:
            flag(f"sfx {sx['id']} '{sx['name']}' has no sample file; skipped (never synthesised)")
            continue
        j = inp(["-i", str(p)])
        # an SFX that belongs to a text card lasts only as long as that card's type-on + TEXT_SFX_TAIL_S
        # (review v5 T8: a 3.4 s typing sample ran under the first spoken line after a 0.5 s reveal)
        trim = ""
        card = next((x for x in edl.get("text", []) if sx["id"] in (x.get("sfx") or [])), None)
        if card:
            # the style may fix the SFX length for a card kind (e.g. typing trimmed to 1.0 s); else type-on + tail
            sdur = STYLE_EFFECTIVE.get("text", {}).get(card["kind"].replace("-", "_"), {}).get("sfx_dur_s")
            d = sdur if sdur else KIND_DEFAULTS[card["kind"]]["in_s"] + TEXT_SFX_TAIL_S
            trim = f"atrim=end={d:.3f},afade=t=out:st={d - TEXT_SFX_TAIL_S:.3f}:d={TEXT_SFX_TAIL_S},"
        elif "dur" in sx:  # an SFX window (src_in + dur): same 0.1 s fade-out as the CapCut draft
            a0, d = sx.get("src_in", 0.0), sx["dur"]
            trim = f"atrim=start={a0:.3f}:end={a0 + d:.3f},asetpts=PTS-STARTPTS,afade=t=out:st={max(0.0, d - 0.1):.3f}:d=0.1,"
        graph.append(f"[{j}:a]aformat=sample_rates=48000:channel_layouts=stereo,{trim}volume={sx.get('gain_db', 0)}dB,"
                     f"adelay={round(sx['t'] * SR)}S:all=1[x{k}]")
        sfx.append(f"[x{k}]")

    # One precomputed gain envelope over the speech windows ducks both the music bus and the SFX bus. Holds through
    # word gaps (no pumping), releases in DUCK_RELEASE_MS (no hole after a stinger, v3 T8b), goes deeper per segment
    # where quiet speech would be masked (v4 T8). SFX share it because a 3 s typing SFX under a quiet first line
    # buried the words (v5 T8).
    finals = ["[dlg]"]
    buses = []
    if mus:
        graph.append(f"{''.join(mus)}amix=inputs={len(mus)}:normalize=0,{bus_limit()}[mus]")
        buses.append(("mus", duck_db is not None))
    if sfx:
        graph.append(f"{''.join(sfx)}amix=inputs={len(sfx)}:normalize=0:duration=longest[sfxb]")
        buses.append(("sfxb", duck_db is not None))  # no duck in the EDL (e.g. fixed beds) = no SFX duck either
    ducked = [b for b, d in buses if d]
    if ducked:
        wins = duck_windows(edl, items, overlays, T, duck_db if duck_db is not None else -15, audio_dir, gains, norm)
        env = duck_envelope(wins, T, env_path or Path(tempfile.gettempdir()) / "vlog-edit-duck-env.wav")
        j = inp(["-i", str(env)])
        outs = "".join(f"[env{i}]" for i in range(len(ducked)))
        graph.append(f"[{j}:a]aresample={SR},pan=stereo|c0=c0|c1=c0,aformat=sample_fmts=fltp,"
                     f"asplit={len(ducked)}{outs}" if len(ducked) > 1 else
                     f"[{j}:a]aresample={SR},pan=stereo|c0=c0|c1=c0,aformat=sample_fmts=fltp[env0]")
        for i, b in enumerate(ducked):
            graph.append(f"[{b}]aformat=sample_fmts=fltp:channel_layouts=stereo[{b}f]")
            graph.append(f"[{b}f][env{i}]amultiply[{b}d]")
            finals.append(f"[{b}d]")
    finals += [f"[{b}]" for b, d in buses if not d]
    total = T * SPF
    if len(finals) > 1:
        graph.append(f"{''.join(finals)}amix=inputs={len(finals)}:normalize=0:duration=first[mix]")
    else:
        graph.append(f"{finals[0]}anull[mix]")
    # short form: peaks limited to the loudnorm TP ceiling up front so loudnorm stays linear; its dynamic mode is a
    # 3 s AGC that pulled raw beats back toward the VO (fixture: +6 dB intended, +3.4 heard)
    tp = (edl.get("audio_target") or {"tp": -1})["tp"] - 1.0
    lim = (f",aresample={SR * 4},alimiter=limit={10 ** (tp / 20):.4f}:attack=1:release=50:level=0,aresample={SR}"
           if SHORT else "")
    graph.append(f"[mix]apad,atrim=end_sample={total},asetpts=N/SR/TB{lim}[pre]")
    return inputs, graph


def loudnorm_two_pass(inputs, graph, tgt, out_wav):
    # TP aimed 1 dB under target: dynamic loudnorm + the AAC encode overshoot by up to ~0.7 dB (measured).
    ln = f"loudnorm=I={tgt['lufs']}:LRA={tgt['lra_max']}:TP={tgt['tp'] - 1.0}"
    g1 = ";".join(graph + [f"[pre]{ln}:print_format=json[out]"])
    r = sh(["ffmpeg", "-y", "-v", "info", "-nostats", *inputs, "-filter_complex", g1, "-map", "[out]", "-f", "null", "-"])
    m = json.loads(r.stderr[r.stderr.rindex("{"): r.stderr.rindex("}") + 1])
    if SHORT and m["input_i"] not in ("-inf", "inf") and -70 < float(m["input_i"]) < tgt["lufs"]:
        # short form: the pre-limiter pins TP at the loudnorm ceiling, so any make-up gain forced loudnorm into its 3 s
        # AGC, which pulled raw beats 0.3-1.1 dB back toward the VO (real job 2026-10-01: pre-norm I -15.6, gain +1.6).
        # The make-up gain goes ahead of the limiter instead (+1.5 dB so the limited mix lands over target and loudnorm
        # only trims, linearly). Clip gains in the EDL are untouched, so the CapCut draft carries the same raw gains.
        g = tgt["lufs"] - float(m["input_i"]) + 1.5
        graph = [x.replace(",aresample=", f",volume={g:.2f}dB,aresample=", 1) if x.startswith("[mix]apad") else x
                 for x in graph]
        r = sh(["ffmpeg", "-y", "-v", "info", "-nostats", *inputs, "-filter_complex",
                ";".join(graph + [f"[pre]{ln}:print_format=json[out]"]), "-map", "[out]", "-f", "null", "-"])
        m = json.loads(r.stderr[r.stderr.rindex("{"): r.stderr.rindex("}") + 1])
    if m["input_i"] not in ("-inf", "inf") and float(m["input_lra"]) > tgt["lra_max"]:
        # Gain staging, not a bed-level change: when the pre-mix loudness range exceeds the target (e.g. 0 dB sound-up
        # montages with clip audio up sit ~10 dB over talk, pre-mix LRA 14.1), a slow mix-bus compressor with its
        # threshold 8 dB under the measured loudness brings it near the target before loudnorm (measured 14.1 -> 9.4).
        comp = (f"acompressor=threshold={float(m['input_i']) - BUS_COMP_BELOW_I_DB:.1f}dB:ratio=4:attack=300:"
                f"release=2000:knee=8")
        flag(f"pre-mix LRA {m['input_lra']} > {tgt['lra_max']}: mix-bus compressor applied before loudnorm ({comp})")
        graph = graph[:-1] + [graph[-1].replace("[pre]", "[pre0]")] + [f"[pre0]{comp}[pre]"]
        r = sh(["ffmpeg", "-y", "-v", "info", "-nostats", *inputs, "-filter_complex",
                ";".join(graph + [f"[pre]{ln}:print_format=json[out]"]), "-map", "[out]", "-f", "null", "-"])
        m = json.loads(r.stderr[r.stderr.rindex("{"): r.stderr.rindex("}") + 1])
    if m["input_i"] in ("-inf", "inf") or float(m["input_i"]) < -70:
        flag("mix is silent (no audible segment, music or sfx); loudness normalisation skipped")
        sh(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(graph + ["[pre]anull[out]"]),
            "-map", "[out]", "-c:a", "pcm_s24le", str(out_wav)])
        return m, "skipped (silent)"
    g2 = ";".join(graph + [
        f"[pre]{ln}:measured_I={m['input_i']}:measured_LRA={m['input_lra']}:measured_TP={m['input_tp']}:"
        f"measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true:print_format=json,"
        # true-peak safety: 4x oversampled limiter TP_LIMIT_MARGIN_DB under target. Dynamic loudnorm plus the AAC
        # encode overshot -1 dBTP by 0.1 on cut-v2 (pre-mix TP +1.93).
        f"aresample={SR * 4},alimiter=limit={10 ** ((tgt['tp'] - TP_LIMIT_MARGIN_DB) / 20):.4f}:attack=1:release=50:level=0,"
        f"aresample={SR}[out]"])
    r = sh(["ffmpeg", "-y", "-v", "info", "-nostats", *inputs, "-filter_complex", g2, "-map", "[out]", "-c:a", "pcm_s24le",
            str(out_wav)])
    m2 = json.loads(r.stderr[r.stderr.rindex("{"): r.stderr.rindex("}") + 1])
    return m, m2.get("normalization_type", "?")


# ---------------------------------------------------------------- qc

def seam_check(out, starts, n=5):
    """SSIM of each segment's first frame vs its second, against second vs third as the local baseline.
    A clean start scores about the same as its baseline; a corrupt first frame drops well below it."""
    r = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(out), "-an", "-filter_complex",
         "scale=640:-2,split[a][b];[b]trim=start_frame=1,setpts=PTS-STARTPTS[c];[a][c]ssim=stats_file=-",
         "-f", "null", "-"], capture_output=True, text=True)
    ss = {}
    for line in r.stdout.splitlines():
        m = re.match(r"n:(\d+) .*All:([\d.]+)", line)
        if m:
            ss[int(m.group(1)) - 1] = float(m.group(2))  # ss[k] = ssim(frame k, frame k+1)
    rows = []
    for sid, f in starts:
        if f not in ss or f + 1 not in ss:
            continue
        # first two pairs (a corrupt first source frame can be duplicated by the 24->30 conform), against the
        # median of the next 8 pairs that are not conform duplicates (ssim > 0.999)
        first = min(ss[f], ss[f + 1])
        nxt = [ss[k] for k in range(f + 2, f + 10) if k in ss]
        real = [v for v in nxt if v < 0.999] or nxt
        if not real:
            continue
        base = sorted(real)[len(real) // 2]
        rows.append((round(base - first, 4), sid, f, first, base))
    rows.sort(reverse=True)
    return rows[:n], len(rows)


def qc(out, T, edl_path, pass1, ln_mode, until, qc_path, starts=()):
    r = sh(["ffmpeg", "-v", "info", "-nostats", "-i", str(out), "-map", "0:a", "-af", "ebur128=peak=true", "-f", "null", "-"])
    tail = r.stderr[r.stderr.rindex("Summary:"):]
    I = re.search(r"I:\s+(-?[\d.]+|-inf) LUFS", tail).group(1)
    LRA = re.search(r"LRA:\s+(-?[\d.]+|-inf) LU", tail).group(1)
    TP = re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", tail).group(1)
    p = json.loads(sh(["ffprobe", "-v", "error", "-count_packets", "-show_entries",
                       "stream=codec_type,codec_name,width,height,r_frame_rate,nb_read_packets,duration",
                       "-of", "json", str(out)]).stdout)["streams"]
    v = next(s for s in p if s["codec_type"] == "video")
    a = next(s for s in p if s["codec_type"] == "audio")
    frames = int(v["nb_read_packets"])
    worst, checked = seam_check(out, starts)
    lines = [
        f"render: {out}",
        f"edl: {edl_path}",
        f"edl_sha256: {EDL_SHA}",
        f"edl_snapshot: {EDL_SNAPSHOT} (review against this file, not edit/edl.json)",
        f"until_s: {until if until else 'full'}",
        f"video: {v['codec_name']} {v['width']}x{v['height']} {v['r_frame_rate']}",
        f"expected_frames: {T}",
        f"rendered_frames: {frames}",
        f"expected_duration_s: {T / FPS:.3f}",
        f"audio_duration_s: {float(a['duration']):.3f}",
        f"duration_ok: {'yes' if abs(frames - T) <= 1 and abs(float(a['duration']) - T / FPS) <= 1 / FPS else 'no'}",
        f"integrated_lufs: {I}",
        f"lra_lu: {LRA}",
        f"true_peak_dbtp: {TP}",
        f"pre_norm_mix: I={pass1['input_i']} LRA={pass1['input_lra']} TP={pass1['input_tp']}",
        f"loudnorm_mode: {ln_mode}",
        f"seam_first_frame_check: {checked} segment starts, worst 5 (ssim drop = median non-duplicate ssim of the next 8 pairs - min ssim of the first 2 pairs; informational: motion blur scores like corruption, so look at the frames)",
        *[f"  {sid} @ {f / FPS:.2f}s drop={d:+.4f} first={a:.4f} baseline={b:.4f}" for d, sid, f, a, b in worst],
        f"duck: {len(DUCK_LOG)} speech segment(s) ducked deeper than the default so quiet words stay "
        f">= {SPEECH_OVER_MUSIC_DB:.0f} dB over the bed (cap {DUCK_MAX_DB:.0f} dB)",
        *DUCK_LOG,
        *[f"text_bbox: {i} {x0} {y0} {x1} {y1}" for i, x0, y0, x1, y1 in TEXT_BBOX],
        "flagged:",
        *([f"  - {f}" for f in FLAGS] or ["  - none"]),
    ]
    qc_path.write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


# ---------------------------------------------------------------- review timestamps

def review_times(edl):
    ts = []
    for x in edl.get("text", []):
        for t, why in ((x["t"] - 0.5, "before"), (x["t"] + 0.25, "typing"), (x["t"] + 0.5, "typed"),
                       (x["t"] + x["dur"] - 0.5, "hold"),
                       (x["t"] + x["dur"] + 0.5, "after")):
            ts.append((t, f"text {x['id']} {x['kind']} {why}"))
    main = sorted((s for s in edl["segments"] if s["track"] == "main"), key=lambda s: s["t"])
    for a, b in zip(main, main[1:]):
        if a.get("take_group") and a.get("take_group") == b.get("take_group"):
            ts += [(b["t"] - 1 / FPS, f"tightened joint {a['id']}|{b['id']} out"), (b["t"], f"tightened joint {a['id']}|{b['id']} in")]
    for tr in edl.get("transitions", []):
        s = next((s for s in main if s["id"] == tr["after"]), None)
        if s:
            j = s["t"] + seg_len(s)
            ts += [(j - tr["dur"] / 2, f"transition {tr['name']} start"), (j, f"transition {tr['name']} join"),
                   (j + tr["dur"] / 2, f"transition {tr['name']} end")]
    for s in edl["segments"]:
        if s["track"] == "overlay":
            ts += [(s["t"], f"overlay {s['id']} in"), (s["t"] + seg_len(s) - 1 / FPS, f"overlay {s['id']} out")]
    end = max(s["t"] + seg_len(s) for s in main)
    ts += [(k * 30.0, "every 30 s") for k in range(int(end // 30) + 1)]
    seen, out = set(), []
    for t, why in sorted(ts):
        t = round(min(max(t, 0), end - 1 / FPS), 2)
        if (t, why) not in seen:
            seen.add((t, why))
            out.append({"t": t, "why": why})
    return out


# ---------------------------------------------------------------- main

def next_name(work):
    ns = [int(m.group(1)) for p in work.glob("cut-v*.mp4") if (m := re.match(r"cut-v(\d+)\.mp4$", p.name))]
    return f"cut-v{max(ns, default=0) + 1}"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("edl")
    ap.add_argument("--job", help="projects/<job> (default: the EDL's grandparent when it lives in edit/)")
    ap.add_argument("--audio-dir")
    ap.add_argument("--name", help="output stem in work/ (default: next cut-vN)")
    ap.add_argument("--until", type=float, help="render only the first N seconds (spot review)")
    ap.add_argument("--keep-parts", action="store_true")
    ap.add_argument("--audio-only", action="store_true",
                    help="rebuild the mix and remux onto the existing work/<name>.mp4 video (-c:v copy); no video re-encode")
    ap.add_argument("--review-times", action="store_true")
    args = ap.parse_args()

    edl_path = Path(args.edl)
    # Read the EDL bytes exactly once: the assembler may rewrite edl.json while a render or review runs
    # (review v5 C8). Everything downstream uses these bytes, snapshotted as work/edl-<sha12>.json.
    raw = edl_path.read_bytes()
    edl_sha = __import__("hashlib").sha256(raw).hexdigest()
    edl = json.loads(raw)
    global W, H, SHORT, SAFE
    W, H = edl["width"], edl["height"]
    # the assembler's route picks the reframe path at any canvas (a 16:9 talk/short edit); an EDL without one: by aspect
    SHORT = edl.get("route") in ("talk", "short") or H > W
    try:
        import jsonschema

        jsonschema.validate(edl, json.loads(SCHEMA.read_text()))
    except ImportError:
        flag("jsonschema not installed; EDL not validated")
    if args.review_times:
        print(json.dumps(review_times(edl), indent=1))
        return
    job = Path(args.job) if args.job else edl_path.resolve().parent.parent
    work = job / "work"
    work.mkdir(parents=True, exist_ok=True)
    snap = work / f"edl-{edl_sha[:12]}.json"
    if not snap.exists():
        snap.write_bytes(raw)
    global EDL_SHA, EDL_SNAPSHOT
    EDL_SHA, EDL_SNAPSHOT = edl_sha, snap
    if shutil.disk_usage(work).free / 1e9 < (MIN_FREE_GB_AUDIO_ONLY if args.audio_only else MIN_FREE_GB):
        sys.exit(f"free disk under {MIN_FREE_GB} GB; not rendering")
    audio_dir = Path(args.audio_dir) if args.audio_dir else job / "audio"
    # base (+ its layout for this canvas, routed EDLs only) + user layer + job overrides
    style = stylecfg.load(Path(edl.get("style", "vlog")).name, job, frame=(W, H) if edl.get("route") else None)
    if edl.get("route"):
        SAFE = next((f["safe"] for f in stylecfg.FORMATS.values() if f["frame"] == [W, H]), None)
    if (job / "input/style_overrides.json").exists():
        print("style: job overrides merged from input/style_overrides.json")
    global STYLE_EFFECTIVE
    STYLE_EFFECTIVE = style
    if not edl.get("grade") and style.get("grade"):
        flag("grade applied in CapCut only (render is ungraded; the draft's adjustment layer carries the look)")
    ro = job / "input/rotation_overrides.json"
    if ro.exists():
        rj = json.loads(ro.read_text())
        ROTATION_OVERRIDES.update({k: int(v) for k, v in rj.items() if isinstance(v, (int, float)) and not k.startswith("_")})
        in_edl = {clip_id(s) for s in edl["segments"]}
        if in_edl & set(ROTATION_OVERRIDES):
            flag(f"rotation override applied (file flag ignored): {', '.join(sorted(in_edl & set(ROTATION_OVERRIDES)))}")
        if in_edl & set(rj.get("rotation_changes", [])):
            flag(f"clip rotates mid-clip, render uses one orientation; check these segments by eye: "
                 f"{', '.join(sorted(in_edl & set(rj['rotation_changes'])))}")
    name = args.name or next_name(work)
    parts = work / f"{name}.parts"
    parts.mkdir(exist_ok=True)

    COL = style.get("colour", {})  # 2026-10-03: no grading unless asked; every colour step is an explicit opt-in
    if SHORT and COL.get("hlg_fit") and load_hlg_fits(job):
        flag(f"per-clip HLG conversion fitted to Apple's (work/hlg/): {', '.join(sorted(HLG_CLIP_LUT))}")
    items, overlays, T = plan(edl, args.until)
    if SHORT and not args.audio_only and COL.get("grade") == "match" and not any(s.get("role") == "talk" for s in items):
        # talk route (one camera, role talk) is the look itself: never curved onto another camera (review 2026-10-02: a 1 s
        # GoPro sound piece became the reference and crushed the talking head, p50 179 -> 65)
        COLOUR_EQ.update(colour_match(edl, items, work, parts))
        print(f"colour match: {COLOUR_EQ or 'none'} (work/colour-match.json)", flush=True)
    if edl.get("grade"):
        flag(f"grade {edl['grade']} not applied in render (no LUT file wired); CapCut draft carries it")
    print(f"{name}: {len(items)} main segments, {len(overlays)} overlays, {T / FPS:.2f}s", flush=True)

    out = work / f"{name}.mp4"
    if args.audio_only:
        if not out.exists():
            sys.exit(f"--audio-only needs an existing {out}")
        video = out  # muxed straight from the previous render into a temp file, then renamed over it (no 2nd copy)
        flag("audio-only pass: video stream copied from the previous render of this name")
    if not args.audio_only:
        fades = transitions_map(edl, items)
        lst = parts / "concat.txt"
        with lst.open("w") as f:
            for k, s in enumerate(items):
                p = parts / f"m{k:04d}.mp4"
                fi, fo = fades.get(s["id"], (0, 0))
                encode_segment(s, p, fi, fo)
                f.write(f"file '{p.name}'\n")
                print(f"  main {k + 1}/{len(items)} {s['id']} {(s['f1'] - s['f0']) / FPS:.2f}s", flush=True)
        base = parts / "main.mp4"
        sh(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(base)])
        if not args.keep_parts:  # disk: segment encodes are consumed by the concat; keeps peak use near 2x the output size
            for m in parts.glob("m[0-9]*.mp4"):
                m.unlink()

        layers = []
        for k, s in enumerate(overlays):
            if s.get("alpha"):  # alpha overlay: full-frame ProRes 4444 with alpha, built at the canvas size; composited as is
                layers.append((Path(s["src"]), s["f0"], s["f1"] - s["f0"], 0, 0))
                continue
            if SHORT and s.get("rect") and s.get("still"):
                p = parts / f"o{k:04d}.mov"
                x_, y_ = encode_rect(s, p)
                layers.append((p, s["f0"], s["f1"] - s["f0"], x_, y_))
                continue
            p = parts / f"o{k:04d}.mp4"
            encode_segment(s, p)
            layers.append((p, s["f0"], s["f1"] - s["f0"], 0, 0))
        for x in edl.get("text", []):
            if fr(x["t"]) >= T:
                continue
            p = parts / f"t_{x['id']}.mov"
            c = (render_short_card if x["kind"] in SHORT_KINDS else render_card)(x, style, p, T)
            layers.append((p, c["f0"], c["n"], c["x"], c["y"]))

        video = base
        if layers:
            video = parts / "composite.mp4"
            ins, g, prev = ["-i", str(base)], [], "0:v"
            for k, (p, f0, n, x, y) in enumerate(layers):
                ins += ["-i", str(p)]
                g.append(f"[{k + 1}:v]setpts=PTS-STARTPTS+{f0}/{FPS}/TB[l{k}]")
                g.append(f"[{prev}][l{k}]overlay=x={x}:y={y}:eof_action=pass:"
                         f"enable='between(n,{f0},{f0 + n - 1})'[v{k}]")
                prev = f"v{k}"
            (parts / "composite.filtergraph.txt").write_text(";\n".join(g) + "\n")
            sh(["ffmpeg", "-y", "-v", "error", *ins, "-filter_complex", ";".join(g), "-map", f"[{prev}]", "-frames:v", str(T),
                *VENC, str(video)])
            if not args.keep_parts:
                base.unlink()

    tgt = edl.get("audio_target") or {"lufs": -14, "lra_max": 9, "tp": -1}
    a_in, graph = audio_graph(edl, items, overlays, T, audio_dir, edl["fixes"].get("audio_norm", True),
                              parts / "duck-envelope.wav")
    (parts / "audio.filtergraph.txt").write_text(";\n".join(graph) + "\n")
    mix = parts / "mix.wav"
    pass1, mode = loudnorm_two_pass(a_in, graph, tgt, mix)
    if mode not in ("linear", "skipped (silent)"):
        why = (f"pre-mix LRA {pass1['input_lra']} > {tgt['lra_max']}" if float(pass1["input_lra"]) > tgt["lra_max"]
               else f"linear gain {float(pass1['target_offset']) + tgt['lufs'] - float(pass1['input_i']):+.1f} dB would push "
                    f"true peak {pass1['input_tp']} dBTP past {tgt['tp']}")
        flag(f"loudnorm used {mode} mode, not linear ({why})")

    tmp_out = out.with_name(out.stem + ".tmp.mp4")
    sh(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-i", str(mix), "-map", "0:v", "-map", "1:a", "-c:v", "copy",
        *AENC, "-movflags", "+faststart", str(tmp_out)])
    tmp_out.replace(out)
    qc(out, T, edl_path, pass1, mode, args.until, work / f"{name}.qc.txt",
       [(s["id"], s["f0"]) for s in items[1:] if not s.get("black")])
    if not args.keep_parts:
        keep = parts / "audio.filtergraph.txt"
        (work / f"{name}.audio.filtergraph.txt").write_text(keep.read_text())
        shutil.rmtree(parts)


if __name__ == "__main__":
    main()
