"""Customize my style: learn a user layer from the board (plan style-and-inspo v1.2 §3-4). In-session vision, like shotlog:
code prepares, the session reads the sheets and answers, code validates and writes. The model never writes a style path.

  learn.py --begin [--kind past|inspo] [--limit N] [--force]   board -> order -> frame budget -> open the run (--force: replace a live one)
  learn.py --prep <id>                               measure + sheets + transcript for one source; prints its style-learn prompt
  learn.py --record <id> <answer.json>               validate one source's answer -> LEARN/<id>/learn.json
  learn.py --synth --base <style>                    print the style-synth prompt over the sources studied so far
  learn.py --synth --base <style> --answer <f.json>  answer -> CONFIG/styles/<style>/learned.json (partial while sources are open)

Board = CONFIG/kit/main/kit.json past[] / inspo[]; LEARN = CONFIG/kit/learn/<id>/ (local only). Run state: LEARN/log/runs/learn.<run>.json
(progress.Run, in-session lease; --prep/--record/--synth open the plan's run by id). Refusals name the key and the reason; the run continues (LEARN/log/synth-<style>.json lists them).
Run a first --synth as soon as min(3, total) sources are done; a 1-video board synthesizes the moment that one finishes.
"""

import argparse
import copy
import fnmatch
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from pathlib import Path

from jsonschema import Draft202012Validator
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
sys.path.insert(0, str(HERE))
import contact_sheets  # noqa: E402
import ingest  # noqa: E402
import measure as M  # noqa: E402
import patchable as P  # noqa: E402
import progress  # noqa: E402
import stylecfg  # noqa: E402
import userenv  # noqa: E402

CONFIG = userenv.CONFIG
KIT, LEARN, STYLES = CONFIG / "kit/main", CONFIG / "kit/learn", CONFIG / "styles"
SCHEMA = json.loads((SKILL / "schemas/learned.schema.json").read_text())
DEFS = SCHEMA["$defs"]
BUDGET, F_MIN, F_MAX, SHARE = 900, 40, 200, {"past": 2, "inspo": 1}
PER_SHEET = contact_sheets.COLS * contact_sheets.ROWS
FIRST_SYNTH = 3
LEASE_S = float(os.environ.get("VE_LEARN_LEASE_S") or progress.SESSION_LEASE_S)  # in-session lease (env: the e2e's short-lease probe)
NO_RUN = (f"no open run (it lapsed after {LEASE_S:.0f} s without a learn.py call, or a newer --begin replaced it); run "
          f"`{userenv.CLI} run learn.py --begin` again: sources already studied are reused, only the rest is redone")
NAMES = {"caption-position": "Caption position", "caption-size": "Caption size", "caption-lines": "Caption lines",
         "caption-case": "Caption case", "caption-font": "Caption font", "caption-look": "Caption look",
         "hook-title": "Hook title", "pacing": "Pacing", "series": "Series", "colour": "Colour"}
CAPCUT_DIR = "/Applications/CapCut.app/Contents/Resources/Font/SystemFont/"
ANCHOR = {"white": "#FFFFFF", "yellow": "#FFE14D", "black": "#111111"}
STROKE = {"none": 0, "thin": 2, "thick": 4}
SHADOW = {"none": (0, 0, 0), "soft": (3, 8, 0.45), "hard": (3, 0, 0.9)}
WEIGHT_VAR = {"regular": "Regular", "medium": "Medium", "bold": "Bold", "black": "Black"}


def validator(name, extra=None):
    return Draft202012Validator({"$ref": f"#/$defs/{name}", "$defs": DEFS} | (extra or {}))


def errs(name, inst):
    return [f"{'/'.join(map(str, e.path)) or '(root)'}: {e.message}" for e in validator(name).iter_errors(inst)]


def inline(name):
    """A $def with every #/$defs/... reference resolved (the prompt carries the schema whole)."""
    def res(s):
        if isinstance(s, dict):
            if "$ref" in s:
                node = SCHEMA
                for k in s["$ref"].lstrip("#/").split("/"):
                    node = node[k]
                return res(copy.deepcopy(node)) | {k: res(v) for k, v in s.items() if k != "$ref"}
            return {k: res(v) for k, v in s.items()}
        return [res(v) for v in s] if isinstance(s, list) else s
    return res(copy.deepcopy(DEFS[name]))


def load_prompt(name):
    text = userenv.read(SKILL / f"prompts/{name}.md")
    front, body = text.split("\n---\n", 1)
    parts, cur = {}, None
    for line in body.splitlines():
        if line.startswith("## ") and line[3:].strip() in ("system", "user"):
            cur = line[3:].strip()
            parts[cur] = []
        elif cur:
            parts[cur].append(line)
    return {k: "\n".join(v).strip() for k, v in parts.items()}


def jdump(p, d):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.tmp")
    tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False, allow_nan=False) + "\n")
    tmp.replace(p)


def strict_loads(text):
    """json.loads that refuses NaN / Infinity and numbers that overflow to inf (a model answer must be finite)."""
    def const(x):
        raise ValueError(f"non-finite number {x}")

    def num(s):
        v = float(s)
        if not math.isfinite(v):
            raise ValueError(f"non-finite number {s}")
        return v
    return json.loads(text, parse_constant=const, parse_float=num)


def jload(p, default=None):
    try:
        return strict_loads(Path(p).read_text())
    except (OSError, ValueError):
        return default


def load_answer(path):
    """-> (answer, error): a model answer file, parsed strictly."""
    try:
        return strict_loads(Path(path).read_text()), None
    except OSError as e:
        return None, f"answer not readable: {e}"
    except ValueError as e:
        return None, f"answer is not finite JSON: {e}"


# ---------------------------------------------------------------- board, order, budget, frame plan

