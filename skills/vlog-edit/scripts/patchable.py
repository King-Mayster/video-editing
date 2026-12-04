"""The only style.json paths a learned rule may patch (plan style-and-inspo v1.2 §4.4). Data only: no imports, no logic.

Read by learn.py (builds `patch` from the synth `fields`, drops anything not listed here) and by the portal's rule_ok (refuses a
learned.json rule whose patch has a path not listed for its key, or a value its spec rejects). Each entry: `bases` (the styles the
key applies to), optional `path_bases` (a path that exists in fewer bases), `past_only`, `grade`, `min_past_sources`,
`min_source_s`, and `paths`: dotted style path -> a JSON Schema (draft 2020-12). A value is allowed only when
`jsonschema.Draft202012Validator(PATCHABLE[key]["paths"][path]).is_valid(value)`; nobody interprets the specs by hand.
"""

BASES = ("talking-head", "voiceover-short")

# Size class -> cap height in px of the 1920-high vertical canvas. Ceilings come from the vertical safe band (stylecfg.FORMATS
# vertical safe: y 240-1440 px), not taste; width is the assemblers' job (wrap at max_line_px, which is the safe width).
# Caption: 2 lines at the lowest zone (y -0.42, centre 1363.2 px, 76.8 px to the band's bottom edge): cap <= 76.8 / ((1 + pitch) / 2)
#   -> talking-head pitch 1.45: 62.7; voiceover-short pitch 1.6: 59.1. CAPTION_CAP_MAX = 59 (was xl 72: its 2nd line sat in the UI band).
# Hook title (talking-head): 3 lines (max_lines) at y 0.5 (centre 480 px, 240 px to the top edge), pitch 1.3:
#   cap <= 240 / ((1 + 2 * 1.3) / 2) = 133.3 -> HOOK_CAP_MAX = 133. Starter hook is 80 (class m).
CAP_PX = {"xs": 28, "s": 36, "m": 46, "l": 58, "xl": 59}
CAPTION_CAP_MAX = 59
HOOK_CAP_PX = {"xs": 56, "s": 64, "m": 80, "l": 104, "xl": 128}
HOOK_CAP_MAX = 133
ZONE_X = (-0.6, 0.0, 0.6)
ZONE_Y = (0.5, 0.0, -0.42)
CAPCUT_RATIO = {"talking-head": 7.5 / 40, "voiceover-short": 7 / 46}
CAPCUT_TITLES = ("CapCutSansText-Regular", "CapCutSansText-Medium", "CapCutSansText-Bold")

_X = {"type": "number", "enum": list(ZONE_X)}
_Y = {"type": "number", "enum": list(ZONE_Y)}
_ALIGN = {"type": "string", "enum": ["left", "center", "right"]}
_CAP = {"type": "integer", "enum": sorted(CAP_PX.values()), "maximum": CAPTION_CAP_MAX}
_HOOK_CAP = {"type": "integer", "enum": sorted(HOOK_CAP_PX.values()), "maximum": HOOK_CAP_MAX}
_CASE = {"type": "string", "enum": ["upper", "sentence"]}
_FONT = {"type": "string", "maxLength": 200,
         "pattern": r"^(assets/fonts/|kit:fonts/)(?!.*\.\.)(?!.*//)[A-Za-z0-9 _()\[\].+/-]+\.(ttf|otf|TTF|OTF)$"}
_VARIATION = {"enum": [None, "Regular", "Medium", "SemiBold", "Bold", "ExtraBold", "Black"]}
_HEX = {"type": "string", "pattern": "^#[0-9A-F]{6}$"}
_CAPCUT_FONT = {"type": "object", "required": ["title", "path"],
                "properties": {"title": {"enum": list(CAPCUT_TITLES)},
                               "path": {"type": "string",
                                        "pattern": r"^/Applications/CapCut\.app/Contents/Resources/Font/SystemFont/"
                                                   r"CapCutSansText-(Regular|Medium|Bold)\.otf$"}}}



