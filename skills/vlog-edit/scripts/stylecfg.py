"""Effective style = base styles/<name>/style.json  (+)  user layer <CONFIG>/styles/<name>.json  (+)  job
input/style_overrides.json. One merge rule everywhere: dicts merge recursively, anything else replaces, '_' keys are
notes and never merge. The base is taste (shared, versioned); the user layer is one machine's settings (CapCut font
blocks copied from that machine's drafts, standing corrections); the job file is one video's exceptions.

Format = canvas, chosen per video (vertical | youtube). A style's `layouts.<format>` block holds only its pixel-valued taste
for that canvas. Precedence: base -> base layouts.<fmt> -> user layer -> layouts.<fmt> again (base + user, so a canvas-specific
value beats a generic user one: a learned caption y never leaks into YouTube) -> job input/style_overrides.json (wins) -> canvas. A style with no `layouts` keeps its own canvas and serves
only the format that matches it.

  stylecfg.py format <vertical|youtube> [job]   remember the choice (config.json) and set it for the job (edit/brief.json)
"""

import json
import os
import re
import sys
from pathlib import Path

import userenv

# safe = fraction of the frame kept clear of text: top, bottom, left, right.
# vertical (platform UI overlays): top 240/1920 and right 140/1080 (TikTok In-Feed safe-zone template as quoted by third-party
# checkers: no first-party TikTok number was found, and the checkers disagree by 80-240 px), bottom 480/1920 (the caption +
# username overlay on organic posts), left 6% (Meta Reels). Meta's widely quoted 14% top / 35% bottom / 6% sides is its Reels
# ADS spec (room for the CTA button), so the bottom here is looser than an ad would need.
# youtube: SMPTE ST 2046-1 title safe (centred 90%), a broadcast standard; YouTube publishes no burn-in safe zone of its own.
FORMATS = {
    "vertical": {"frame": [1080, 1920], "name": "vertical", "safe": [0.125, 0.25, 0.06, 0.13]},
    "youtube": {"frame": [1920, 1080], "name": "YouTube", "safe": [0.05, 0.05, 0.05, 0.05]},
}


def band_ok(spec, lines, fmt="vertical"):
    """The block (cap x (1 + pitch x (lines - 1)), centred on y) inside the format's safe band (FORMATS)."""
    Hf = FORMATS[fmt]["frame"][1]
    top, bottom = Hf * FORMATS[fmt]["safe"][0], Hf * (1 - FORMATS[fmt]["safe"][1])
    cy = Hf / 2 * (1 - spec["y"])
    half = spec["cap_px"] * (1 + spec.get("line_pitch", 1.2) * (lines - 1)) / 2
    return cy - half >= top - 0.5 and cy + half <= bottom + 0.5


def max_lines(spec, fmt="vertical"):
    """Lines a block may wrap to: the style's max_lines (2 when unset); a line past 2 only on the vertical canvas and only while
    the block stays inside its safe band, the bound learn.py refuses a rule by (3 lines at the lowest zone: talking-head up to
    39.4 px, voiceover-short 36.6). learn validates vertical only, so any other format stops at 2."""
    n = spec.get("max_lines", 2)
    while n > 2 and not (fmt == "vertical" and band_ok(spec, n)):
        n -= 1
    return n


def merge(base, over):
    out = dict(base)
    for k, v in over.items():
        if not k.startswith("_"):
            out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def user_layer(name):
    return userenv.CONFIG / "styles" / f"{name}.json"


KIT_KINDS = ("caption", "series-title", "series-day", "hook-title", "series-tag")  # drawn by render.short_font (kit: fonts only there)


def font_path(font, where="font"):
    """A text block's font -> absolute path. REPO-relative (assets/fonts/...), or kit:fonts/<file> = the creator's own font in
    CONFIG/kit/main/fonts/ (the KIT path rule, as kit.py). Refused, with a plain exit naming `where`: an absolute path, '..', a
    kit: path outside fonts/, or one whose resolved file (symlinks followed, the kit folder itself may be a link) leaves it."""
    s = str(font)
    kit = s.startswith("kit:")
    rel = Path(s[4:] if kit else s)
    root = userenv.CONFIG / "kit/main" if kit else userenv.REPO
    if rel.is_absolute() or ".." in rel.parts or (kit and (len(rel.parts) < 2 or rel.parts[0] != "fonts")):
        inside = f"kit:fonts/<file> (your fonts in {root / 'fonts'})" if kit else f"a path inside {userenv.REPO}"
        sys.exit(f"{where} {s} must be {inside} (no absolute path, no '..')")
    f = root / rel
    if kit and f.exists() and not (f.resolve().is_relative_to((root / "fonts").resolve())
                                   and (root / "fonts").resolve().is_relative_to(root.resolve())):  # fonts/ or a folder in it linked out
        sys.exit(f"{where} {s} resolves outside your kit's fonts folder ({root / 'fonts'}); refused")
    if not f.is_file():
        if kit:
            sys.exit(f"{where} {s} is not in your kit any more (looked for {f}); add the font back to Your stuff, or undo the rule that set it")
        sys.exit(f"{where} {s} not found (looked for {f})")
    return f