def board_id(kind, path):
    b = Path(path).read_bytes()
    return kind[0] + "-" + hashlib.sha256(b[: 1 << 20] + str(len(b)).encode()).hexdigest()[:8]


def board(kind=None):
    """Board items in study order: own posts first, then creators you like, newest first inside each."""
    k = jload(KIT / "kit.json", {}) or {}
    out = []
    for pocket in ("past", "inspo"):
        if kind and pocket != kind:
            continue
        rows = [r for r in k.get(pocket, []) if isinstance(r, dict) and isinstance(r.get("file"), str)]
        for pos, r in enumerate(rows):
            f = KIT / r["file"]
            if not f.is_file() or not f.resolve().is_relative_to((KIT / pocket).resolve()):
                print(f"learn: skipped {r['file']} (not a file in {pocket}/)", file=sys.stderr)
                continue
            rid = r.get("id") if re.fullmatch(r"[pi]-[0-9a-f]{8}", str(r.get("id"))) else board_id(pocket, f)
            out.append({"id": rid, "kind": pocket, "name": f.stem[:80], "file": str(f), "added": str(r.get("added", "")),
                        "note": str(r.get("note", ""))[:300], "_pos": pos})
    out.sort(key=lambda r: (r["kind"] != "past", tuple(-ord(c) for c in r["added"]), -r["_pos"]))
    return out


def plan_frames(duration, F):
    """Whole video under F frames: 1/s for 10 s (the hook), 1/2 s to 60 s, the rest evenly to the end (at most 1/2 s); under 10 s
    1 per 0.5 s, floor 8. Computed before any ffmpeg call (FM 11)."""
    d = float(duration)
    if d < 10:
        n = int(d * 2)
        t = [i * 0.5 for i in range(n)] if n >= 8 else [d * (i + 0.5) / 8 for i in range(8)]
        return [round(x, 3) for x in t[:max(F, 8)]]
    t = [float(i) for i in range(10)] + [float(x) for x in range(10, int(min(d, 60.0) - 1e-9) + 1, 2) if x < d]
    t = t[:F]
    r = min(F - len(t), int((d - 60) / 2)) if d > 60 else 0  # never denser than 1/2 s past 60 s (a 73 s post needs 6, not 165)
    if r > 0:
        t += [60 + (d - 60) * (i + 1) / r for i in range(r)]
    return [round(min(x, max(d - 0.05, 0)), 3) for x in t]


def budgets(items):
    """F_i = clamp(B x share / sum(shares), 40, 200); while the planned frames exceed B, the oldest source drops (FM 43)."""
    keep = list(items)
    dropped = []
    while keep:
        tot = sum(SHARE[i["kind"]] for i in keep)
        for i in keep:
            i["budget"] = int(max(F_MIN, min(F_MAX, BUDGET * SHARE[i["kind"]] / tot)))
            i["frames"] = plan_frames(i["duration_s"], i["budget"])
        if sum(len(i["frames"]) for i in keep) <= BUDGET:
            break
        old = min(keep, key=lambda i: (i["added"], -i["_pos"]))
        keep.remove(old)
        dropped.append(old["id"])
    return keep, dropped


# ---------------------------------------------------------------- per source

def sdir(i):
    return LEARN / i


def plan_file():
    return LEARN / "log/plan.json"


def the_plan():
    p = jload(plan_file())
    if not p:
        sys.exit(f"learn: no plan yet; run {userenv.CLI} run learn.py --begin")
    return p


def item_of(p, sid):
    it = next((x for x in p["items"] if x["id"] == sid), None)
    if it is None:
        sys.exit(f"learn: {sid} is not in this run's plan (studied: {', '.join(x['id'] for x in p['items'])})")
    return it


def is_done(it):
    """A valid learn.json made from this same frame plan (re-runs reuse LEARN/<id>/, like shotlog is_done)."""
    d = sdir(it["id"])
    m, lf = jload(d / "measure.json"), jload(d / "learn.json")
    return bool(m and lf and m.get("frames") == it["frames"] and not errs("learn_file", lf))


def tile_of(w, h):
    """contact_sheets tile for a source: 9:16-ish portrait gets (270, 480) frames with the label in a strip below (never over
    zones 1-3); anything else keeps the default 480x270 tile."""
    return (270, 480) if h > w else None


def zone_rect(k, zone, w, h):
    """Sheet px (x0, y0, x1, y1) of zone 1-9 inside tile k (0-8) of a sheet: the video area as contact_sheets letterboxes it."""
    tile = tile_of(w, h)
    tw, th = tile or (contact_sheets.TW, contact_sheets.TH)
    ch = th + (contact_sheets.STRIP if tile else 0)
    sc = min(tw / w, th / h)
    vw, vh = w * sc, h * sc
    ox, oy = (k % 3) * tw + (tw - vw) / 2, (k // 3) * ch + (th - vh) / 2
    c, r = (zone - 1) % 3, (zone - 1) // 3
    return ox + vw * c / 3, oy + vh * r / 3, ox + vw * (c + 1) / 3, oy + vh * (r + 1) / 3


def draw_grid(sheet, w, h, tiles=PER_SHEET):
    """The 3x3 zone grid (1-9 row-major) over the video area of every tile, numbers in each cell's corner."""
    im = Image.open(sheet).convert("RGB")
    d = ImageDraw.Draw(im, "RGBA")
    f = ImageFont.truetype("/System/Library/Fonts/Menlo.ttc", 14)
    for k in range(tiles):
        for z in range(1, 10):
            x0, y0, x1, y1 = zone_rect(k, z, w, h)
            d.rectangle((x0, y0, x1, y1), outline=(0, 255, 255, 110), width=1)
            d.text((x0 + 3, y0 + 2 + (34 if z == 1 and not tile_of(w, h) else 0)), str(z), font=f, fill=(0, 255, 255, 200))
    im.save(sheet, quality=80)


def cut_frame(proxy, t, out):
    if not out.is_file():
        out.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-ss", f"{t:.3f}", "-i", str(proxy), "-frames:v", "1",
                        "-q:v", "3", str(out)], check=True)
    return out


