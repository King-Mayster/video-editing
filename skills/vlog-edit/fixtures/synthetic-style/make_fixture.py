"""Synthetic board for the style learner e2e (plan style-and-inspo v1.2 §8.2): renders answers/sources.json with `say` + lavfi.

  make_fixture.py <out-dir>      -> <out-dir>/{past,inspo}/<name>.mp4, kit.json (board entries with real ids), truth.json

Each video is 540x960 30 fps: full-frame colour shots switched at the frozen cut times, a caption block drawn at its zone and size
class (cap height = patchable.CAP_PX at 1920 high, halved), a hook title where sources.json has one, a "WATERMARK" in zone 3 on the
inspo clip, and the 12-min clip's caption moving to zone 2 at 480 s. Speech is `say` placed at known spans; the mix is gained to
exactly -18 LUFS integrated; style-b also carries a quiet tone bed (music_likely). truth.json holds what was rendered: cuts, speech
seconds per audio window, loudness target, music bed. Idempotent: an existing mp4 newer than this file is kept.
"""

import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent

sys.path.insert(0, str(HERE.parents[1] / "scripts"))
import patchable  # noqa: E402
import userenv  # noqa: E402

REPO = userenv.REPO

W, H, FPS, LUFS = 540, 960, 30, -18.0
FONT_PAST = REPO / "assets/fonts/DelaGothicOne/DelaGothicOne-Regular.ttf"
FONT_INSPO = REPO / "assets/fonts/Oswald/Oswald-Bold.ttf"
PALETTE = ["0x1f4e79", "0xf2d16b", "0x2e7d32", "0xf0f0f0", "0x6a1b9a", "0xffb74d"]  # dark/light alternate: every cut changes luma
NOTES = {"style-a": "the captions and the pace", "style-b": "how calm it feels", "style-c": "how fast it moves",
         "style-short": "", "style-long": "the long format"}
ADDED = {"style-a": "2026-10-05", "style-b": "2026-10-04", "style-short": "2026-10-03", "style-long": "2026-10-02",
         "style-c": "2026-10-01"}
SPEECH = {
    "style-a": "Why does this work? Because every caption sits low and reads in one glance. Keep it short and keep it moving.",
    "style-b": "This one is calm. The shots hold a little longer and the voice carries the story from start to finish.",
    "style-c": "Quokka marmalade tangerine. Zeppelin quokka marmalade, again and again, very fast.",
    "style-short": "Short clip, big words.",
    "style-long": "This is a long video. The captions sit low for the first eight minutes and then move to the top. "
                  "Every ten seconds there is a cut, so the pace is calm and even across the whole thing.",
}


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw)


def board_id(kind, path):
    b = Path(path).read_bytes()
    return kind[0] + "-" + hashlib.sha256(b[: 1 << 20] + str(len(b)).encode()).hexdigest()[:8]


def cap_ratio(font):
    f = ImageFont.truetype(str(font), 200)
    b = f.getbbox("H")
    return (b[3] - b[1]) / 200


def zone_xy(zone):
    """Zone 1-9 (row-major) -> centre in px (patchable ZONE_X / ZONE_Y, up = +y)."""
    r, c = (zone - 1) // 3, (zone - 1) % 3
    return W / 2 * (1 + patchable.ZONE_X[c]), H / 2 * (1 - patchable.ZONE_Y[r])


def text_png(tmp, name, text, zone, cap_px, font, alpha=255):
    """Full-canvas RGBA PNG of one text block, centred on its zone (this ffmpeg has no drawtext)."""
    size = round(cap_px * H / 1920 / cap_ratio(font))
    f = ImageFont.truetype(str(font), size)
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx, cy = zone_xy(zone)
    kw = dict(font=f, anchor="mm", align="center", spacing=size // 4)
    d.multiline_text((cx + 2, cy + 2), text, fill=(0, 0, 0, alpha // 2), **kw)
    d.multiline_text((cx, cy), text, fill=(255, 255, 255, alpha), **kw)
    out = tmp / f"{name}.png"
    im.save(out)
    return out


def caption_text(name, case, lines):
    words = {"style-a": "SYNTHETIC CAPTION ONE", "style-b": "SYNTHETIC CAPTION TWO", "style-c": "Synthetic caption three",
             "style-short": "SHORT CLIP", "style-long": "LONG VIDEO CAPTION"}[name]
    w = words.split()
    if lines == 2 and len(w) > 2:
        return " ".join(w[:-1]) + "\n" + w[-1]
    return words


def speech(tmp, name, dur):
    """-> (wav path, [(start, end)] spans). Long clip: the line repeats every 60 s."""
    aiff, wav = tmp / f"{name}.aiff", tmp / f"{name}-speech.wav"
    run(["say", "-v", "Samantha", "-r", "175", "-o", str(aiff), SPEECH[name]])
    run(["ffmpeg", "-y", "-v", "error", "-i", str(aiff), "-af",
         "silenceremove=start_periods=1:start_threshold=-50dB,areverse,silenceremove=start_periods=1:start_threshold=-50dB,areverse",
         "-ar", "48000", "-ac", "1", str(wav)])
    ls = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(wav)]).stdout)
    starts = [0.5] if dur < 10 else [1.0] if dur <= 60 else [float(t) + 1.0 for t in range(0, int(dur) - 60, 60)]
    spans = [(s, min(s + ls, dur - 0.2)) for s in starts]
    return wav, spans