PATCHABLE = {
    "caption-position": {"bases": BASES, "paths": {"text.caption.x": _X, "text.caption.y": _Y, "text.caption.align": _ALIGN}},
    "caption-size": {"bases": BASES, "paths": {"text.caption.cap_px": _CAP,
                                                "capcut.size.caption": {"type": "number", "minimum": 4.0, "maximum": 14.0}}},
    "caption-lines": {"bases": BASES, "paths": {"text.caption.max_lines": {"type": "integer", "minimum": 1, "maximum": 3},
                                                 "text.caption.max_words": {"type": "integer", "minimum": 1, "maximum": 8},
                                                 "text.caption.min_words": {"type": "integer", "minimum": 1, "maximum": 8}}},
    "caption-case": {"bases": BASES, "paths": {"text.caption.case": _CASE}},
    "caption-font": {"bases": BASES, "paths": {"text.caption.font": _FONT, "text.caption.variation": _VARIATION,
                                                "fonts.capcut_kinds.caption": _CAPCUT_FONT}},
    "caption-look": {"bases": BASES, "paths": {"text.caption.color": _HEX,
                                                "text.caption.stroke_px": {"type": "integer", "enum": [0, 2, 4]},
                                                "text.caption.shadow_px": {"type": "integer", "enum": [0, 3]},
                                                "text.caption.shadow_blur_px": {"type": "integer", "enum": [0, 8]},
                                                "text.caption.shadow_alpha": {"type": "number", "enum": [0, 0.45, 0.9]}}},
    "hook-title": {"bases": ("talking-head",), "paths": {"text.hook-title.cap_px": _HOOK_CAP, "text.hook-title.y": _Y,
                                                         "text.hook-title.case": _CASE, "text.hook-title.font": _FONT,
                                                         "text.hook-title.variation": _VARIATION}},
    "pacing": {"bases": BASES, "past_only": True, "min_source_s": 15,
               "paths": {"pacing.avg_shot_s": {"type": "array", "minItems": 2, "maxItems": 2, "items": False,
                                               "prefixItems": [{"type": "number", "minimum": 0.3, "maximum": 30.0}] * 2},
                         "pacing.max_shot_s": {"type": "number", "minimum": 0.3, "maximum": 30.0},
                         "pacing.duration_s": {"type": "array", "minItems": 2, "maxItems": 2, "items": False,
                                               "prefixItems": [{"type": "number", "minimum": 3, "maximum": 3600}] * 2}}},
    "series": {"bases": BASES, "past_only": True, "min_past_sources": 2,
               "path_bases": {"series_phrase": ("talking-head",), "text.series-tag.content": ("talking-head",),
                              "text.series-title.content": ("voiceover-short",)},
               "paths": {"series_phrase": {"type": "string", "minLength": 1, "maxLength": 60},
                         "text.series-tag.content": {"type": "string", "minLength": 1, "maxLength": 60},
                         "text.series-title.content": {"type": "string", "minLength": 1, "maxLength": 60}}},
    "colour": {"bases": BASES, "past_only": True, "grade": True, "min_past_sources": 2,
               "paths": {"colour.grade": {"type": "string", "enum": ["none", "match"]}}},
}

# Keys the synth may use for a note (no patch, no approval, shown with Fix this only). A PATCHABLE key may also come back as a note
# (series seen once, colour from one source, mixed case, a handwritten font): the note then carries no patch.
NOTE_KEYS = ("music", "graphics", "energy", "broll", "transitions", "hook-pattern", "watermark", "short-clip")

# Paths no rule whose derived `from` includes inspo may patch (fnmatch patterns over the dotted path). §4.5.
INSPO_BANNED = ("series_phrase", "text.*.content", "lockup.*", "inserts.logo.*", "inserts.paper.names", "inserts.paper.colours",
                "colour.*")

# FM 14: a rule text naming one of these paid families is refused (case-insensitive, whole words). Shipped OFL faces are never
# listed. Data only; learn.py does the match.
FONT_NAMES_BANNED = ("Helvetica Neue", "Helvetica", "Futura", "Gotham", "Proxima Nova", "Avenir Next", "Avenir", "Gill Sans",
                     "Frutiger", "Univers", "DIN Pro", "DIN Next", "Akzidenz-Grotesk", "Neue Haas Grotesk", "Neue Haas Unica",
                     "Brandon Grotesque", "Circular Std", "Graphik", "Trade Gothic", "Franklin Gothic", "Museo Sans", "Sofia Pro",
                     "Eurostile", "Gilroy", "Aktiv Grotesk", "Sharp Grotesk", "Druk", "GT America", "GT Walsheim", "Euclid Circular",
                     "Founders Grotesk", "Canela", "Tiempos", "Freight Display", "Mark Pro", "Apercu", "SF Pro", "Segoe UI")

# Single-source caps (§4.4 "What one video can carry").
ONE_SOURCE_CONFIDENCE_MAX = 0.6
SERIF_CONFIDENCE_MAX = 0.5