def frame_rel(sid, t):
    return f"{sid}/frames/{sid}-{t:.1f}.jpg"


def prep(it):
    """measure.json + sheets (zone grid) + transcript + the 1.0 s thumbnail, all under LEARN/<id>/. Idempotent per frame plan."""
    d = sdir(it["id"])
    m = jload(d / "measure.json")
    if not (m and m.get("frames") == it["frames"] and not errs("measure", m)):
        m = M.measure(Path(it["file"]), d, it["id"], it["frames"], it["budget"])
    sh = d / "sheets"
    sh.mkdir(parents=True, exist_ok=True)
    want = math.ceil(len(it["frames"]) / PER_SHEET)
    have = sorted(sh.glob(f"{it['id']}-*.jpg"))
    stamp = sh / ".plan"
    tile = tile_of(m["w"], m["h"])
    if len(have) != want or jload(stamp) != {"frames": it["frames"], "tile": list(tile) if tile else None}:
        for f in have:
            f.unlink()
    proxy = M.proxy_of(d, it["id"])
    _, n = contact_sheets.sheets_for(proxy, m["duration_s"], sh, times=it["frames"], tile=tile)
    if n:
        for k, f in enumerate(sorted(sh.glob(f"{it['id']}-*.jpg"))):
            draw_grid(f, m["w"], m["h"], min(PER_SHEET, len(it["frames"]) - k * PER_SHEET))
        stamp.write_text(json.dumps({"frames": it["frames"], "tile": list(tile) if tile else None}))
    cut_frame(proxy, min(1.0, m["duration_s"] / 2), d / "frames" / f"{it['id']}-1.0.jpg")
    return m, sorted(sh.glob(f"{it['id']}-*.jpg"))


def caption_stats(d, m):
    segs = []
    for f in sorted((d / "transcript").glob("vo-*.json")):
        segs += jload(f, {}).get("segments", [])
    words = sum(len(s.get("text", "").split()) for s in segs)
    talk = sum(s["end"] - s["start"] for s in segs)
    return (f"speech share {m['speech_pct']} % of {m['sampled_s']} s transcribed; {words} words, "
            f"{words / talk if talk else 0:.1f} words per second of speech, {words / len(segs) if segs else 0:.1f} words per phrase"
            + (" (from samples across the video)" if len(m.get("audio_windows") or []) > 1 else ""))


def measure_table(m):
    s = m["shot_s"]
    return "\n".join([
        f"- duration {m['duration_s']} s, {m['orientation']} {m['w']}x{m['h']}, {m['fps']} fps",
        f"- {len(m['cuts'])} cuts; shot length avg {s['avg']} s, median {s['median']} s, longest {s['max']} s",
        f"- first cut at {m['hook']['first_cut_s']} s; first speech at {m['hook']['first_speech_s']} s",
        f"- loudness {m['loudness']['i_lufs']} LUFS; music bed {'likely' if m['music_likely'] else 'unlikely'} ({m['music_pct']} % of non-speech seconds)",
        f"- {len(m['frames'])} frames sampled on {math.ceil(len(m['frames']) / PER_SHEET)} sheets: 1/s for the first 10 s, 1/2 s to 60 s, then evenly to the end"])


def learn_prompt(it, m, sheets):
    pr = load_prompt("style-learn.v1")
    d = sdir(it["id"])
    excerpt = caption_stats(d, m)
    if it["kind"] == "past":
        words = []
        for s in jload(d / "transcript/vo-01.json", {}).get("segments", []):
            words += s.get("text", "").split()
        excerpt = f"first words: {' '.join(words[:40]) or '(no speech)'}\n{excerpt}"
    link_dir = Path(tempfile.mkdtemp(prefix="learn-"))
    links = []
    for k, s in enumerate(sheets, 1):
        ln = link_dir / f"sheet-{k:02d}.jpg"
        ln.symlink_to(s.resolve())
        links.append(str(ln))
    body = "answer_past" if it["kind"] == "past" else "answer_inspo"
    sch = inline("answer_body")
    if body == "answer_inspo":
        sch["properties"]["text_seen"]["maxItems"] = 0
    media = "\n".join(f"{k}. {p}" for k, p in enumerate(links, 1))
    user = pr["user"].format(source_kind=it["kind"], measure=measure_table(m), transcript_excerpt=excerpt, media=media,
                             schema=json.dumps(sch, ensure_ascii=False))
    return {"id": it["id"], "system": pr["system"], "user": user, "sheets": links}


def cites(answer):
    for k in ("captions", "font", "hook", "graphics"):
        for c in (answer.get(k) or {}).get("frames", []) if isinstance(answer.get(k), dict) else []:
            if isinstance(c, dict):
                yield k, c


def cite_t(frames, sheet, tile):
    k = (sheet - 1) * PER_SHEET + (tile - 1)
    return frames[k] if 0 <= k < len(frames) else None


# ---------------------------------------------------------------- synth: fields -> patch (the PATCHABLE table), refusals

class Refuse(Exception):
    pass