def fonts_ok(s, name):
    """Every text block's font file exists (under the taste root, or kit:fonts/ for the kinds render.short_font draws) and its
    variation is a named instance of it."""
    for kind, spec in s.get("text", {}).items():
        if not isinstance(spec, dict) or "font" not in spec:
            continue
        where = f"style '{name}': text.{kind}.font"
        if str(spec["font"]).startswith("kit:") and kind not in KIT_KINDS:
            sys.exit(f"{where} {spec['font']}: a kit font is only used for {', '.join(KIT_KINDS)}")
        f = font_path(spec["font"], where)
        from PIL import ImageFont

        try:
            font = ImageFont.truetype(str(f), 20)
        except OSError:
            sys.exit(f"{where} {spec['font']} is not a readable font file")
        if spec.get("variation"):
            try:
                font.set_variation_by_name(spec["variation"])
            except (OSError, ValueError):
                sys.exit(f"style '{name}': text.{kind}.variation {spec['variation']!r} is not a named instance of {spec['font']}")


def _json(p):
    try:
        d = json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def format_of(job=None):
    """The job's edit/brief.json format, else the remembered config.json format, else vertical. Unknown values warn once."""
    for where, f in ((Path(job) / "edit/brief.json" if job else None, None), (None, userenv.CFG.get("format"))):
        if where is not None:
            f = _json(where).get("format")
        if f in FORMATS:
            return f
        if f is not None:
            print(f"warning: ignored format {f!r} in {where or userenv.CONFIG / 'config.json'} (vertical or youtube)", file=sys.stderr)
    return "vertical"


def fit_format(s, name, fmt):
    """Base style -> its taste for this canvas, or a plain stop when the style has no layout for it."""
    want = FORMATS[fmt]["frame"]
    lay = s.get("layouts")
    if lay is None:
        if (s.get("canvas") or {}).get("frame") != want:
            sys.exit(f"style {name}: {name} has no {FORMATS[fmt]['name']} layout yet; pick the other format or a style made for it")
        return s
    if fmt not in lay:
        sys.exit(f"style {name}: {name} has no {FORMATS[fmt]['name']} layout yet; pick the other format or a style made for it")
    return merge(s, lay[fmt])


def set_format(fmt, job=None):
    """Remember the choice in config.json (other keys kept) and set it for the job; both writes atomic."""
    if fmt not in FORMATS:
        sys.exit(f"format {fmt!r}: pick vertical or youtube")
    for p in [userenv.CONFIG / "config.json"] + ([Path(job) / "edit/brief.json"] if job else []):
        p.parent.mkdir(parents=True, exist_ok=True)
        d = _json(p) | {"format": fmt}
        tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(d, indent=1) + "\n")
        tmp.replace(p)
    print(f"format: {fmt} ({'x'.join(map(str, FORMATS[fmt]['frame']))}), remembered for the next video")


def load(name, job=None, fmt=None, frame=None):
    """fmt: the canvas to fit (assemblers). frame: the EDL's canvas, mapped back to its format (render, CapCut writer)."""
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        sys.exit(f"{name!r} is not a style name (letters, digits, - and _ only); pick one of the styles in {userenv.REPO / 'styles'}")
    base = userenv.REPO / "styles" / name / "style.json"
    if not base.is_file():
        sys.exit(f"style '{name}' is not installed (looked for {base}); pick one of the styles in {base.parent.parent} or set talk_style in {userenv.CONFIG / 'config.json'}")
    s = json.loads(base.read_text())
    if frame is not None:
        fmt = next((k for k, v in FORMATS.items() if v["frame"] == list(frame)), None)
    if fmt:
        s = fit_format(s, name, fmt)
    u = user_layer(name)
    if u.is_file():
        s = merge(s, json.loads(u.read_text()))
        if fmt and fmt in (s.get("layouts") or {}):  # canvas-specific (base + user layouts.<fmt>) beats a generic user value
            s = merge(s, s["layouts"][fmt])
    so = Path(job) / "input/style_overrides.json" if job else None
    if so and so.is_file():
        s = merge(s, json.loads(so.read_text()))
    if fmt:
        s = merge(s, {"canvas": {"frame": FORMATS[fmt]["frame"]}})
    fonts_ok(s, name)
    return s


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4) or sys.argv[1] != "format":
        sys.exit(__doc__.strip().splitlines()[-1].strip())
    set_format(sys.argv[2], sys.argv[3] if len(sys.argv) == 4 else None)
