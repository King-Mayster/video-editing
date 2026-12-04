"""How your captions will look (plan style-and-inspo v1.2 §5 P0.6): stills from the real text renderer with the effective style.

  preview_still.py <style> <frame.jpg|-> <out_dir>    -> <out_dir>/<kind>.png per text kind, one `text_bbox:` (with the shadow) and one `ink_bbox:` (glyphs only) line each

The style is stylecfg.load(<style>, fmt=vertical): base + user layer as approved right now, so what you see is what renders
(FM 26: call this after every approval). Text is laid out like the assemblers (wrap at max_line_px, render.fit_cap) and drawn by
render.draw_short over the creator's own frame (cover-cropped to 1080x1920, dimmed; '-' or a missing file = neutral grey), with the
vertical safe rect drawn faintly. Kinds: caption, hook-title (talking-head), plus any other short text kind the user layer touches.
"""

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render  # noqa: E402
import stylecfg  # noqa: E402
from assemble_short import wrap  # noqa: E402

SAMPLE = {"caption": "Your captions look like this", "hook-title": "Your hook title",
          "series-title": "Your series", "series-day": "Day 1", "series-tag": "See you next time"}


def kinds(style, name):
    layer = stylecfg.user_layer(name)
    touched = set((json.loads(layer.read_text()).get("text") or {}) if layer.is_file() else ())
    return [k for k in render.SHORT_KINDS if k in style["text"] and (k in ("caption", "hook-title") or k in touched)]


def still(style, kind, bg):
    spec = dict(style["text"][kind])
    text = SAMPLE[kind].upper() if spec.get("case", "upper" if kind == "hook-title" else "sentence") == "upper" else SAMPLE[kind]
    words = text.split()[:spec.get("max_words", 8)]
    lines = [" ".join(words)]
    if "max_line_px" in spec:  # one real caption chunk: the most words that wrap into max_lines without overflow
        spec["max_lines"] = stylecfg.max_lines(spec)
        font = render.short_font(spec, spec["cap_px"])
        while True:
            lines = wrap(words, spec, lambda s: render.line_width(s, font, spec["cap_px"]))
            if ("(overflow)" not in lines and len(lines) <= spec["max_lines"]) or len(words) == 1:
                lines = [ln for ln in lines if ln != "(overflow)"]
                break
            words = words[:-1]
    cap = render.fit_cap(spec, lines)
    font = render.short_font(spec, cap)
    layer = render.draw_short(spec, lines, font, cap)
    bb = layer.getchannel("A").getbbox()
    ink = render.draw_short(dict(spec, shadow_px=0, shadow_blur_px=0, stroke_px=0), lines, font, cap).getchannel("A").getbbox()
    im = bg.copy()
    d = ImageDraw.Draw(im, "RGBA")
    t, b, l, r = render.SAFE
    d.rectangle((render.W * l, render.H * t, render.W * (1 - r), render.H * (1 - b)), outline=(255, 255, 255, 90), width=3)
    im.alpha_composite(layer)
    return im, bb, ink


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__.strip().splitlines()[2].strip())
    name, frame, out = sys.argv[1], sys.argv[2], Path(sys.argv[3])
    style = stylecfg.load(name, fmt="vertical")
    render.W, render.H = stylecfg.FORMATS["vertical"]["frame"]
    render.SAFE = stylecfg.FORMATS["vertical"]["safe"]
    size = (render.W, render.H)
    if frame != "-" and Path(frame).is_file():
        bg = Image.blend(ImageOps.fit(Image.open(frame).convert("RGB"), size), Image.new("RGB", size), 0.55).convert("RGBA")  # dimmed: its own burned text stays behind
    else:
        bg = Image.new("RGBA", size, (96, 96, 96, 255))
    out.mkdir(parents=True, exist_ok=True)
    for kind in kinds(style, name):
        im, bb, ink = still(style, kind, bg)
        tmp = out / f".{kind}.png"
        im.convert("RGB").save(tmp, "PNG")
        tmp.replace(out / f"{kind}.png")
        print(f"text_bbox: {kind} {' '.join(map(str, bb))}")
        print(f"ink_bbox: {kind} {' '.join(map(str, ink))}")


if __name__ == "__main__":
    main()