def kit_font(weight):
    """An owned kit font whose weight (file name, else Pillow's style name) matches, as kit:fonts/<file>; else None."""
    words = {"black": ("black", "heavy"), "bold": ("bold", "semibold", "extrabold"), "medium": ("medium",),
             "regular": ("regular", "book", "normal", "roman")}
    for f in (jload(KIT / "kit.json", {}) or {}).get("fonts", []):
        if not (isinstance(f, dict) and f.get("owned") and str(f.get("file", "")).startswith("fonts/")):
            continue
        path = KIT / f["file"]
        if not path.is_file():
            continue
        try:
            style = ImageFont.truetype(str(path), 20).getname()[1] or ""
        except OSError:
            continue
        name = (Path(f["file"]).stem + " " + style).lower().replace("-", " ")
        found = next((w for w, ws in words.items() if any(re.search(rf"\b{x}\b", name) for x in ws)), "regular")
        if found == weight and Draft202012Validator(P.PATCHABLE["caption-font"]["paths"]["text.caption.font"]).is_valid("kit:" + f["file"]):
            return "kit:" + f["file"]
    return None


def ofl_font(cls, weight):
    """Look class -> (shipped OFL file, variation, closest-we-ship); None = no font patch (note only)."""
    if cls == "heavy-geometric-sans":
        return "assets/fonts/Montserrat/Montserrat[wght].ttf", "Black", False
    if cls == "condensed-sans":
        return ("assets/fonts/BebasNeue/BebasNeue-Regular.ttf", None, False) if weight == "black" else \
               ("assets/fonts/Oswald/Oswald-Bold.ttf", None, False)
    if cls == "grotesk":
        return "assets/fonts/Geist/Geist-Variable.ttf", WEIGHT_VAR[weight], False
    if cls == "rounded-sans":
        return "assets/fonts/Rubik/Rubik[wght].ttf", "Bold" if weight in ("bold", "black") else "Medium", False
    if cls == "display-wide":
        return ("assets/fonts/DelaGothicOne/DelaGothicOne-Regular.ttf", None, False) if weight == "black" else \
               ("assets/fonts/Unbounded/Unbounded[wght].ttf", "Bold", False)
    if cls == "mono":
        return "assets/fonts/JetBrainsMono/JetBrainsMono[wght].ttf", {"black": "ExtraBold"}.get(weight, WEIGHT_VAR[weight]), False
    if cls == "serif":
        return "assets/fonts/PlayfairDisplay/PlayfairDisplay-Italic[wght].ttf", None, True
    return None


def font_patch(prefix, font, with_capcut):
    """-> (patch, closest_we_ship). Kit font first (the creator's own; allowed from inspo too, FM 35), else the OFL look-alike."""
    if not font or "class" not in font or "weight" not in font:
        raise Refuse("fields do not carry the type's look class and weight")
    kf = kit_font(font["weight"])
    if kf:
        patch, closest, var = {f"{prefix}.font": kf, f"{prefix}.variation": None}, False, None
    else:
        m = ofl_font(font["class"], font["weight"])
        if m is None:
            raise Refuse("note")
        f, var, closest = m
        patch = {f"{prefix}.font": f, f"{prefix}.variation": var}
    if with_capcut and font["weight"] in ("regular", "medium"):
        title = "CapCutSansText-Regular" if font["weight"] == "regular" else "CapCutSansText-Medium"
        patch["fonts.capcut_kinds.caption"] = {"resource_id": "", "title": title, "category_id": "", "category_name": "",
                                               "source_platform": 0, "path": f"{CAPCUT_DIR}{title}.otf"}
    return patch, closest


def lab(hexs):
    r, g, b = (int(hexs[i:i + 2], 16) / 255 for i in (1, 3, 5))
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
    x = (lin[0] * 0.4124 + lin[1] * 0.3576 + lin[2] * 0.1805) / 0.95047
    y = lin[0] * 0.2126 + lin[1] * 0.7152 + lin[2] * 0.0722
    z = (lin[0] * 0.0193 + lin[1] * 0.1192 + lin[2] * 0.9505) / 1.08883
    f = [v ** (1 / 3) if v > 0.008856 else 7.787 * v + 16 / 116 for v in (x, y, z)]
    return 116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])


