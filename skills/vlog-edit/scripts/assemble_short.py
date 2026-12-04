"""Short form (9:16, VO-led): edit/beats.json (LLM, by id only — prompts/beat-plan.v2.md) -> edit/edl.json + edit/pacing.json.

  assemble_short.py <job-dir> [--beats edit/beats.json] [--style <name>]   (default: short_style in config.json)

Everything with a time is code: the VO runs end to end (beat_gap_s between beats), raw beats are clamped to their
usable window and the style's raw_s, a shot with noun_word_idx cuts lead_s before that word, other cuts are spread
evenly, everything snaps to the 30 fps grid; captions, lockup, SFX and meme times come from word timings. Camera audio
is muted under VO (style audio.camera_under_vo_db null) and plays at full level on raw beats.

Reads: audio/vo/<vo>.mp3 + transcript/<vo>.json (transcribe.sh --vo), input/manifest.json (clip -> src; a clip missing
from it falls back to proxy/<clip>.mp4 with a flag — the Sony C53xx have no originals),
log/{claude_frames,claude,gemini}/<clip>.json usable[] windows (usable_idx) or log/beats/*.json clips[clip].tags[]
(tag_idx — the hand-tagged moments; a clip's tags live in exactly one file), input/stills/<still_id>.*, input/sfx/<name>.* or
assets/sfx/<name>.*, styles/<style>/style.json.

Caption chunking failure modes, enumerated before the code:
C1  Overlong single word (wider than max_line_px on its own): cannot be wrapped. [G] kept alone on its line and the whole
    block shrinks (render.fit_cap, 3 % steps) until that word fits max_line_px; the EDL item and the render use the same fit and
    the CapCut size scales by the same ratio; render flags the shrink. Learned hooks reach 128 px ("EVERYTHING" in DelaGothicOne
    fits 800 px only up to ~65 px). Failure modes: C1a the render and the EDL disagree on the cap (both call fit_cap); C1b a
    multi-word line wider than max_line_px is wrap's job (unchanged: 0.94 W only); C1c no max_line_px on the kind = no change;
    C1d a line that fits is byte-identical to before; C1e an 8 px floor still too wide: the render flag says so.
C2  Punctuation-only tokens (WhisperX emits "-" or "..." as words): would become an empty caption. [G] dropped from
    caption text; their timing is ignored.
C3  Chunk crossing a beat: a caption spanning two VO files would sit over a raw beat or a gap. [G] chunks are built per
    VO beat and the last chunk ends at that beat's VO end.
C4  Zero-length or untimed WhisperX words (numbers like "4" often come back with no start/end, or end <= start).
    [G] untimed words take the previous word's end (or the next word's start), zero-length ones get one frame; a
    caption never starts before the previous one.
C5  Chunk too long for max_lines (2 when unset) at max_line_px: [G] split again at the word boundary that balances it. A 3rd
    line only while the block stays in the safe band (stylecfg.max_lines, learn.py's bound): past it, 2 lines as before.
C7  Chunk ending on a function word ("DOWN A" / "MOUNTAIN"): reads broken. [G] trailing a/an/the/to/of/in/on/at/and/
    or/my/your moves to the next chunk of the same phrase (fixture 2026-10-01).
C6  Single-word phrase (after a comma) under min_words: [G] merged into the previous chunk, or the next one when the
    previous is full.
C6b Both neighbours full ("Like," before a max_words chunk): [G] pooled with the shorter neighbour and split evenly, so
    both halves keep min_words..max_words (a trailing function word moves to the second half, C7).
"""

import argparse
import itertools
import json
import math
import re
import subprocess
import sys
from pathlib import Path

import jsonschema
from PIL import Image, ImageFilter, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parent))
import captionfix
import render
import stylecfg
import userenv

SKILL = Path(__file__).resolve().parent.parent
REPO = userenv.REPO
FPS = 30
PUNCT_ONLY = re.compile(r"^\W+$")
BREAK = re.compile(r"[,.!?:;]$")
FUNCTION = {"a", "an", "the", "to", "of", "in", "on", "at", "and", "or", "my", "your", "with", "for"}


def fr(t):
    return math.floor(t * FPS + 0.5 + 1e-9)


def dur_of(p):
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)], capture_output=True, text=True, check=True
    )
    return float(r.stdout)


def find(base, stem, exts):
    for d in base:
        for e in exts:
            p = d / f"{stem}.{e}"
            if p.is_file():
                return p.resolve()
    return None


def lufs(path, a=None, b=None, peak=False):
    """Integrated LUFS of [a, b]; with peak=True also its true peak in dBTP."""
    cmd = ["ffmpeg", "-v", "info", "-nostats"] + (["-ss", f"{a:.3f}", "-t", f"{b - a:.3f}"] if a is not None else [])
    r = subprocess.run(
        cmd + ["-i", str(path), "-map", "0:a:0", "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True, check=False
    )
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)
    i = float(m[-1]) if m else -70.0
    if not peak:
        return i
    pk = re.findall(r"Peak:\s+(-?[\d.]+|-inf) dBFS", r.stderr)
    return i, float(pk[-1]) if pk and pk[-1] != "-inf" else -70.0


