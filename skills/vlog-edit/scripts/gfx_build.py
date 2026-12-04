"""Talk-route graphics (P1 #1 paper_card): one gfx spec -> a HyperFrames composition -> an opaque 1080x1920 30 fps mp4
that both deliverables use as a full-frame overlay (render.py composites it; the CapCut draft imports the same file).

  gfx_build.py <job-dir> [--only <id>]        # builds every part in edit/gfx.json that is missing (assemble_talk calls build())

Spec (written by assemble_talk.py into edit/gfx.json; code, never the LLM):
  {id, kind: "paper_card", dur_s, paper: "#1C7BB6", heading: "THE RULES", items: [{text, t_rel}], hash}
Layout and motion are the style's measured values (the talk style's style.json inserts.paper): crumpled texture tinted
by a CSS overlay blend over the flat paper colour (mid-grey = neutral), heading on from frame 0 with a 0.17 s left-to-right
reveal, items fading in over 0.13 s from their spoken word (t_rel), held to the end. Composition source is durable in
<job>/graphics-build/<id>/ (index.html + assets); the render goes to <job>/work/gfx/<id>-<hash>.mp4, so an edited card
never reuses a stale part. Gates per part: hyperframes lint + check (exit non-zero = refuse), then render; the output must
be 1080x1920, 30 fps, frame count = dur_s x 30, bt709 tagged.
"""

import argparse
import html
import json
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
FPS = 30