def kit_colour(anchor):
    """The creator's own kit colour nearest the class anchor, when within dE76 <= 20 (§4.5); never a colour read from a frame."""
    best = None
    for c in (jload(KIT / "kit.json", {}) or {}).get("colours", []):
        if isinstance(c, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", c):
            de = math.dist(lab(c.upper()), lab(anchor))
            if de <= 20 and (best is None or de < best[0]):
                best = (de, c.upper())
    return best[1] if best else None


def pacing_patch(base, ev_ids, src):
    past = [src[i] for i in ev_ids if i.startswith("p-")]
    usable = [s for s in past if s["measure"]["duration_s"] >= P.PATCHABLE["pacing"]["min_source_s"]]
    if not usable:
        raise Refuse("source under 15 s")
    meds = sorted(s["measure"]["shot_s"]["median"] for s in usable)
    durs = [s["measure"]["duration_s"] for s in usable]

    def pct(v, q):
        k = (len(v) - 1) * q
        lo, hi = math.floor(k), math.ceil(k)
        return v[lo] + (v[hi] - v[lo]) * (k - lo)

    if len(usable) == 1:
        avg, dur = [meds[0] * 0.8, meds[0] * 1.2], [durs[0] * 0.75, durs[0] * 1.25]
    else:
        avg, dur = [pct(meds, 0.25), pct(meds, 0.75)], [min(durs) * 0.9, max(durs) * 1.1]
    st = stylecfg.load(base)["pacing"]
    mx = max(s["measure"]["shot_s"]["p90"] for s in usable)
    mx = min(30.0, max(mx, avg[1], float(st.get("min_shot_s", 0.3))))
    clamp = lambda v, lo, hi: round(min(hi, max(lo, v)), 2)  # noqa: E731
    return {"pacing.avg_shot_s": [clamp(avg[0], 0.3, 30), clamp(avg[1], 0.3, 30)], "pacing.max_shot_s": clamp(mx, 0.3, 30),
            "pacing.duration_s": [clamp(dur[0], 3, 3600), clamp(dur[1], 3, 3600)]}


def derive(key, base, fields, ev_ids, src):
    """fields (the part-A subset the item rests on) -> (patch, text suffix, confidence cap). Raises Refuse(reason | 'note')."""
    cap = fields.get("captions") or {}
    if key == "caption-position":
        if "zone" not in cap:
            raise Refuse("fields do not carry captions.zone")
        r, c = (cap["zone"] - 1) // 3, (cap["zone"] - 1) % 3
        return {"text.caption.x": P.ZONE_X[c], "text.caption.y": P.ZONE_Y[r],
                "text.caption.align": ("left", "center", "right")[c]}, "", 1
    if key == "caption-size":
        if "size_class" not in cap:
            raise Refuse("fields do not carry captions.size_class")
        px = P.CAP_PX[cap["size_class"]]
        return {"text.caption.cap_px": px, "capcut.size.caption": round(P.CAPCUT_RATIO[base] * px, 3)}, "", 1
    if key == "caption-lines":
        if "lines_max" not in cap or "words_per_line" not in cap:
            raise Refuse("fields do not carry captions.lines_max and words_per_line")
        mx = min(8, cap["words_per_line"][1] * cap["lines_max"])
        return {"text.caption.max_lines": cap["lines_max"], "text.caption.max_words": mx,
                "text.caption.min_words": min(cap["words_per_line"][0], mx)}, "", 1
    if key == "caption-case":
        if cap.get("case") not in ("upper", "sentence"):
            raise Refuse("note")
        return {"text.caption.case": cap["case"]}, "", 1
    if key == "caption-font":
        patch, closest = font_patch("text.caption", fields.get("font"), True)
        return patch, " (closest we ship)" if closest else "", P.SERIF_CONFIDENCE_MAX if closest else 1
    if key == "caption-look":
        patch, suffix = {}, ""
        cc = cap.get("colour_class")
        if cc in ANCHOR:
            mine = kit_colour(ANCHOR[cc]) if cc == "yellow" else None
            patch["text.caption.color"] = mine or ANCHOR[cc]
            suffix = f" (your colour, {mine})" if mine else ""
        if "stroke" in cap:
            patch["text.caption.stroke_px"] = STROKE[cap["stroke"]]
        if "shadow" in cap:
            a, b, c = SHADOW[cap["shadow"]]
            patch |= {"text.caption.shadow_px": a, "text.caption.shadow_blur_px": b, "text.caption.shadow_alpha": c}
        if not patch:
            raise Refuse("note")
        return patch, suffix, 1
    if key == "hook-title":
        h = fields.get("hook") or {}
        patch = {}
        if "size_class" in h:
            patch["text.hook-title.cap_px"] = P.HOOK_CAP_PX[h["size_class"]]
        if "zone" in h:
            patch["text.hook-title.y"] = P.ZONE_Y[(h["zone"] - 1) // 3]
        if h.get("title_case") in ("upper", "sentence"):
            patch["text.hook-title.case"] = h["title_case"]
        closest = False
        if fields.get("font"):
            fp, closest = font_patch("text.hook-title", fields["font"], False)
            patch |= fp
        if not patch:
            raise Refuse("fields do not carry the hook title's size, zone, case or type")
        return patch, " (closest we ship)" if closest else "", P.SERIF_CONFIDENCE_MAX if closest else 1
    if key == "pacing":
        return pacing_patch(base, ev_ids, src), "", 1
    if key == "series":
        seen = fields.get("text_seen") or []
        phrase = next((t for t in seen if sum(t.lower() in [x.lower() for x in src[i]["learn"].get("text_seen", [])]
                                                   for i in ev_ids if i.startswith("p-")) >= 2), None)
        if not phrase:
            raise Refuse("note")
        if base == "talking-head":
            return {"series_phrase": phrase.lower(), "text.series-tag.content": phrase}, "", 1
        return {"text.series-title.content": phrase if "{day}" in phrase else f"{phrase} {{day}}"}, "", 1
    if key == "colour":
        return {"colour.grade": "match"}, "", 1
    raise Refuse("key not in PATCHABLE or NOTE_KEYS")


LOOKALIKE = str.maketrans("ΑΒΕΖΗΙΚΜΝΟΡΤΥΧαβεικνορτυχАВЕКМНОРСТХаеорсухіјѕԁһӏ",
                          "ABEZHIKMNOPTYXabeikvoptuxABEKMHOPCTXaeopcyxijsdhl")


def plain(s):
    """Text as a font name would be matched: NFKC (fullwidth -> ASCII), format characters (zero-width) dropped, Greek and Cyrillic
    look-alikes of Latin letters mapped to them, casefolded."""
    s = "".join(c for c in unicodedata.normalize("NFKC", s) if unicodedata.category(c) != "Cf")
    return s.translate(LOOKALIKE).casefold()


FONT_BAN = re.compile(r"\b(" + "|".join(re.escape(plain(n)) for n in sorted(P.FONT_NAMES_BANNED, key=len, reverse=True)) + r")\b")


band_ok = stylecfg.band_ok  # the assemblers wrap a 3rd line by the same bound (stylecfg.max_lines)


def get_path(d, path):
    for k in path.split("."):
        d = d.get(k) if isinstance(d, dict) else None
    return d


def synth(base, answer, plan, studied, partial):
    """-> (learned dict, refused {key: reason}). studied: id -> {kind, name, note, learn, measure, frames}."""
    e = errs("synth_answer", answer)
    e += [f"items/{i}/confidence: {x.get('confidence')} is not finite" for i, x in enumerate(answer.get("items", []) if isinstance(answer, dict) else [])
          if isinstance(x, dict) and isinstance(x.get("confidence"), float) and not math.isfinite(x["confidence"])]
    if e:
        raise SystemExit("learn --synth: the answer does not fit the schema, fix and answer again:\n- " + "\n- ".join(e[:10]))
    n = len(studied)
    refused, rules, notes, seen_keys = {}, [], [], set()

    def refuse(key, why):
        refused.setdefault(key, why)
        print(f"learn --synth: refused {key}: {why}", file=sys.stderr)

    def seen_str(k, note=False):
        return "From 1 video" if n == 1 else (f"{k} of {n}" if note else f"Seen in {k} of {n}")

    for it in answer["items"]:
        key = it["key"]
        if key in seen_keys:
            refuse(key, "duplicate key")
            continue
        if key not in P.PATCHABLE and key not in P.NOTE_KEYS:
            refuse(key, "key not in PATCHABLE or NOTE_KEYS")
            continue
        ids = list(dict.fromkeys(ev["id"] for ev in it["evidence"]))
        if any(i not in studied for i in ids):
            refuse(key, "evidence id is not a studied source")
            continue
        if FONT_BAN.search(plain(it["rule"])):
            refuse(key, "font name in rule text")
            continue
        kinds = {studied[i]["kind"] for i in ids}
        frm = "both" if len(kinds) == 2 else kinds.pop()
        spec = P.PATCHABLE.get(key, {})
        if spec.get("past_only") and frm != "past":
            refuse(key, "past-only key with inspo evidence")
            continue
        if len(ids) > it["seen_n"] or it["seen_n"] > n:
            refuse(key, f"seen {it['seen_n']} disagrees with its evidence ({len(ids)} sources) or the {n} studied")
            continue
        ev = [x for x in it["evidence"]]
        if key == "caption-look":  # a watermarked / branded inspo source teaches nothing about the look (§4.5)
            branded = {i for i in ids if studied[i]["kind"] == "inspo" and any(studied[i]["learn"]["identity"].values())}
            ev = [x for x in ev if x["id"] not in branded]
            if not ev:
                refuse(key, "inspo source with a watermark is excluded from caption-look")
                continue
            ids = list(dict.fromkeys(x["id"] for x in ev))
            kinds = {studied[i]["kind"] for i in ids}
            frm = "both" if len(kinds) == 2 else kinds.pop()
        seen_n = it["seen_n"]
        as_note = it["kind"] == "note" or key in P.NOTE_KEYS
        n_past = sum(1 for s in studied.values() if s["kind"] == "past")
        if not as_note and n_past >= 2 and seen_n * 2 < n:
            as_note = True  # a habit seen in under half of two or more past sources is a note (style-synth.v1)
        if not as_note and len({i for i in ids if i.startswith("p-")}) < spec.get("min_past_sources", 0):
            as_note = True
        patch = None
        if not as_note:
            try:
                patch, suffix, ccap = derive(key, base, it.get("fields") or {}, ids, studied)
            except Refuse as r:
                if str(r) != "note":
                    refuse(key, str(r))
                    continue
                as_note = True
        if as_note:
            seen_keys.add(key)
            notes.append({"key": key, "from": frm, "text": it["rule"], "seen": seen_str(seen_n, note=True)})
            continue
        if base not in spec["bases"]:
            continue  # a key of the other base (hook-title is talking-head only): not a refusal, the other synth carries it
        bad = [p for p in patch if p not in spec["paths"] or base not in spec.get("path_bases", {}).get(p, spec["bases"])
               or not Draft202012Validator(spec["paths"][p]).is_valid(patch[p])]
        if bad:
            refuse(key, f"value out of range or path not patchable: {', '.join(bad)}")
            continue
        if frm != "past" and any(fnmatch.fnmatchcase(p, b) for p in patch for b in P.INSPO_BANNED):
            refuse(key, "inspo rule patches a banned path")
            continue
        frames = []
        for x in ev:
            if "sheet" in x and len(frames) < 3:
                t = cite_t(studied[x["id"]]["frames"], x["sheet"], x["tile"])
                if t is None:
                    frames = None
                    break
                frames.append({"id": x["id"], "t": t})
        if frames is None:
            refuse(key, "cited frame outside the source's sampled range")
            continue
        conf = min(it["confidence"], ccap, P.ONE_SOURCE_CONFIDENCE_MAX if n == 1 else 1)
        seen_keys.add(key)
        rules.append({"key": key, "name": NAMES[key], "from": frm, "seen": seen_str(seen_n), "rule": (it["rule"] + suffix)[:200],
                      "confidence": round(conf, 2), "frames": frames, "patch": patch, "grade": bool(spec.get("grade"))})

    # zone x lines x size together must stay in the safe band (lane 0: 3 lines at the lowest zone fit only up to 39.4 / 36.6 px)
    eff = stylecfg.load(base, fmt="vertical")
    for prefix, order in (("text.caption", ("caption-lines", "caption-size", "caption-position")), ("text.hook-title", ("hook-title",))):
        while True:
            sp = dict(get_path(eff, prefix) or {})
            for r in rules:
                sp |= {p.rsplit(".", 1)[1]: v for p, v in r["patch"].items() if p.rsplit(".", 1)[0] == prefix}
            if not sp or "cap_px" not in sp or band_ok(sp, sp.get("max_lines", 1)):
                break
            victim = next((r for k in order for r in rules if r["key"] == k), None)
            if victim is None:
                break
            rules.remove(victim)
            refuse(victim["key"], f"{sp.get('max_lines', 1)} lines at {sp['cap_px']} px with y {sp['y']} leave the safe area")

    for k, why in (("watermark", "has a watermark or logo; ignored"), ):
        branded = [i for i, s in studied.items() if s["kind"] == "inspo" and any(s["learn"]["identity"].values())]
        if branded and k not in seen_keys:
            notes.append({"key": k, "from": "inspo", "text": f"A video from a creator you like {why}.",
                          "seen": seen_str(len(branded), note=True)})
    shorts = [i for i, s in studied.items() if s["measure"]["duration_s"] < P.PATCHABLE["pacing"]["min_source_s"]]
    if shorts and "short-clip" not in seen_keys:
        kinds = {studied[i]["kind"] for i in shorts}
        notes.append({"key": "short-clip", "from": "both" if len(kinds) == 2 else kinds.pop(),
                      "text": "Short clip: captions and look only, no pacing from it.", "seen": seen_str(len(shorts), note=True)})

    for r in rules:  # cited frames -> single jpgs under LEARN/<id>/frames (the only frames the page serves)
        out = []
        for f in r["frames"]:
            s = studied[f["id"]]
            cut_frame(M.proxy_of(sdir(f["id"]), f["id"]), f["t"], LEARN / frame_rel(f["id"], f["t"]))
            label = ("Your post: " if s["kind"] == "past" else "Creator you like: ") + s["name"]
            out.append({"src": label[:80], "t": f["t"], "file": frame_rel(f["id"], f["t"])})
        r["frames"] = out
    learned = {"base": base, "made_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "prompt": "style-synth-v1",
               "partial": partial, "sources": [{"id": i, "kind": s["kind"], "name": s["name"]} for i, s in studied.items()],
               "rules": rules, "notes": notes}
    e = errs("learned", learned)
    if e:
        raise SystemExit("learn --synth: learned.json would not fit its schema (a bug):\n- " + "\n- ".join(e[:10]))
    return learned, refused


def synth_prompt(base, studied):
    pr = load_prompt("style-synth.v1")
    sources = "\n".join(json.dumps({"id": i, "kind": s["kind"], "note": s["note"]}, ensure_ascii=False) for i, s in studied.items())
    ans = []
    for i, s in studied.items():
        a = {k: v for k, v in s["learn"].items() if k not in ("prompt", "model", "tokens", "elapsed_s")}
        m = s["measure"]
        hook = {k: v for k, v in m["hook"].items() if not (k == "first_words" and s["kind"] == "inspo")}
        if s["kind"] == "inspo":
            a["text_seen"] = []
        facts = {"duration_s": m["duration_s"], "sheets": math.ceil(len(m["frames"]) / PER_SHEET), "shot_s": m["shot_s"],
                 "hook": hook, "speech_pct": m["speech_pct"], "music_likely": m["music_likely"]}
        ans.append(json.dumps({"id": i, "kind": s["kind"], "answer": a, "measure": facts}, ensure_ascii=False))
    keys = [k for k, v in P.PATCHABLE.items() if base in v["bases"]]
    return {"system": pr["system"], "user": pr["user"].format(
        base=base, base_keys=f"rules: {', '.join(keys)}; notes: {', '.join(P.NOTE_KEYS)}", sources=sources,
        answers="\n".join(ans), schema=json.dumps(inline("synth_answer"), ensure_ascii=False))}


def studied_now(plan, run):
    out = {}
    for it in plan["items"]:
        d = sdir(it["id"])
        lf, m = jload(d / "learn.json"), jload(d / "measure.json")
        if (run["clips"].get(it["id"]) == "done") and lf and m and not errs("learn_file", lf):
            out[it["id"]] = {"kind": it["kind"], "name": it["name"], "note": it["note"], "learn": lf, "measure": m,
                             "frames": it["frames"]}
    return out


def the_run(plan):
    """The plan's run by id (live or not), or None."""
    return progress.Run.open(LEARN, "learn", plan.get("run"), lease_s=LEASE_S)


def clear_pending():
    p = CONFIG / "config.json"
    d = jload(p, {})
    if isinstance(d, dict) and "style_pending" in d:
        d.pop("style_pending")
        jdump(p, d)


# ---------------------------------------------------------------- commands

def cmd_begin(a):
    items = board(a.kind)
    if a.limit:
        items = items[:a.limit]
    if not items:
        sys.exit("learn --begin: no videos on the board yet: add one to My past posts or Creators I like in Your stuff")
    for i in items:
        i["duration_s"] = ingest.probe(i["file"])["duration"]
    keep, dropped = budgets(items)
    live = progress.Run.resume(LEARN, "learn", lease_s=LEASE_S)
    if live is not None and live.left() and not a.force:
        sys.exit(f"learn --begin: a run is live ({len(live.left())} of {len(live.d['clips'])} sources still open, lease until "
                 f"{time.strftime('%H:%M:%S', time.localtime(live.d['lease_until']))}); finish it (--prep / --record, then --synth), "
                 f"or start over with --begin --force (studied sources are reused)")
    if live is not None:
        live.end()  # superseded: never two live learn runs (failure-modes/clips.md 68)
    run = progress.Run(LEARN, "learn", [i["id"] for i in keep], lease_s=LEASE_S, renew=False)
    plan = {"run": run.d["run"], "items": [{k: v for k, v in i.items() if k != "_pos"} for i in keep], "not_studied": dropped}
    jdump(plan_file(), plan)
    for i in keep:
        if is_done(i):
            run.set(i["id"], "done")
    first = min(FIRST_SYNTH, len(keep))
    out = {"run": run.d["run"], "first_synth_after": first, "not_studied_this_time": dropped,
           "frames_total": sum(len(i["frames"]) for i in keep), "frame_budget": BUDGET,
           "sources": [{"id": i["id"], "kind": i["kind"], "duration_s": i["duration_s"], "frames": len(i["frames"]),
                        "sheets": math.ceil(len(i["frames"]) / PER_SHEET), "state": run.get(i["id"]),
                        **({"long_video_minutes": round(i["duration_s"] * 0.15 / 60)} if i["duration_s"] > 600 else {})}
                       for i in keep]}
    if not any(i["kind"] == "past" for i in keep):
        out["note"] = "From other creators alone I learn how captions and hooks look, not your pace: pacing comes from your own posts."
    print(json.dumps(out, indent=1))


def renew(run_id, stop):
    """Push the run's lease forward every LEASE_S / 4 until stop is set (stop None: once). Re-reads the run file each time and
    changes only lease_until, so a --record from the session in between keeps its state."""
    while True:
        r = progress.Run.open(LEARN, "learn", run_id)
        if r is not None and r.d.get("ended") is None:
            r.d["lease_until"] = time.time() + LEASE_S
            tmp = r.path.with_name(f"learn.{os.getpid()}.renew.tmp")
            tmp.write_text(json.dumps(r.d))
            tmp.replace(r.path)
        if stop is None or stop.wait(max(0.2, LEASE_S / 4)):
            return


def cmd_prep(a):
    plan = the_plan()
    it = item_of(plan, a.prep)
    run = the_run(plan)
    if run is None or not run.live():
        sys.exit(f"learn --prep: {NO_RUN}")
    if run.get(it["id"]) == "queued":
        run.set(it["id"], "working")
    stop = threading.Event()
    threading.Thread(target=renew, args=(plan["run"], stop), daemon=True).start()
    try:
        m, sheets = prep(it)
    finally:
        stop.set()
        renew(plan["run"], None)
    jdump(sdir(it["id"]) / ".prep.json", {"t": time.time()})
    print(json.dumps(learn_prompt(it, m, sheets), ensure_ascii=False))


def cmd_record(a):
    sid, path = a.record
    plan = the_plan()
    it = item_of(plan, sid)
    run = the_run(plan)
    if run is None or not run.live() or run.get(sid) not in progress.OPEN:
        print(f"learn --record {sid}: {NO_RUN}" if run is None or not run.live()
              else f"learn --record: {sid} is {run.get(sid)} in this run, not open; --begin again to re-study it", file=sys.stderr)
        return 2
    renew(plan["run"], None)  # every call keeps the run open, as before
    m = jload(sdir(sid) / "measure.json")
    if not m or m.get("frames") != it["frames"]:
        print(f"learn --record: {sid} is not prepared for this plan; run --prep {sid} first", file=sys.stderr)
        return 2
    ans, perr = load_answer(path)
    if perr or not isinstance(ans, dict):
        e = [perr or "answer is not a JSON object"]
    else:
        e = errs("answer_past" if sid.startswith("p-") else "answer_inspo", ans)
        for k, c in cites(ans):
            if "sheet" in c and "tile" in c and cite_t(it["frames"], c["sheet"], c["tile"]) is None:
                e.append(f"{k}/frames: sheet {c['sheet']} tile {c['tile']} is past the {len(it['frames'])} sampled frames")
    if not e:
        t0 = (jload(sdir(sid) / ".prep.json") or {}).get("t", time.time())
        lf = ans | {"prompt": "style-learn-v1", "model": a.model, "tokens": 0, "elapsed_s": round(max(0, time.time() - t0), 1)}
        e = errs("learn_file", lf)
    if e:
        run.set(sid, "failed" if run.get(sid) == "second_look" else "second_look")
        print("learn --record: invalid, fix and record again:\n- " + "\n- ".join(e[:10]), file=sys.stderr)
        return 1
    jdump(sdir(sid) / "learn.json", lf)
    run.set(sid, "done")
    done = sum(1 for s in run.d["clips"].values() if s == "done")
    total = len(run.d["clips"])
    hint = " -> run --synth now (final)" if not run.left() else " -> run --synth now (first rules)" if done == min(FIRST_SYNTH, total) else ""
    print(f"learn --record: {sid} ok ({done} of {total} done){hint}")
    return 0


def cmd_synth(a):
    plan = the_plan()
    run = the_run(plan)
    if run is None:
        sys.exit("learn --synth: no run for this plan; start one with --begin")
    rf = run.d
    studied = studied_now(plan, rf)
    if not studied:
        sys.exit("learn --synth: no source studied yet; --record at least one")
    if a.base not in P.BASES:
        sys.exit(f"learn --synth: --base must be one of {', '.join(P.BASES)}")
    if not a.answer:
        print(json.dumps(synth_prompt(a.base, studied), ensure_ascii=False))
        return 0
    partial = any(s in progress.OPEN for s in rf["clips"].values())
    ans, perr = load_answer(a.answer)
    if perr:
        sys.exit(f"learn --synth: {perr}; fix and answer again (learned.json left as it was)")
    learned, refused = synth(a.base, ans if isinstance(ans, dict) else {}, plan, studied, partial)
    jdump(STYLES / a.base / "learned.json", learned)
    jdump(LEARN / f"log/synth-{a.base}.json", {"partial": partial, "rules": [r["key"] for r in learned["rules"]],
                                               "notes": [x["key"] for x in learned["notes"]], "refused": refused})
    clear_pending()
    if not partial and run.live():
        run.end()
    left = sum(1 for s in rf["clips"].values() if s in progress.OPEN)
    print(f"learn --synth {a.base}: {len(learned['rules'])} rules, {len(learned['notes'])} notes, {len(refused)} refused"
          + (f"; first rules from {len(studied)} videos, still studying {left} more" if partial else ""))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--begin", action="store_true")
    g.add_argument("--prep", metavar="ID")
    g.add_argument("--record", nargs=2, metavar=("ID", "ANSWER_JSON"))
    g.add_argument("--synth", action="store_true")
    ap.add_argument("--kind", choices=("past", "inspo"))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--base", default="talking-head")
    ap.add_argument("--answer")
    ap.add_argument("--model", default="in-session")
    ap.add_argument("--force", action="store_true", help="--begin: replace a live run")
    a = ap.parse_args()
    if a.begin:
        cmd_begin(a)
    elif a.prep:
        cmd_prep(a)
    elif a.record:
        sys.exit(cmd_record(a))
    else:
        sys.exit(cmd_synth(a))


if __name__ == "__main__":
    main()
