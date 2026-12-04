"""Crop/scale for a source on a canvas, shared by render.py (FFmpeg crop) and capcut_draft.py (clip.scale +
transform.x) so both deliverables frame a shot identically. Short-form (9:16) EDLs only; long form keeps its own path.

EDL convention (short form): `scale` 1.0 = fill the canvas (no bars); > 1 punches in on top of fill. `reframe_x`
-1..1 picks which part of the overflow is shown: -1 = left edge of the source, 0 = centre, +1 = right edge.
CapCut's clip.scale is relative to FIT (1.0 = whole source visible, bars), so the draft writes fill × EDL scale;
its transform.x is in half-canvas widths (checked: Tems Clip 3840x2160 on 1080x1920 at 3.159, x −0.636; a 4.06 overlay
at x 2.875, which only lands on-canvas in half-width units), positive = image moves right.

Failure modes, enumerated before the code:
R1  4:3 source (GoPro 4000x3000) into 9:16: fill is 2.37, not the 16:9 3.16. [G] computed from the source's own aspect.
R2  Rotated source (iPhone coded 3840x2160 + rotation -90): fill computed from CODED dims gives 3.16 instead of 1.0.
    [G] callers pass DISPLAY dims (capcut_draft.probe / render probe already swap on ±90).
R3  reframe_x past the edge (|x| > 1) would expose canvas background. [G] clamped to -1..1.
R4  Punch-in on top of fill counted twice (EDL scale already including fill, the long-form 1.78 habit). [G] EDL scale
    < 1 is refused here (would show bars); the short assembler only writes 1.0 or a punch-in.
R5  Source exactly the canvas aspect (portrait phone on 9:16): overflow 0, reframe_x is a no-op. [G] offset 0, no error.
R6  Overflow vertical, not horizontal (a source taller than 9:16): reframe_x does nothing, crop centres vertically.
"""


def fit(src_w, src_h, cw, ch):
    return min(cw / src_w, ch / src_h)


def fill_scale(src_w, src_h, cw, ch):
    f = fit(src_w, src_h, cw, ch)
    return max(cw / (src_w * f), ch / (src_h * f))


def frame(src_w, src_h, cw, ch, scale=1.0, reframe_x=0.0):
    """Displayed size and crop origin in canvas pixels, plus the CapCut clip.scale / transform.x for the same framing."""
    if scale < 1.0 - 1e-9:
        raise ValueError(f"scale {scale} < 1 would show bars (R4)")
    rx = max(-1.0, min(1.0, reframe_x))
    f = fit(src_w, src_h, cw, ch)
    k = fill_scale(src_w, src_h, cw, ch) * scale
    dw, dh = src_w * f * k, src_h * f * k
    over_x = dw - cw
    return {
        "disp_w": dw,
        "disp_h": dh,
        "crop_x": over_x * (1 + rx) / 2,
        "crop_y": (dh - ch) / 2,
        "capcut_scale": k,
        "capcut_x": -rx * over_x / cw + 0.0,
    }


def fit_frame(src_w, src_h, cw, ch, k=1.0, reframe_x=0.0):
    """fit (EDL "fit": true or a number k >= 1): the whole source contained in the canvas (full width for a landscape
    source on 9:16), scaled k×, over a blurred fill. The foreground is cropped to the canvas; reframe_x picks which part
    of a k > 1 overflow shows, as in frame(). CapCut: clip.scale = k (1.0 = fit), transform.x in half-canvas widths."""
    rx = max(-1.0, min(1.0, reframe_x))
    f = fit(src_w, src_h, cw, ch) * k
    dw, dh = src_w * f, src_h * f
    over_x = max(0.0, dw - cw)
    return {"disp_w": dw, "disp_h": dh, "crop_x": over_x * (1 + rx) / 2, "crop_y": max(0.0, dh - ch) / 2,
            "capcut_scale": k, "capcut_x": -rx * over_x / cw + 0.0}


def rect_frame(src_w, src_h, cw, ch, rect):
    """Inset placement (EDL segment `rect`, short form; logo stickers): the whole source at width rect.w x canvas width,
    centred at (rect.x, rect.y) in normalised canvas units (x right-positive, y UP-positive, as EDL text). Render places
    the scaled image at (left, top); CapCut: clip.scale relative to fit, transform in half-canvas units (y up-positive,
    as the writer already uses for text)."""
    f = fit(src_w, src_h, cw, ch)
    dw = rect["w"] * cw
    dh = dw * src_h / src_w
    return {"disp_w": dw, "disp_h": dh, "left": cw / 2 + rect["x"] * cw / 2 - dw / 2, "top": ch / 2 - rect["y"] * ch / 2 - dh / 2,
            "capcut_scale": dw / (src_w * f), "capcut_x": float(rect["x"]), "capcut_y": float(rect["y"])}