def lum(hexc):
    c = [int(hexc[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def contrast(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def fit_px(text, cap_px, font, max_w=1000):
    """Font size (px) whose 'H' cap is cap_px, shrunk until text fits max_w (the heading's 150 px cap overflows on long
    words; his RISK & DEMAND wraps instead, we shrink one line)."""
    from PIL import ImageFont
    f = ImageFont.truetype(str(font), 200)
    f.set_variation_by_name("Bold")
    b = f.getbbox("H")
    size = 200 * cap_px / (b[3] - b[1])
    w = ImageFont.truetype(str(font), round(size))
    w.set_variation_by_name("Bold")
    return min(size, size * max_w / max(1, w.getlength(text)))


def composition(spec, P, font):
    h, it = P["heading"], P["items"]
    hs = fit_px(spec["heading"], h["cap_px"], font)
    isz = min(fit_px(x["text"], it["cap_px"], font) for x in spec["items"])
    hcol = h["color_on_brown"] if spec["paper"].upper() == "#3D2311" else h["color"]
    # his pastels on his papers fail WCAG 3:1 in places (lavender on blue 2.45:1, hyperframes check): keep the ones that pass
    cols = [c for c in it["colors"] if contrast(c, spec["paper"]) >= 3.0] or [hcol]
    items = "\n".join(
        f'  <div class="item" id="item{k}" style="top:{it["first_centre_px"] + k * it["pitch_px"] - isz / 2:.1f}px;'
        f'color:{cols[k % len(cols)]}">{html.escape(x["text"])}</div>' for k, x in enumerate(spec["items"]))
    tweens = [f'tl.fromTo("#heading", {{clipPath: "inset(0% 100% 0% 0%)"}}, {{clipPath: "inset(0% 0% 0% 0%)", duration: {h["reveal_s"]}, ease: "power2.out"}}, 0);']
    tweens += [f'tl.fromTo("#item{k}", {{opacity: 0}}, {{opacity: 1, duration: {it["fade_s"]}, ease: "power1.out"}}, {x["t_rel"]:.4f});'
               for k, x in enumerate(spec["items"])]
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=1080, height=1920" />
<title>{html.escape(spec["id"])}</title>
<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<style>
@font-face {{ font-family: "Rubik"; src: url("assets/Rubik.ttf") format("truetype"); font-weight: 300 900; font-display: block; }}
html, body {{ margin: 0; background: {spec["paper"]}; }}
#root {{ position: relative; width: 1080px; height: 1920px; overflow: hidden; background: {spec["paper"]}; }}
#paper {{ position: absolute; inset: 0; width: 1080px; height: 1920px; mix-blend-mode: overlay; }}
#heading, .item {{ position: absolute; left: 0; width: 1080px; text-align: center; font-family: "Rubik"; font-weight: 700;
  text-transform: uppercase; line-height: 1; white-space: nowrap; }}
#heading {{ top: {h["top_px"] - hs * 0.13:.1f}px; font-size: {hs:.1f}px; color: {hcol}; }}
.item {{ font-size: {isz:.1f}px; opacity: 0; }}
</style>
</head>
<body>
<div id="root" data-composition-id="main" data-start="0" data-width="1080" data-height="1920" data-fps="{FPS}" data-duration="{spec["dur_s"]:.4f}">
  <img id="paper" src="assets/paper.jpg" alt="" />
  <div id="heading">{html.escape(spec["heading"])}</div>
{items}
</div>
<script>
window.__timelines = window.__timelines || {{}};
var tl = gsap.timeline({{ paused: true }});
{chr(10).join(tweens)}
tl.set({{}}, {{}}, {spec["dur_s"]:.4f});
window.__timelines["main"] = tl;
</script>
</body>
</html>
"""


def run(cmd, cwd):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr)[-3000:]


def build(job, spec, style):
    """Returns the rendered mp4 path (cached by spec hash). Exits on a failed gate."""
    out = job / "work/gfx" / f"{spec['id']}-{spec['hash']}.mp4"
    if out.is_file():
        return out
    P = style["inserts"]["paper"]
    d = job / "graphics-build" / spec["id"]
    (d / "assets").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(REPO / P["texture"], d / "assets/paper.jpg")
    shutil.copyfile(REPO / style["text"]["paper-heading"]["font"], d / "assets/Rubik.ttf")
    (d / "index.html").write_text(composition(spec, P, REPO / style["text"]["paper-heading"]["font"]))
    (d / "spec.json").write_text(json.dumps(spec, indent=1))
    log = []
    for name, cmd in (("lint", ["npx", "hyperframes", "lint", "."]), ("check", ["npx", "hyperframes", "check", ".", "--samples", "5"])):
        rc, txt = run(cmd, d)
        log.append(f"== {name} (exit {rc})\n{txt}")
        (d / "gates.log").write_text("\n".join(log))
        if rc:
            sys.exit(f"gfx {spec['id']}: hyperframes {name} failed (see {d / 'gates.log'})")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp.mp4")
    rc, txt = run(["npx", "hyperframes", "render", ".", "-o", str(tmp), "--fps", str(FPS), "--sdr", "--quiet"], d)
    if rc or not tmp.is_file():
        sys.exit(f"gfx {spec['id']}: render failed: {txt[-800:]}")
    # tag bt709 SDR (the composite and CapCut read the tags; render.py conforms it anyway)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(tmp), "-c", "copy", "-color_primaries", "bt709", "-color_trc", "bt709",
                    "-colorspace", "bt709", "-color_range", "tv", str(out)], check=True)
    tmp.unlink()
    v = json.loads(subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                                   "stream=width,height,r_frame_rate,nb_read_frames", "-of", "json", str(out)],
                                  capture_output=True, text=True).stdout)["streams"][0]
    want = round(spec["dur_s"] * FPS)
    if (v["width"], v["height"], v["r_frame_rate"]) != (1080, 1920, "30/1") or abs(int(v["nb_read_frames"]) - want) > 1:
        out.unlink()
        sys.exit(f"gfx {spec['id']}: render is {v}, wanted 1080x1920 30/1 {want} frames")
    # duplicate-frame gate (graphics skill: fail > 8%), measured where frames must change: inside the heading reveal and
    # every item fade (a static card repeats frames by design between builds)
    md5 = [l.split(",")[-1].strip() for l in subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-f", "framemd5", "-"],
                                                         capture_output=True, text=True).stdout.splitlines() if not l.startswith("#")]
    P_ = style["inserts"]["paper"]
    wins = [(0, round(P_["heading"]["reveal_s"] * FPS))] + [(round(x["t_rel"] * FPS), round(x["t_rel"] * FPS) + round(P_["items"]["fade_s"] * FPS))
                                                         for x in spec["items"]]
    pairs = [(i, i + 1) for a, b in wins for i in range(a, min(b, len(md5) - 1))]
    dup = sum(md5[i] == md5[j] for i, j in pairs) / max(1, len(pairs))
    (d / "gates.log").write_text("\n".join(log) + f"\n== duplicate frames inside animated windows: {dup:.0%} of {len(pairs)} pairs (gate 8%)\n")
    if dup > 0.08:
        out.unlink()
        sys.exit(f"gfx {spec['id']}: {dup:.0%} duplicate frames inside its animated windows (> 8%); see {d / 'gates.log'}")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("job", type=Path)
    ap.add_argument("--only")
    a = ap.parse_args()
    job = a.job.resolve()
    edl = json.loads((job / "edit/edl.json").read_text())
    style = json.loads((REPO / "styles" / edl["style"] / "style.json").read_text())
    for spec in json.loads((job / "edit/gfx.json").read_text()):
        if a.only in (None, spec["id"]):
            print(build(job, spec, style))


if __name__ == "__main__":
    main()