def render(name, src, out, tmp):
    dur = float(src["duration_s"])
    cuts = [0.0] + [float(c) for c in src["cuts_s"]] + [dur]
    vf = [f"drawbox=x=0:y=0:w=iw:h=ih:color={PALETTE[i % len(PALETTE)]}:t=fill:enable='between(t,{a},{b - 0.001})'"
          for i, (a, b) in enumerate(zip(cuts, cuts[1:]))]
    cap = src["captions"]
    font = FONT_INSPO if src["kind"] == "inspo" else FONT_PAST
    ctext = caption_text(name, cap["case"], cap["lines_max"])
    cpx = patchable.CAP_PX[cap["size_class"]]
    texts = []  # (png, enable)
    if "zone_after_480_s" in cap:
        texts.append((text_png(tmp, f"{name}-cap1", ctext, cap["zone"], cpx, font), "between(t,0.5,480)"))
        texts.append((text_png(tmp, f"{name}-cap2", ctext, cap["zone_after_480_s"], cpx, font), f"between(t,480,{dur})"))
    else:
        texts.append((text_png(tmp, f"{name}-cap", ctext, cap["zone"], cpx, font), f"between(t,0.5,{dur})"))
    if src.get("hook_title"):
        h = src["hook_title"]
        texts.append((text_png(tmp, f"{name}-hook", "WHY\nDOES\nTHIS\nWORK", h["zone"], patchable.HOOK_CAP_PX[h["size_class"]], font),
                      "between(t,0,3)"))
    if src.get("watermark"):
        texts.append((text_png(tmp, f"{name}-wm", src["watermark"]["text"], src["watermark"]["zone"], 28, FONT_INSPO, alpha=150),
                      f"between(t,0,{dur})"))
    g = "[0:v]" + ",".join(vf) + "[v0];"
    for i, (_, en) in enumerate(texts):
        g += f"[v{i}][{i + 2}:v]overlay=0:0:enable='{en}'[v{i + 1}];"
    script = tmp / f"{name}.fc"
    wav, spans = speech(tmp, name, dur)
    delays = "".join(f"[1:a]adelay={round(s * 1000)}:all=1,apad=whole_dur={dur}[s{i}];" for i, (s, _) in enumerate(spans))
    mixin = "".join(f"[s{i}]" for i in range(len(spans)))
    bed = "sine=f=220:sample_rate=48000:d={d},volume=-6dB[bed];".format(d=dur) if src.get("music") else ""
    n_in = len(spans) + (1 if bed else 0)
    graph = (f"{delays}{bed}{mixin}{'[bed]' if bed else ''}amix=inputs={n_in}:normalize=0:duration=longest,"
             f"atrim=0:{dur}[mix]") if n_in > 1 else f"{delays}[s0]atrim=0:{dur}[mix]"
    raw = tmp / f"{name}-mix.wav"
    run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=mono:d={dur}", "-i", str(wav),
         "-filter_complex", graph, "-map", "[mix]", "-ar", "48000", "-ac", "1", str(raw)])
    i_now = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", run(["ffmpeg", "-nostats", "-v", "info", "-i", str(raw), "-af", "ebur128",
                                                           "-f", "null", "-"]).stderr)[-1])
    script.write_text(g + f"[1:a]volume={LUFS - i_now:.2f}dB[a]")
    pngs = [x for p, _ in texts for x in ("-loop", "1", "-framerate", str(FPS), "-i", str(p))]
    run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=black:s={W}x{H}:r={FPS}:d={dur}", "-i", str(raw), *pngs,
         "-filter_complex_script", str(script), "-map", f"[v{len(texts)}]", "-map", "[a]", "-t", str(dur), "-c:v", "libx264", "-preset", "ultrafast",
         "-crf", "28", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)])
    return spans


def main():
    out = Path(sys.argv[1])
    srcs = json.loads((HERE / "answers/sources.json").read_text())["sources"]
    srcs = [s | ({"music": True} if s["name"] == "style-b" else {}) for s in srcs]
    kit = {"past": [], "inspo": []}
    truth = {}
    old_truth = json.loads((out / "truth.json").read_text()) if (out / "truth.json").is_file() else {}
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for s in srcs:
            f = out / s["kind"] / f"{s['name']}.mp4"
            f.parent.mkdir(parents=True, exist_ok=True)
            if f.is_file() and f.stat().st_mtime > Path(__file__).stat().st_mtime and s["name"] in old_truth:
                spans = old_truth[s["name"]]["speech_spans"]
            else:
                spans = render(s["name"], s, f, tmp)
                print(f"fixture: {s['kind']}/{f.name} {s['duration_s']} s", flush=True)
            bid = board_id(s["kind"], f)
            kit[s["kind"]].append({"id": bid, "file": f"{s['kind']}/{f.name}", "added": ADDED[s["name"]], "note": NOTES[s["name"]]})
            truth[s["name"]] = {"ref": s["ref"], "id": bid, "kind": s["kind"], "duration_s": s["duration_s"],
                                "cuts_s": s["cuts_s"], "speech_spans": [list(x) for x in spans], "lufs": LUFS,
                                "music": bool(s.get("music"))}
    (out / "kit.json").write_text(json.dumps(kit, indent=1))
    (out / "truth.json").write_text(json.dumps(truth, indent=1))
    print(f"fixture: {sum(len(v) for v in kit.values())} board items -> {out}")


if __name__ == "__main__":
    main()