def limited_raw(src, a, b, target, out, ceil):
    """A raw window the peak-safe gain cap leaves >= 0.5 dB short (one hot transient over a quiet scream): write it
    pre-limited (at ceil, the raw peak ceiling below; 4x oversampled) with the gain that brings it to the planned loudness. Render and the
    CapCut draft both play this file (as an SFX-track clip; the video segment is muted), so one EDL still drives both.
    Returns (gain_db into the limiter, limiter peak reduction dB, loudness reached)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    _, pk = lufs(src, a, b, peak=True)

    def chain(e):
        return f"volume={e:.2f}dB,aresample=192000,alimiter=limit={10 ** (ceil / 20):.5f}:attack=1:release=50:level=0,aresample=48000"

    e = target - lufs(src, a, b)
    for _ in range(10):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{a:.4f}", "-t", f"{b - a:.4f}", "-i", str(src), "-af", chain(e),
                        "-ac", "2", "-c:a", "pcm_s16le", str(out)], check=True)
        got = lufs(out)
        if abs(got - target) < 0.2:
            break
        e += target - got
    return e, max(0.0, pk + e - ceil), got


def fit_still(sp, W, H, out_dir):
    """Meme cutaway (2026-10-01): the whole image at full width (or full height if it is taller than the canvas)
    over a blurred fill of itself. Baked into one canvas-size PNG so render and CapCut show the same
    frame from one EDL src. Written to the job's work/fit/ (generated, never into input/); rebuilt when the source is newer."""
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{sp.stem}.png"
    if out.is_file() and out.stat().st_mtime >= sp.stat().st_mtime:
        return out
    im = ImageOps.exif_transpose(Image.open(sp)).convert("RGB")
    bg = ImageOps.fit(im, (W, H)).filter(ImageFilter.GaussianBlur(40))
    fg = im.resize((W, round(im.height * W / im.width)), Image.LANCZOS)
    if fg.height > H:
        fg = ImageOps.contain(im, (W, H), Image.LANCZOS)
    bg.paste(fg, ((W - fg.width) // 2, (H - fg.height) // 2))
    bg.save(out)
    return out


def usable(s, tags, logs):
    """Window by index, never seconds: tag_idx -> log/beats/*.json clips[clip].tags[i] (hand-tagged moments, tight);
    usable_idx -> the shot log's usable[i] (wide, often 30-80 s)."""
    clip = s["clip"]
    if "tag_idx" in s:
        u, key = tags.get(clip, []), "tag_idx"
    else:
        lp = find(logs, clip, ["json"])
        if lp is None:
            sys.exit(f"no shot log for {clip} in {[str(p) for p in logs]}")
        u, key = json.loads(lp.read_text())["usable"], "usable_idx"
    idx = s[key]
    if not 0 <= idx < len(u):
        sys.exit(f"{clip} {key} {idx} out of range (0..{len(u) - 1})")
    return u[idx]["in"], u[idx]["out"]


def rx(shot, where, reframe):
    """subject: left/center/right from the style, or a number in [-1, 1] (reframe_x itself)."""
    v = shot.get("subject", "center")
    if isinstance(v, (int, float)) and not isinstance(v, bool) and -1 <= v <= 1:
        return float(v)
    if isinstance(v, str) and v in reframe:
        return reframe[v]
    sys.exit(f"{where}: subject {v!r} is not one of {list(reframe)} or a number in [-1, 1]")


def fitv(shot, where):
    """fit: true (whole frame) or a number k >= 1 (whole frame scaled k×, sides cropped around subject)."""
    v = shot.get("fit")
    if v in (None, False):
        return {}
    if v is True or (isinstance(v, (int, float)) and v >= 1):
        return {"fit": True if v is True or v == 1 else float(v)}
    sys.exit(f"{where}: fit {v!r} must be true or a number >= 1")


def speedv(shot, where):
    """speed k in [1, 4]: the slot plays slot × k of source (video only; camera audio is muted under VO)."""
    v = shot.get("speed", 1)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 1 <= v <= 4:
        sys.exit(f"{where}: speed {v!r} must be a number in [1, 4]")
    return float(v)


def vo_words(tj):
    """C2/C4: timed words of a WhisperX json, punctuation-only tokens dropped, gaps in timing filled."""
    raw = json.loads(tj.read_text()).get("word_segments", [])
    ws = [{"w": w["word"].strip(), "start": w.get("start"), "end": w.get("end")} for w in raw if not PUNCT_ONLY.match(w["word"].strip())]
    for i, w in enumerate(ws):
        if w["start"] is None:
            prev = ws[i - 1]["end"] if i else None
            nxt = next((x["start"] for x in ws[i + 1 :] if x["start"] is not None), None)
            w["start"] = prev if prev is not None else nxt
        if w["end"] is None or w["end"] <= w["start"]:
            w["end"] = w["start"] + 1 / FPS
    return ws


def caption_text(w, spec=None):
    """One spoken word as captioned: edge punctuation off; style text.caption.case "upper" (the default) or "sentence" (the
    transcript's own casing, so a sentence start keeps its capital)."""
    w = re.sub(r"^[\"'(]+|[,.;:\"')]+$", "", w)
    return w if (spec or {}).get("case", "upper") == "sentence" else w.upper()


def series_name(name, spec):
    """The lockup's series name in the style's case: upper (the default) or sentence. Sentence case only rewrites a name
    typed in all caps ("TEST RUN" -> "Test run"); a name with its own casing stays as typed ("Trail Notes")."""
    if spec.get("case", "upper") == "upper":
        return name.upper()
    return name[:1] + name[1:].lower() if name.isupper() else name


def chunk(words, spec, measure):
    """Words of one beat -> caption chunks (lists of word dicts). C1/C5/C6."""
    lo, hi = spec["min_words"], spec["max_words"]
    phrases, cur = [], []
    for w in words:
        cur.append(w)
        if BREAK.search(w.get("w0", w["w"])):  # breaks from the spoken word, so a caption fix never moves a caption
            phrases.append(cur)
            cur = []
    if cur:
        phrases.append(cur)
    chunks = []
    for p in phrases:
        k = math.ceil(len(p) / hi)
        size = math.ceil(len(p) / k)
        parts = [p[i : i + size] for i in range(0, len(p), size)]
        for i in range(len(parts) - 1):
            while len(parts[i]) > 1 and parts[i][-1].get("w0", parts[i][-1]["w"]).lower() in FUNCTION:
                parts[i + 1].insert(0, parts[i].pop())
        chunks += parts
    out, i = list(chunks), 0
    while i < len(out):
        c, prev, nxt = out[i], out[i - 1] if i else None, out[i + 1] if i + 1 < len(out) else None
        if len(c) >= lo or (prev is None and nxt is None):
            i += 1
        elif prev is not None and len(prev) + len(c) <= hi:
            out[i - 1 : i + 1] = [prev + c]
        elif nxt is not None and len(c) + len(nxt) <= hi:
            out[i : i + 2] = [c + nxt]
            i += 1
        else:  # both neighbours full: pool with the shorter one and split evenly (C6b)
            a = i - 1 if nxt is None or (prev is not None and len(prev) <= len(nxt)) else i
            m = out[a] + out[a + 1]
            h = (len(m) + 1) // 2
            while h > lo and m[h - 1].get("w0", m[h - 1]["w"]).lower() in FUNCTION:
                h -= 1
            if len(m) - h >= lo:
                out[a : a + 2] = [m[:h], m[h:]]
            i = a + 2
    final = []
    for c in out:
        stack = [c]
        while stack:
            c = stack.pop(0)
            # split on the spoken words (fixes never split or retime a caption); a fix too long for its caption keeps
            # it whole: render's fit_cap shrinks it and the caller flags "(too long after fix)"
            spoken = wrap([caption_text(w.get("w0", w["w"]), spec) for w in c], spec, measure)
            if ("(overflow)" not in spoken and len(spoken) <= spec.get("max_lines", 2)) or len(c) == 1:  # the marker is not a line
                lines = wrap([caption_text(w["w"], spec) for w in c], spec, measure)
                if len(lines) > spec.get("max_lines", 2) and len(spoken) <= spec.get("max_lines", 2):
                    lines = [ln for ln in lines if ln != "(overflow)"] + ["(too long after fix)"]
                final.append((c, lines))
            else:
                m = len(c) // 2
                stack[:0] = [c[:m], c[m:]]
    return final


def wrap(tokens, spec, measure):
    """Fewest lines, up to max_lines (2 when unset; 1 still tries 2 so chunk splits), balanced by width (widest - narrowest),
    that keep each line under max_line_px; none fits: the best split at the most lines + "(overflow)"."""
    tokens = [t for t in tokens if t]
    if measure(" ".join(tokens)) <= spec["max_line_px"] or len(tokens) == 1:
        return [" ".join(tokens)]
    for n in range(2, min(max(2, spec.get("max_lines", 2)), len(tokens)) + 1):
        best = None
        for cut in itertools.combinations(range(1, len(tokens)), n - 1):
            lines = [" ".join(tokens[a:b]) for a, b in zip((0, *cut), (*cut, len(tokens)))]
            ws = [measure(ln) for ln in lines]
            cost = (max(ws) > spec["max_line_px"], max(ws) - min(ws))
            if best is None or cost < best[0]:
                best = (cost, lines)
        if not best[0][0]:
            return best[1]
    return best[1] + ["(overflow)"]


def text_item(kind, i, content, t, dur, spec, style, cap_measure):
    """EDL x/y = centre of the text block (both deliverables). Style x for left/right-aligned kinds is the anchor edge."""
    lines = content.split("\n")
    cap = render.fit_cap(spec, lines)
    font = render.short_font(spec, cap)
    bw = max(render.line_width(line, font, cap) for line in lines)
    half = bw / render.W
    x = spec["x"] + {"left": half, "right": -half}.get(spec["align"], 0.0)
    x = round(x, 4)
    it = {
        "id": f"{kind}-{i:02d}",
        "kind": kind,
        "content": content,
        "t": t,
        "dur": dur,
        "color": spec["color"],
        "size": style["capcut"]["size"][kind] if cap >= render.fit_cap(spec, lines, words=False)
        else round(style["capcut"]["size"][kind] * cap / render.fit_cap(spec, lines, words=False), 3),  # C1 shrink, same ratio
        "x": x,
        "y": spec["y"],
        "align": spec["align"],
    }
    if spec.get("anim_in"):
        it["anim_in"] = spec["anim_in"]
    return it


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("job", type=Path)
    ap.add_argument("--beats", type=Path)
    ap.add_argument("--style")
    a = ap.parse_args()
    a.style = userenv.short_style(a.style)
    job = a.job.resolve()
    beats = json.loads((a.beats or job / "edit/beats.json").read_text())
    style = stylecfg.load(a.style, job, fmt=stylecfg.format_of(job))  # base (+ its layout for the format) + user layer + job
    W, H = style["canvas"]["frame"]
    render.W, render.H = W, H
    P, A = style["pacing"], style["audio"]
    manifest = {c["clip"]: c for c in json.loads((job / "input/manifest.json").read_text())["clips"]}
    logs = [job / "log" / b for b in ("claude_frames", "claude", "gemini")]
    flags, violations = [], []

    tags = {}
    for tf in sorted((job / "log/beats").glob("*.json")):
        for c, v in json.loads(tf.read_text()).get("clips", {}).items():
            if c in tags:
                sys.exit(f"{c} has beat tags in two files under log/beats; tag_idx would be ambiguous")
            tags[c] = v.get("tags", [])

    def src_of(clip):
        if clip in manifest:
            return manifest[clip]["src"]
        px = job / "proxy" / f"{clip}.mp4"
        if not px.is_file():
            sys.exit(f"clip {clip} not in input/manifest.json and no proxy/{clip}.mp4")
        msg = f"{clip}: not in the manifest (originals gone); cut from proxy/{clip}.mp4 — low-res in render AND draft"
        if msg not in flags:
            flags.append(msg)
        return str(px.resolve())

    cam_vol = 0.0 if A["camera_under_vo_db"] is None else 10 ** (A["camera_under_vo_db"] / 20)
    segs, vo, caps, beat_info, words_tl, raw_pending, raw_audio = [], [], [], {}, {}, [], {}
    cur = 0
    gap_f = fr(P["beat_gap_s"])
    # beat ids are script labels: 8, then an inserted "8b" (raw, no VO) sorts after 8 and before 9; vo-NN keep their numbers
    bad = [b.get("beat") for b in beats["beats"] if not re.match(r"\d+", str(b.get("beat", "")))]
    if bad:
        sys.exit(f"beat labels must start with the script beat number (8, \"8b\"): {bad}")
    blist = sorted(beats["beats"], key=lambda b: (int(re.match(r"\d+", str(b["beat"])).group()), str(b["beat"])))
    cap_spec = dict(style["text"]["caption"])
    cap_spec["max_lines"] = stylecfg.max_lines(cap_spec, stylecfg.format_of(job))
    cap_font = render.short_font(cap_spec, cap_spec["cap_px"])

    def measure(s):
        return render.line_width(s, cap_font, cap_spec["cap_px"])

    lock_beats = {style["lockup"]["beat"], blist[-1]["beat"] if style["lockup"].get("return_beat") == "last" else style["lockup"].get("return_beat")}
    series = re.findall(r"[a-z]+", style["text"]["series-title"]["content"].lower())

    def fixed(key, ws):
        """The transcript's words with the creator's caption fixes (edit/captions_fix.json): text only."""
        fx, fl = captionfix.load(job, key, len(ws))
        flags.extend(f for f in fl if f not in flags)
        return captionfix.apply(ws, fx)

    def add_caps(n, ws, wt, t0, end_f):
        """Captions for one beat's words. Lockup beats (2026-10-01): the series name is never captioned while the
        lockup shows it; its words are dropped and the caption before them holds (Day 3 holds 'THIS IS DAY THREE OF
        DOING')."""
        keep = list(range(len(ws)))
        if n in lock_beats:
            norm = [re.sub(r"[^a-z]", "", w.get("w0", w["w"]).lower()) for w in ws]
            for i in range(len(ws) - len(series) + 1):
                if norm[i : i + len(series)] == series:
                    keep = [k for k in keep if not i <= k < i + len(series)]
                    if i:
                        pw = ws[i - 1]
                        ws = ws[:i - 1] + [dict(pw, w=pw["w"].rstrip(",") + ".", **({"w0": pw["w0"].rstrip(",") + "."} if "w0" in pw else {}))] + ws[i:]
                    break
        cw, ct = [ws[k] for k in keep], [wt[k] for k in keep]
        mine = []
        for c, lines in chunk(cw, cap_spec, measure):
            if not any(lines):  # every word blanked by caption fixes: no empty caption, the one before holds (as C2)
                flags.append(f"beat {n}: a caption emptied by caption fixes was dropped")
                continue
            i0 = cw.index(c[0])
            if "(too long after fix)" in lines:
                lines.remove("(too long after fix)")
                flags.append(f"beat {n} caption '{' '.join(lines)}' is too long after your fix; shorten it")
            if "(overflow)" in lines:
                lines.remove("(overflow)")
                flags.append(f"beat {n} caption '{' '.join(lines)}' wider than max_line_px (C1)")
            mine.append({"beat": n, "f": max(fr(ct[i0][0]), t0), "lines": lines})
        for i, c in enumerate(mine):
            c["end"] = max(mine[i + 1]["f"] if i + 1 < len(mine) else end_f, c["f"] + 1)
        caps.extend(mine)

    for bi, b in enumerate(blist):
        n = b["beat"]
        if b.get("raw"):
            if "speed" in b["raw"]:
                sys.exit(f"beat {n} raw: speed is not allowed on raw audio (put it on raw.picture)")
            clip, (u0, u1) = b["raw"]["clip"], usable(b["raw"], tags, logs)
            # a spoken raw plays its whole line (style pacing.raw_spoken_s); screams/laughs clamp to raw_s
            rs = P["raw_spoken_s"] if b["raw"].get("spoken") else P["raw_s"]
            L = max(rs[0], min(rs[1], u1 - u0))
            if u1 - u0 < rs[0]:
                flags.append(f"beat {n} raw window {u1 - u0:.2f}s < {rs[0]}s minimum; extended past the window")
            if u1 - u0 > rs[1] + 1e-6:
                flags.append(f"beat {n} raw window {u1 - u0:.2f}s cut to {rs[1]}s")
            nf = fr(L)
            clen = manifest.get(clip, {}).get("duration") or dur_of(src_of(clip))
            if u0 + nf / FPS > clen:
                flags.append(f"beat {n} raw runs past the end of {clip} ({clen:.2f}s); started earlier")
                u0 = max(0.0, clen - nf / FPS - 0.05)
            raw_pending.append(len(segs))
            sid = f"b{str(n).zfill(2)}-raw"
            raw_audio[sid] = (clip, src_of(clip), round(u0, 4), round(u0 + nf / FPS, 4))
            pic = b["raw"].get("picture")
            if pic is not None:
                # picture override (2026-10-01, 9b): the raw's AUDIO stays its own window; the VIDEO comes from
                # another window, muted, cut to the raw's length from the middle of that window (like a VO-beat shot)
                if not isinstance(pic, dict) or "clip" not in pic:
                    sys.exit(f"beat {n} raw picture must be {{clip, tag_idx|usable_idx, subject?, fit?}}: {pic!r}")
                p0, p1 = usable(pic, tags, logs)
                pk = speedv(pic, f"beat {n} raw picture")
                need = nf / FPS * pk
                plen = manifest.get(pic["clip"], {}).get("duration") or dur_of(src_of(pic["clip"]))
                ps = min(p0 + max(0.0, (p1 - p0 - need) / 2), max(0.0, plen - need - 0.05))
                if p1 - p0 < need - 1e-6:
                    flags.append(f"beat {n} raw picture {pic['clip']} window is {p1 - p0:.2f}s, raw needs {need:.2f}s; runs past it")
                vclip, vs, ve, vsrc = pic["clip"], round(ps, 4), round(ps + need, 4), src_of(pic["clip"])
                look = (rx(pic, f"beat {n} raw picture", style["reframe"]), fitv(pic, f"beat {n} raw picture"))
            else:
                vclip, vs, ve, vsrc = clip, round(u0, 4), round(u0 + nf / FPS, 4), src_of(clip)
                look = (rx(b["raw"], f"beat {n} raw", style["reframe"]), fitv(b["raw"], f"beat {n} raw"))
            segs.append(
                {
                    "id": sid,
                    "track": "main",
                    "src": vsrc,
                    "clip": vclip,
                    "start": vs,
                    "end": ve,
                    "t": cur / FPS,
                    "role": "raw",
                    "beat": n,
                    "volume": 1.0,
                    "reframe_x": look[0],
                }
                | ({"spoken": True} if b["raw"].get("spoken") else {})
                | look[1]
                | ({"speed": pk} if pic is not None and pk != 1 else {})
            )
            beat_info[n] = {"t0": cur, "f": nf, "cuts": [cur]}
            if b["raw"].get("spoken"):  # spoken raw beats are captioned from the clip transcript (2026-10-01)
                tj = job / "transcript" / f"{clip}.json"
                if not tj.is_file():
                    sys.exit(f"beat {n} raw is spoken but {tj} is missing (transcribe.sh)")
                # a word counts if it STARTS in the window; its end is clamped to the window (WhisperX stretches a
                # line's last word over the silence after it: 9b "eyes." 351.746-353.708 was dropped)
                we = u0 + nf / FPS
                rw = [w | {"end": min(w["end"], we)} for w in fixed(clip, vo_words(tj)) if u0 - 0.05 <= w["start"] < we]
                if not rw:
                    flags.append(f"beat {n} spoken raw: no transcript words in {u0:.2f}-{u0 + nf / FPS:.2f}s; uncaptioned")
                add_caps(n, rw, [(cur / FPS + w["start"] - u0, cur / FPS + w["end"] - u0) for w in rw], cur, cur + nf)
            cur += nf
            continue
        vp = (job / "audio/vo" / f"{b['vo']}.mp3").resolve()
        ws = fixed(b["vo"], vo_words(job / "transcript" / f"{b['vo']}.json"))
        fdur = dur_of(vp)
        src_in = max(0.0, ws[0]["start"] - P["vo_head_s"])
        vf = fr(min(fdur, ws[-1]["end"] + P["vo_tail_s"]) - src_in)
        t0 = cur
        vo.append(
            {
                "id": b["vo"],
                "t": t0 / FPS,
                "dur": vf / FPS,
                "vo_pending": False,
                "path": str(vp),
                "src_in": round(src_in, 4),
                "gain_db": A.get("vo_gain_db", 0),
                "beat": n,
            }
        )
        wt = [(t0 / FPS + w["start"] - src_in, t0 / FPS + w["end"] - src_in) for w in ws]
        words_tl[n] = wt
        span = vf + (gap_f if bi < len(blist) - 1 else 0)
        shots = b["shots"]
        cuts = [None] * len(shots)
        cuts[0] = t0
        for k, s in enumerate(shots[1:], 1):
            if s.get("noun_word_idx") is not None:
                if not 0 <= s["noun_word_idx"] < len(wt):
                    sys.exit(f"beat {n} shot {k}: noun_word_idx {s['noun_word_idx']} out of range (0..{len(wt) - 1})")
                cuts[k] = fr(wt[s["noun_word_idx"]][0] - P["lead_s"])
        cuts.append(t0 + span)
        k = 0
        while k < len(cuts) - 1:
            j = next(i for i in range(k + 1, len(cuts)) if cuts[i] is not None)
            for i in range(k + 1, j):
                cuts[i] = round(cuts[k] + (cuts[j] - cuts[k]) * (i - k) / (j - k))
            k = j
        for k, s in enumerate(shots):
            nf = cuts[k + 1] - cuts[k]
            if nf <= 0:
                sys.exit(f"beat {n} shot {k}: cut order broken by noun_word_idx (length {nf} frames) — fix beats.json")
            L = nf / FPS
            if not P["min_shot_s"] - 1e-6 <= L <= P["max_shot_s"] + 1e-6:
                violations.append(f"beat {n} shot {k} is {L:.2f}s (allowed {P['min_shot_s']}-{P['max_shot_s']}s)")
            seg = {
                "id": f"b{str(n).zfill(2)}-s{k}",
                "track": "main",
                "t": cuts[k] / FPS,
                "beat": n,
                "role": "broll",
                "volume": cam_vol,
                "reframe_x": rx(s, f"beat {n} shot {k}", style["reframe"]),
            }
            if s.get("still_id"):
                sp = find([job / "input/stills"], s["still_id"], ["png", "jpg", "jpeg", "webp"])
                if sp is None:
                    sys.exit(f"still {s['still_id']} not in input/stills")
                seg |= {"src": str(sp), "clip": s["still_id"], "start": 0.0, "end": round(L, 4), "still": True, "volume": 0.0}
            else:
                u0, u1 = usable(s, tags, logs)
                sk = speedv(s, f"beat {n} shot {k}")
                need = L * sk  # source seconds the slot plays (speed > 1 = faster)
                clen = manifest.get(s["clip"], {}).get("duration") or dur_of(src_of(s["clip"]))
                st = u0 + max(0.0, (u1 - u0 - need) / 2)
                if u1 - u0 < need - 1e-6:
                    flags.append(
                        f"beat {n} shot {k}: {s['clip']} {'tag' if 'tag_idx' in s else 'usable'}[{s.get('tag_idx', s.get('usable_idx'))}] is {u1 - u0:.2f}s, shot needs {need:.2f}s; runs past the window"
                    )
                if st + need > clen:
                    st = max(0.0, clen - need - 0.05)
                seg |= {"src": src_of(s["clip"]), "clip": s["clip"], "start": round(st, 4), "end": round(st + need, 4)}
                if sk != 1:
                    seg["speed"] = sk
            seg |= fitv(s, f"beat {n} shot {k}")
            if s.get("scale"):
                seg["scale"] = s["scale"]
            segs.append(seg)
        beat_info[n] = {"t0": t0, "f": span, "cuts": cuts[:-1], "vo_end": t0 + vf}

        add_caps(n, ws, wt, t0, t0 + vf)
        cur += span

    total_f = cur
    vo_l = {v["beat"]: lufs(v["path"], v["src_in"], v["src_in"] + v["dur"]) + v["gain_db"] for v in vo}
    # Raw-beat peak ceiling. render.py lifts the whole mix by ~(target - VO-led mix loudness + 1.5 dB) ahead of its own
    # pre-limiter at tp - 1; a raw peaking above (tp - 1 - that lift) got limited a second time there and lost 0.7-1.4 dB
    # (real job v3: b1b planned +2.9, heard +1.5). So raws are planned under that ceiling, with 0.5 dB to spare for the
    # estimate (energy mean of the VO beats, ungated). The draft just plays them quieter than -1 dBTP.
    vo_mix = 10 * math.log10(sum(v["dur"] * 10 ** (vo_l[v["beat"]] / 10) for v in vo) / sum(v["dur"] for v in vo)) if vo else -16.0
    raw_ceil = min(-1.0, A["audio_target"]["tp"] - 1.0 - (A["audio_target"]["lufs"] - vo_mix + 1.5) - 0.5)
    order = [b["beat"] for b in blist]
    raw_report, raw_sfx = [], []
    for i in raw_pending:
        s = segs[i]
        k = order.index(s["beat"])
        # nearest VO on each side (raw beats can sit next to each other: 8, 8b, 9, 9b), as the e2e measures it
        near = [vo_l[x] for x in [x for x in order[:k] if x in vo_l][-1:] + [x for x in order[k + 1 :] if x in vo_l][:1]] or [-16.0]
        aclip, asrc, a0, a1 = raw_audio[s["id"]]  # the raw's own audio window (a picture override only swaps the video)
        wav = job / "audio" / f"{aclip}.wav"
        raw_l, raw_pk = lufs(wav if wav.is_file() else asrc, a0, a1, peak=True)
        want = A["raw_spoken_over_vo_db"] if s.get("spoken") else A["raw_over_vo_db"]
        g = max(near) + want - raw_l
        # one gain for both deliverables: the CapCut clip plays at this volume with no limiter after it, so the gain is
        # peak-safe on its own (source true peak + gain <= raw_ceil, which is <= -1 dBTP)
        cap = min(20.0, raw_ceil - raw_pk)
        src = wav if wav.is_file() else Path(asrc)
        if g - cap >= 0.5 or aclip != s["clip"] or a0 != s["start"]:
            # the cap would leave it >= 0.5 dB short: play a pre-limited copy instead (both deliverables, via sfx[]).
            # 0.5, not 1: the spoken 9b sat 0.7 short at its cap and the ±2 dB spoken gate had no margin left
            out = job / "work/raw" / f"{s['id']}.wav"
            e, gr, got = limited_raw(src, a0, a1, max(near) + want, out, raw_ceil)
            s["volume"] = 0.0
            s["audio_sfx"] = f"{s['id']}-audio"
            raw_sfx.append({"id": f"{s['id']}-audio", "name": f"{s['id']} camera audio (pre-limited)", "path": str(out),
                            "t": s["t"], "gain_db": 0})
            why = f"picture from {s['clip']}" if aclip != s["clip"] or a0 != s["start"] else f"peak-safe cap {cap:+.1f} dB would leave it {g - cap:.1f} dB short"
            flags.append(f"{s['id']}: {why}; plays its audio from work/raw/{out.name} "
                         f"({e:+.1f} dB into a {raw_ceil:.1f} dBTP limiter, {gr:.1f} dB peak reduction)")
            raw_report.append({"id": s["id"], "spoken": bool(s.get("spoken")), "gain_db": round(e, 2), "over_vo_db": round(got - max(near), 2),
                               "draft_peak_dbtp": round(raw_ceil, 2), "prelimited": str(out), "limiter_peak_reduction_db": round(gr, 1)})
            continue
        if g > cap:
            flags.append(f"{s['id']}: {'peak-safe' if cap < 20 else 'CapCut max'} gain cap {cap:+.1f} dB holds it at "
                         f"{raw_l + cap - max(near):+.1f} dB over the VO (target {want:+.0f})")
            g = cap
        s["volume"] = round(10 ** (g / 20), 4)
        raw_report.append({"id": s["id"], "spoken": bool(s.get("spoken")), "gain_db": round(g, 2), "over_vo_db": round(raw_l + g - max(near), 2),
                           "draft_peak_dbtp": round(raw_pk + g, 2)})
    text = []
    beat_caps = [c for c in caps]
    for i, c in enumerate(beat_caps):
        if i and c["f"] < beat_caps[i - 1]["end"] and beat_caps[i - 1]["beat"] == c["beat"]:
            c["f"] = beat_caps[i - 1]["end"]
        text.append(text_item("caption", i + 1, "\n".join(c["lines"]), c["f"] / FPS, (c["end"] - c["f"]) / FPS, cap_spec, style, measure))

    L = style["lockup"]
    main_cuts = sorted({fr(s["t"]) for s in segs})

    def lockup(at_f, until_f, tag):
        ser = beats.get("series", {})
        out = []
        for kind, off in (("series-title", 0.0), ("series-day", L["day_after_s"])):
            spec = style["text"][kind]
            name = series_name(str(ser.get("name", "?")), spec)
            content = spec["content"].format(day=ser.get("day", "?"), name=name)
            f0 = at_f + fr(off)
            if until_f - f0 < fr(0.5):
                flags.append(f"{kind} {tag}: only {(until_f - f0) / FPS:.2f}s on screen")
            out.append(text_item(kind, tag, content, f0 / FPS, max(1, until_f - f0) / FPS, spec, style, measure))
        return out

    lb = L["beat"]
    if lb in beat_info:
        tin = beat_info[lb]["t0"] + fr(L["title_in_s"])
        tout = next((c for c in main_cuts if c >= tin + fr(L["min_hold_s"])), total_f)
        text += lockup(tin, tout, 1)
    else:
        flags.append(f"lockup beat {lb} not in beats.json; no lockup")
    last = blist[-1]["beat"] if L.get("return_beat") == "last" else L.get("return_beat")
    if last in beat_info and last != lb:
        text += lockup(beat_info[last]["t0"], total_f, 2)

    def anchor_t(an, cue):
        if an == "cut":
            bi_ = beat_info.get(cue.get("beat"))
            if bi_ is None or not 0 <= cue.get("shot_idx", 0) < len(bi_["cuts"]):
                sys.exit(f"cut anchor {cue}: no beat {cue.get('beat')!r} with shot_idx {cue.get('shot_idx', 0)}")
            return bi_["cuts"][cue.get("shot_idx", 0)] / FPS
        if not isinstance(an, dict):
            sys.exit(f"anchor {an!r} is neither 'cut' nor {{beat, word_idx}}")
        wt = words_tl.get(an["beat"])
        if wt is None or not 0 <= an["word_idx"] < len(wt):
            sys.exit(f"anchor {an} has no such VO word")
        return wt[an["word_idx"]][0]

    sfx = []
    for i, c in enumerate(beats.get("sfx", [])):
        p = find([job / "input/sfx", REPO / "assets/sfx"], c["name"], ["mp3", "wav", "m4a", "ogg", "aif"])
        if p is None:
            sys.exit(f"sfx '{c['name']}' not found in input/sfx or assets/sfx")
        sfx.append(
            {
                "id": f"sfx{i + 1:02d}",
                "name": c["name"],
                "path": str(p),
                "t": fr(anchor_t(c["anchor"], c)) / FPS,
                "gain_db": c.get("gain_db", A.get("sfx_gain_db", 0)),
            }
        )

    sfx += raw_sfx
    over = []
    for i, m in enumerate(beats.get("memes", [])):
        if m.get("placement") != "cutaway":
            flags.append(f"meme {m['still_id']}: placement {m.get('placement')} not built yet (P1 inset); skipped")
            continue
        sp = find([job / "input/stills"], m["still_id"], ["png", "jpg", "jpeg", "webp"])
        if sp is None:
            sys.exit(f"meme still {m['still_id']} not in input/stills")
        sp = fit_still(sp, W, H, job / "work/fit")
        f0 = fr(anchor_t(m["anchor"], m))
        f1 = min(f0 + fr(P["meme_s"]), total_f)
        if over and f0 < over[-1]["_f1"]:
            flags.append(f"meme {m['still_id']} overlaps the previous meme; skipped")
            continue
        over.append(
            {
                "id": f"meme{i + 1:02d}",
                "track": "overlay",
                "src": str(sp),
                "clip": m["still_id"],
                "start": 0.0,
                "end": round((f1 - f0) / FPS, 4),
                "t": f0 / FPS,
                "still": True,
                "volume": 0.0,
                "role": "cutaway",
                "_f1": f1,
            }
        )
    # no caption over a meme for its duration (2026-10-01): captions are cut back to its edges
    kept = []
    for x in text:
        a_, b_ = fr(x["t"]), fr(x["t"] + x["dur"])
        pieces = [(a_, b_)]
        if x["kind"] == "caption":
            for o in over:
                m0, m1 = fr(o["t"]), o["_f1"]
                pieces = [q for p0, p1 in pieces for q in ((p0, min(p1, m0)), (max(p0, m1), p1)) if q[1] - q[0] >= 1]
            if pieces != [(a_, b_)]:  # cut by a meme: a sliver under 0.4 s either side reads as a flash, drop it
                pieces = [q for q in pieces if q[1] - q[0] >= fr(0.4)]
                if not pieces:
                    flags.append(f"{x['id']} '{x['content']}' dropped: under a meme")
        for j, (p0, p1) in enumerate(pieces):
            kept.append(x | {"id": x["id"] + ("" if j == 0 else "b"), "t": p0 / FPS, "dur": (p1 - p0) / FPS})
    text = kept
    for o in over:
        o.pop("_f1")

    edl = {
        "job": job.name,
        "style": a.style,
        "route": "short",
        "fps": FPS,
        "width": W,
        "height": H,
        "fixes": {"tighten_takes": False, "audio_norm": False, "font_lock": True, "title_answer_endscreen": False},
        "segments": segs + over,
        "text": text,
        "sfx": sfx,
        "voiceover": vo,
        # the render matches iPhone/KB to the GoPro by measurement (render.colour_match -> work/colour-match.json); CapCut's
        # per-clip brightness/contrast/saturation values have no known mapping to that curve, so the draft is left uncorrected
        "markers": [{"t": 0.0, "title": "Colour: render is camera-matched (work/colour-match.json); this draft is NOT - match iPhone/KB clips to the GoPro by eye"}],
        "audio_target": A["audio_target"],
    }
    jsonschema.validate(edl, json.loads((SKILL / "schemas/edl.schema.json").read_text()))

    lens = [(seg["end"] - seg["start"]) / seg.get("speed", 1.0) for seg in segs if seg["role"] != "raw"]
    dur = total_f / FPS
    avg = sum(lens) / len(lens) if lens else 0.0
    if not P["duration_s"][0] <= dur <= P["duration_s"][1]:
        violations.append(f"duration {dur:.2f}s outside {P['duration_s']}")
    if lens and not P["avg_shot_s"][0] <= avg <= P["avg_shot_s"][1]:
        violations.append(f"average shot {avg:.2f}s outside {P['avg_shot_s']}")
    pacing = {
        "duration_s": round(dur, 3),
        "target_duration_s": P["duration_s"],
        "shots": len(lens),
        "avg_shot_s": round(avg, 3),
        "min_shot_s": round(min(lens), 3) if lens else None,
        "max_shot_s": round(max(lens), 3) if lens else None,
        "captions": len(caps),
        "raw_beats": sum(1 for s in segs if s["role"] == "raw"),
        "sfx": len(sfx),
        "memes": len(over),
        "raw": raw_report,
        "violations": violations,
        "flags": flags,
        "ok": not violations,
    }
    (job / "edit").mkdir(exist_ok=True)
    (job / "edit/edl.json").write_text(json.dumps(edl, indent=1, ensure_ascii=False))
    (job / "edit/pacing.json").write_text(json.dumps(pacing, indent=1, ensure_ascii=False))
    print(json.dumps({k: v for k, v in pacing.items() if k not in ("flags", "violations")}))
    for v in violations:
        print(f"VIOLATION {v}")
    for f in flags:
        print(f"FLAG {f}")


if __name__ == "__main__":
    main()
