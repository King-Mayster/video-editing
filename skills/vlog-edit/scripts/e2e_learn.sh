#!/usr/bin/env bash
# E2E for the style learner (plan style-and-inspo v1.2 §8.2, failure modes §9 lane B) on the synthetic fixture
# (fixtures/synthetic-style): lavfi + say videos with drawtext captions at known zones, sizes and cases, cuts at known times.
# Nothing is downloaded once WhisperX's models are cached; nothing outside a temp VE_CONFIG and the temp job dir is written.
#   e2e_learn.sh                      # every section
#   ONLY=stylecfg e2e_learn.sh        # one section: stylecfg | c1 | applied | learner (applied, learner need WhisperX)
#   KEEP=1 e2e_learn.sh               # reuse the fixture media, LEARN dirs and transcripts from the last run
#   E2E_OUT=<dir>                     # where the artifacts land (default <data>/projects/synthetic-style-e2e/out)
# Exit 0 = every check passed; 1 = a check failed (each FAIL line names the failure mode).
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PY="${VE_PY:-${VE_PYTHON:-}}"
for c in "$HERE/../../../../.venv/bin/python" "${VE_HOME:-$HOME/VideoEditor}/.venv/bin/python"; do
  [ -n "$PY" ] || { [ -x "$c" ] && PY="$c"; } || true
done
[ -n "$PY" ] || { echo "E2E FAIL: no Python venv (repo .venv or \$VE_HOME/.venv)" >&2; exit 1; }
export VE_PYTHON="$PY" VE_PY="$PY"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
CFG="$T/cfg"; mkdir -p "$CFG"
DATA="$("$PY" -c "import sys; sys.path.insert(0, sys.argv[1]); import userenv; print(userenv.DATA)" "$HERE")"
JOB="${E2E_JOB:-$DATA/projects/synthetic-style-e2e}"
OUT="${E2E_OUT:-$JOB/out}"
mkdir -p "$OUT"
: > "$OUT/results.txt"
want() { [ -z "${ONLY:-}" ] || [ "$ONLY" = "$1" ]; }

# ------------------------------------------------------------------ stylecfg: layouts re-merge + kit: font resolver
if want stylecfg; then
echo "== stylecfg (FM 25, 33, 34, 38; precedence §4.4)"
VE_CONFIG="$CFG" "$PY" - "$HERE" "$CFG" "$T" <<'PYEOF' | tee -a "$OUT/results.txt"
import json, os, shutil, subprocess, sys
from pathlib import Path
HERE, CFG, T = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
sys.path.insert(0, str(HERE))
import userenv
REPO = userenv.REPO
n = bad = 0
def report(ok, msg):
    global n, bad
    n += 1; bad += not ok
    print(("PASS " if ok else "FAIL ") + msg, flush=True)

def load(style, fmt, cfg=CFG, job=None, what="text.caption"):
    """Child process (userenv reads VE_CONFIG at import): stylecfg.load -> the dotted value, or the exit message."""
    code = ("import json, sys; sys.path.insert(0, sys.argv[1]); import stylecfg\n"
            "s = stylecfg.load(sys.argv[2], job=sys.argv[4] or None, fmt=sys.argv[3])\n"
            "v = s\n"
            "for k in sys.argv[5].split('.'): v = v[k]\n"
            "print(json.dumps(v))")
    r = subprocess.run([sys.executable, "-c", code, str(HERE), style, fmt, str(job or ""), what],
                       env=dict(os.environ, VE_CONFIG=str(cfg)), capture_output=True, text=True)
    return (json.loads(r.stdout), None) if r.returncode == 0 else (None, (r.stderr.strip().splitlines() or ["?"])[-1])

def layer(style, d, cfg=CFG):
    p = cfg / "styles" / f"{style}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d))

# precedence: base -> base layouts.<fmt> -> user -> layouts.<fmt> again -> job overrides (wins) -> canvas
for st in ("talking-head", "voiceover-short"):
    layer(st, {"text": {"caption": {"y": 0.5, "cap_px": 58}}})
    v, e = load(st, "vertical", what="text.caption.y")
    report(v == 0.5, f"FM25 {st} vertical: a learned caption y lands (got {v}{' / ' + e if e else ''})")
    v, e = load(st, "youtube", what="text.caption.y")
    report(v == -0.72, f"FM25 {st} youtube: the layout's caption y -0.72 still wins over the learned one (got {v}{' / ' + e if e else ''})")
    v, _ = load(st, "youtube", what="text.caption.cap_px")
    base_yt = json.loads((REPO / f"styles/{st}/style.json").read_text())["layouts"]["youtube"]["text"]["caption"].get("cap_px")
    report(v == (base_yt or 58), f"{st} youtube cap_px: layout value {base_yt} wins where it has one, else the learned 58 (got {v})")
    job = T / f"job-{st}"; (job / "input").mkdir(parents=True, exist_ok=True)
    (job / "input/style_overrides.json").write_text(json.dumps({"text": {"caption": {"y": -0.3}}}))
    for fmt in ("vertical", "youtube"):
        v, e = load(st, fmt, job=job, what="text.caption.y")
        report(v == -0.3, f"{st} {fmt}: a job input/style_overrides.json still wins over layouts and the learned layer (got {v}{' / ' + e if e else ''})")
    # a user value placed under layouts.vertical applies at vertical (was dropped: the base was fitted before the user merge)
    layer(st, {"layouts": {"vertical": {"text": {"caption": {"y": 0.5}}}}})
    v, e = load(st, "vertical", what="text.caption.y")
    report(v == 0.5, f"{st} vertical: a user layouts.vertical value applies (got {v}{' / ' + e if e else ''})")
    (CFG / "styles" / f"{st}.json").unlink()

# kit: fonts. The kit is CONFIG/kit/main (kit.py's rule); lane A's validate() makes it a symlink to the real KIT.
kit = CFG / "kit/main/fonts"; kit.mkdir(parents=True)
shutil.copyfile(REPO / "assets/fonts/Oswald/Oswald-Bold.ttf", kit / "Brand-Bold.ttf")
(T / "outside").mkdir()
shutil.copyfile(REPO / "assets/fonts/Oswald/Oswald-Bold.ttf", T / "outside/Evil.ttf")
(kit / "Link-Out.ttf").symlink_to(T / "outside/Evil.ttf")
layer("talking-head", {"text": {"caption": {"font": "kit:fonts/Brand-Bold.ttf", "variation": None}}})
v, e = load("talking-head", "vertical", what="text.caption.font")
report(v == "kit:fonts/Brand-Bold.ttf", f"kit font: kit:fonts/Brand-Bold.ttf in the user layer passes fonts_ok ({e or 'loaded'})")
r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import render; "
                    "f = render.short_font({'font': 'kit:fonts/Brand-Bold.ttf'}, 40); print(f.path)", str(HERE)],
                   env=dict(os.environ, VE_CONFIG=str(CFG)), capture_output=True, text=True)
report(r.stdout.strip() == str(kit / "Brand-Bold.ttf"), f"render.short_font draws with the resolved kit path (got {r.stdout.strip() or r.stderr.strip()[-120:]})")
for bad_font, fm in (("kit:fonts/../../../outside/Evil.ttf", "FM33 '..'"), ("kit:/etc/hosts.ttf", "FM33 absolute"),
                     ("kit:fonts/Link-Out.ttf", "FM33 symlink out of KIT/fonts"), ("kit:colours/Brand-Bold.ttf", "FM33 outside fonts/"),
                     ("kit:Brand-Bold.ttf", "FM33 no fonts/ folder")):
    layer("talking-head", {"text": {"caption": {"font": bad_font, "variation": None}}})
    v, e = load("talking-head", "vertical", what="text.caption.font")
    report(v is None and e and "refused" in e or (v is None and e and "must be" in e), f"{fm}: {bad_font} refused ({e})")
layer("talking-head", {"text": {"caption": {"font": "kit:fonts/Gone-Bold.ttf", "variation": None}}})
v, e = load("talking-head", "vertical", what="text.caption.font")
report(v is None and e and "undo the rule" in e, f"FM34 a kit font removed later: plain exit naming the font and the undo ({e})")
layer("talking-head", {"text": {"side-note": {"font": "kit:fonts/Brand-Bold.ttf"}}})
v, e = load("talking-head", "vertical", what="text.caption.font")
report(v is None and e and "only used for" in e, f"kit font on a kind render.short_font does not draw (a kind outside KIT_KINDS): refused ({e})")
# FM38: the child sees the kit through a symlinked CONFIG/kit/main (lane A's validate()); an escape through the link still fails
cfg2 = T / "cfg2"; (cfg2 / "kit").mkdir(parents=True); (cfg2 / "kit/main").symlink_to(CFG / "kit/main")
layer("talking-head", {"text": {"caption": {"font": "kit:fonts/Brand-Bold.ttf", "variation": None}}}, cfg=cfg2)
v, e = load("talking-head", "vertical", cfg=cfg2, what="text.caption.font")
report(v == "kit:fonts/Brand-Bold.ttf", f"FM38 kit seen through a symlinked kit/main: accepted ({e or 'loaded'})")
layer("talking-head", {"text": {"caption": {"font": "kit:fonts/Link-Out.ttf", "variation": None}}}, cfg=cfg2)
v, e = load("talking-head", "vertical", cfg=cfg2, what="text.caption.font")
report(v is None and e and "refused" in e, f"FM38/33 escape through the symlinked kit: refused ({e})")
cfg3 = T / "cfg3"; (cfg3 / "kit/main").mkdir(parents=True); (T / "outfonts").mkdir()
shutil.copyfile(REPO / "assets/fonts/Oswald/Oswald-Bold.ttf", T / "outfonts/Brand-Bold.ttf")
(cfg3 / "kit/main/fonts").symlink_to(T / "outfonts")
layer("talking-head", {"text": {"caption": {"font": "kit:fonts/Brand-Bold.ttf", "variation": None}}}, cfg=cfg3)
v, e = load("talking-head", "vertical", cfg=cfg3, what="text.caption.font")
report(v is None and e and "refused" in e, f"FM33 kit/main/fonts itself a directory symlink out of the kit: refused ({e})")
(cfg3 / "kit/main/fonts").unlink(); (cfg3 / "kit/main/fonts").mkdir(); (cfg3 / "kit/main/fonts/sub").symlink_to(T / "outfonts")
layer("talking-head", {"text": {"caption": {"font": "kit:fonts/sub/Brand-Bold.ttf", "variation": None}}}, cfg=cfg3)
v, e = load("talking-head", "vertical", cfg=cfg3, what="text.caption.font")
report(v is None and e and "refused" in e, f"FM33 a directory symlink inside fonts/ pointing out: refused ({e})")
# REPO paths keep today's refusals
for bad_font in ("../x.ttf", "/System/Library/Fonts/Menlo.ttc"):
    layer("talking-head", {"text": {"caption": {"font": bad_font}}})
    v, e = load("talking-head", "vertical", what="text.caption.font")
    report(v is None and e and "must be a path inside" in e, f"REPO font path {bad_font} refused as before ({e})")
(CFG / "styles/talking-head.json").unlink()
print(f"stylecfg: {n - bad} passed, {bad} failed")
sys.exit(1 if bad else 0)
PYEOF
[ "${PIPESTATUS[0]}" -eq 0 ] || FAILED=1
fi

# ------------------------------------------------------------------ c1: one word wider than max_line_px is shrunk to fit
if want c1; then
echo "== c1 (assemble_short C1, lane 0 requirement: learned hooks reach 128 px)"
VE_CONFIG="$CFG" "$PY" - "$HERE" "$T" <<'PYEOF' | tee -a "$OUT/results.txt"
import sys
from pathlib import Path
HERE, T = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(HERE))
import assemble_short, render, stylecfg
n = bad = 0
def report(ok, msg):
    global n, bad
    n += 1; bad += not ok
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
render.W, render.H = stylecfg.FORMATS["vertical"]["frame"]
render.SAFE = stylecfg.FORMATS["vertical"]["safe"]
style = stylecfg.load("talking-head", fmt="vertical")
spec = dict(style["text"]["hook-title"]) | {"font": "assets/fonts/DelaGothicOne/DelaGothicOne-Regular.ttf", "variation": None,
                                             "cap_px": 128, "y": 0.5}
style["text"]["hook-title"] = spec
it = assemble_short.text_item("hook-title", 1, "EVERYTHING", 0.0, 1.0, spec, style, None)
render.TEXT_BBOX.clear()
render.render_short_card(it, style, T / "c1.mov", 30)
lim = spec["max_line_px"]
cap = render.fit_cap(spec, ["EVERYTHING"])
ink = dict(spec, shadow_px=0, shadow_blur_px=0, stroke_px=0, x=it["x"], y=it["y"])  # glyph ink only (the shadow halo is the style's)
x0, y0, x1, y1 = render.draw_short(ink, ["EVERYTHING"], render.short_font(spec, cap), cap).getchannel("A").getbbox()
report(x1 - x0 <= lim + 2, f"C1a 'EVERYTHING' in DelaGothicOne at 128 px renders {x1 - x0} px of ink, within max_line_px {lim}")
report(50 < cap < 128, f"C1a the block shrank to {cap:.1f} px caps (lane 0 estimate ~65)")
base_size = style["capcut"]["size"]["hook-title"]
report(abs(it["size"] - round(base_size * cap / render.fit_cap(spec, ["EVERYTHING"], words=False), 3)) < 1e-6 and it["size"] < base_size,
       f"C1a the CapCut size scales by the same ratio ({base_size} -> {it['size']})")
report(x0 >= render.W * render.SAFE[2] - 1 and x1 <= render.W * (1 - render.SAFE[3]) + 1, f"C1a the shrunk word's ink sits inside the safe width ({x0}-{x1})")
report(any("shrunk to" in f for f in render.FLAGS), "C1a the render flags the shrink")
fits = dict(spec, cap_px=80)
report(render.fit_cap(fits, ["HOOK"]) == 80, "C1d a word that fits keeps the style cap (byte-identical path)")
it2 = assemble_short.text_item("hook-title", 1, "HOOK", 0.0, 1.0, fits, style, None)
report(it2["size"] == base_size, "C1d a word that fits keeps the style's CapCut size")
multi = ["EVERY THING"]
report(render.fit_cap(spec, multi) == render.fit_cap(spec, multi, words=False), "C1b a multi-word line is wrap's job: fit unchanged")
nolim = {k: v for k, v in spec.items() if k != "max_line_px"}
report(render.fit_cap(nolim, ["EVERYTHING"]) == render.fit_cap(nolim, ["EVERYTHING"], words=False), "C1c a kind with no max_line_px: no change")
print(f"c1: {n - bad} passed, {bad} failed")
PYEOF
fi

# ------------------------------------------------------------------ applied: an approved caption-lines / hook-title case rule changes the output
# Failure modes, enumerated before the code: A1 max_lines 3 approved, wrap still stops at 2 lines (rule has no effect);
# A2 a 3rd line pushes the block out of the vertical safe band (a hand-made layer past learn's bound: the assembler must stop at
# 2 lines exactly where learn.band_ok refuses); A3 a line wider than max_line_px; A4 words lost or duplicated by the re-chunk;
# A5 hook case "sentence" approved, the headline still upper; A6 sentence case drops a capital that is not a sentence start
# ("I", an acronym); A7 the CapCut draft's text differs from the EDL's; A8 the preview still shows 2 lines for a 3-line rule;
# A9 no user layer: output is today's (hook upper, captions upper, <= 2 lines).
if want applied; then
echo "== applied (A1-A9: approved caption-lines and hook-title case take effect in the EDL, the CapCut draft and the preview)"
TJ="$JOB/talk"; ACFG="$T/cfg-applied"; mkdir -p "$ACFG"
if [ -z "${KEEP:-}" ] || [ ! -f "$TJ/edit/inserts.json" ]; then
  rm -rf "$TJ"; mkdir -p "$TJ"
  { VE_CONFIG="$ACFG" "$PY" "$HERE/../fixtures/synthetic-talk/make_fixture.py" "$TJ" && VE_CONFIG="$ACFG" bash "$HERE/transcribe.sh" "$TJ" \
    && VE_CONFIG="$ACFG" "$PY" "$HERE/../fixtures/synthetic-talk/make_fixture.py" "$TJ" --resolve; } > "$OUT/applied-fixture.log" 2>&1 \
    || echo "FAIL applied: talk fixture build (see $OUT/applied-fixture.log)" | tee -a "$OUT/results.txt"
fi
VE_CONFIG="$ACFG" "$PY" - "$HERE" "$ACFG" "$TJ" "$T" <<'PYEOF' 2>"$OUT/applied.stderr" | tee -a "$OUT/results.txt"
import itertools, json, os, subprocess, sys
from pathlib import Path
HERE, CFG, TJ, T = map(Path, sys.argv[1:5])
sys.path.insert(0, str(HERE))
import jsonschema
import learn, render, stylecfg, userenv
import patchable as P
n = bad = 0
def report(ok, msg):
    global n, bad
    n += 1; bad += not ok
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
render.W, render.H = stylecfg.FORMATS["vertical"]["frame"]
TOP, BOTTOM = render.H * stylecfg.FORMATS["vertical"]["safe"][0], render.H * (1 - stylecfg.FORMATS["vertical"]["safe"][1])
LAYER = stylecfg.user_layer("talking-head")
env = dict(os.environ, VE_CONFIG=str(CFG))

def put(text):
    if text is None:
        LAYER.unlink(missing_ok=True)
    else:
        LAYER.parent.mkdir(parents=True, exist_ok=True)
        LAYER.write_text(json.dumps({"text": text}))

def asm(text, inserts=None):
    put(text)
    r = subprocess.run([sys.executable, str(HERE / "assemble_talk.py"), str(TJ), "--style", "talking-head"]
                       + (["--inserts", str(inserts)] if inserts else []), env=env, capture_output=True, text=True)
    if r.returncode:
        report(False, f"assemble_talk with layer {text}: {r.stderr.strip()[-200:]}")
        return None
    return json.loads((TJ / "edit/edl.json").read_text())

caps = lambda e: [x["content"] for x in e["text"] if x["kind"] == "caption"]
hook = lambda e: next(x["content"] for x in e["text"] if x["kind"] == "hook-title")
nl = lambda c: c.count("\n") + 1

def ink(spec, lines):
    """Glyph ink of one block from the real renderer, at the cap the assembler and render use (fit_cap)."""
    cap = render.fit_cap(spec, lines)
    return render.draw_short(dict(spec, shadow_px=0, shadow_blur_px=0, stroke_px=0), lines, render.short_font(spec, cap), cap
                             ).getchannel("A").getbbox()

def patchable(key, text):
    flat = {f"text.{k}.{p}": v for k, d in text.items() for p, v in d.items()}
    return all(jsonschema.Draft202012Validator(P.PATCHABLE[key]["paths"][p]).is_valid(v) for p, v in flat.items())

base = asm(None)
if base:
    report(hook(base) == "SO I TAUGHT\nIT TO EDIT" and all(c == c.upper() for c in caps(base)) and max(map(nl, caps(base))) <= 2,
           f"A9 no user layer: hook upper, captions upper, <= 2 lines ({hook(base)!r}, {len(caps(base))} captions)")

# a learnable rule set: only PATCHABLE values (3 lines, 8 words, size l at the middle zone)
cap3 = {"max_lines": 3, "max_words": 8, "min_words": 2, "cap_px": 58}
report(patchable("caption-lines", {"caption": {k: cap3[k] for k in ("max_lines", "max_words", "min_words")}})
       and patchable("caption-size", {"caption": {"cap_px": 58}}) and patchable("caption-position", {"caption": {"y": 0.0}})
       and patchable("hook-title", {"hook-title": {"case": "sentence"}}), "the rules under test are learnable (PATCHABLE accepts every value)")
two = asm({"caption": cap3 | {"max_lines": 2, "y": 0.0}})
three = asm({"caption": cap3 | {"y": 0.0}, "hook-title": {"case": "sentence"}})
if two and three:
    t3 = [c for c in caps(three) if nl(c) == 3]
    report(len(t3) > 0, f"A1 caption-lines max_lines 3: {len(t3)} of {len(caps(three))} captions use a 3rd line")
    report(max(map(nl, caps(two))) <= 2 and max(map(nl, caps(three))) <= 3, "A1 max_lines 2 never wraps past 2 lines, 3 never past 3")
    report(len(caps(three)) < len(caps(two)), f"A1 3 lines -> fewer, fuller captions ({len(caps(two))} at 2 lines -> {len(caps(three))})")
    report(" ".join(caps(two)).split() == " ".join(caps(three)).split(), "A4 the same words in the same order at 2 and 3 lines")
    style = stylecfg.load("talking-head", fmt="vertical")
    spec = style["text"]["caption"]
    font = render.short_font(spec, spec["cap_px"])
    wide = [ln for c in caps(three) for ln in c.split("\n") if " " in ln and render.line_width(ln, font, spec["cap_px"]) > spec["max_line_px"]]
    report(not wide, f"A3 every multi-word line fits max_line_px {spec['max_line_px']} ({wide[:2]})")
    out = [(c, b) for c in t3 if (b := ink(spec, c.split("\n"))) and not (b[1] >= TOP - 1 and b[3] <= BOTTOM + 1)]
    report(t3 and not out, f"A2 every 3-line caption's ink sits in the safe band {TOP:.0f}-{BOTTOM:.0f} px ({out[:1]})")
    report(hook(three) == "So I taught\nit to edit", f"A5 hook-title case sentence: {hook(three)!r} (want 'So I taught\\nit to edit')")
    report(caps(three) == [c.upper() for c in caps(three)], "the hook rule leaves the captions' own case (upper) alone")

# A6: a headline typed in its own casing keeps an acronym and "I"; Title Case words go lower; upper is still the default
ins = json.loads((TJ / "edit/inserts.json").read_text())
ins["hook"]["headline"] = "I Tried AI\nOn A Mountain Trip"
(T / "inserts-ai.json").write_text(json.dumps(ins))
a6 = asm({"hook-title": {"case": "sentence"}}, T / "inserts-ai.json")
a6u = asm(None, T / "inserts-ai.json")
if a6 and a6u:
    report(hook(a6) == "I tried AI\non a mountain trip", f"A6 sentence case keeps 'I' and 'AI': {hook(a6)!r}")
    report(hook(a6u) == "I TRIED AI\nON A MOUNTAIN TRIP", f"A9 no layer: the same headline stays upper {hook(a6u)!r}")
# A6b the pronoun I and its contractions stay capital whatever the transcript says (straight or curly apostrophe)
for typed, want in (("WHY I'M HERE", "Why I'm here"), ("WHY I LEFT", "Why I left"), ("WHY I\u2019LL STAY", "Why I\u2019ll stay"),
                    ("so i've\nstopped", "So I've\nstopped")):
    ins["hook"]["headline"] = typed
    (T / "inserts-i.json").write_text(json.dumps(ins))
    e = asm({"hook-title": {"case": "sentence"}}, T / "inserts-i.json")
    if e:
        report(hook(e) == want, f"A6b sentence case keeps the pronoun I: {typed!r} -> {hook(e)!r} (want {want!r})")

# A2 bound agreement at the lowest zone (lane 0: 3 lines fit up to 39.4 px for talking-head): a narrow max_line_px forces the need
low = {"max_lines": 3, "max_words": 8, "min_words": 2, "y": -0.42}
s36 = asm({"caption": low | {"cap_px": 36, "max_line_px": 330}})
sp36 = stylecfg.load("talking-head", fmt="vertical")["text"]["caption"]
s46 = asm({"caption": low | {"cap_px": 46, "max_line_px": 420}})
sp46 = stylecfg.load("talking-head", fmt="vertical")["text"]["caption"]
if s36 and s46:
    t36 = [c for c in caps(s36) if nl(c) == 3]
    out = [c for c in t36 if not ((b := ink(sp36, c.split("\n"))) and b[1] >= TOP - 1 and b[3] <= BOTTOM + 1)]
    report(learn.band_ok(sp36, 3) and t36 and not out,
           f"A2 36 px at y -0.42: learn accepts 3 lines and the assembler uses them ({len(t36)}), all inside the band ({out[:1]})")
    report(not learn.band_ok(sp46, 3) and max(map(nl, caps(s46))) <= 2,
           f"A2 46 px at y -0.42: learn refuses 3 lines and the assembler stops at 2 (max {max(map(nl, caps(s46)))})")

# A2b learn validates a 3rd line on the vertical band only: on another format the assemblers stop at 2 lines
v3 = {"max_lines": 3, "cap_px": 58, "y": 0.0, "line_pitch": 1.45}
report(stylecfg.max_lines(v3, "vertical") == 3 and stylecfg.max_lines(v3, "youtube") == 2,
       f"A2b max_lines 3 at 58 px y 0: vertical {stylecfg.max_lines(v3, 'vertical')} lines, youtube {stylecfg.max_lines(v3, 'youtube')} (want 3, 2)")

# A7 CapCut: the draft's text is the EDL's text (lines and case), in a temp store that mirrors the real one (never written)
if three and Path(userenv.DRAFTS).is_dir():
    asm({"caption": cap3 | {"y": 0.0}, "hook-title": {"case": "sentence"}})
    store = T / "store"; store.mkdir(exist_ok=True); (store / "_media").mkdir(exist_ok=True)
    for p in Path(userenv.DRAFTS).iterdir():
        if p.name != "_media" and not (store / p.name).exists():
            (store / p.name).symlink_to(p)
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import capcut_draft as cd; cd.capcut_running = lambda: False\n"
            "sys.argv = ['capcut_draft.py', '--edl', sys.argv[2], '--name', sys.argv[3], '--drafts', sys.argv[4]]; cd.main()")
    r = subprocess.run([sys.executable, "-c", code, str(HERE), str(TJ / "edit/edl.json"), "AI – applied e2e", str(store)],
                       env=env, capture_output=True, text=True)
    info = store / "AI – applied e2e" / "draft_info.json"
    if r.returncode or not info.is_file():
        report(False, f"A7 capcut_draft wrote no draft: {(r.stderr or r.stdout).strip()[-200:]}")
    else:
        texts = [json.loads(m["content"])["text"] for m in json.loads(info.read_text())["materials"]["texts"]]
        want_ = caps(three) + [hook(three)]
        report(all(w in texts for w in want_) and any(nl(t) == 3 for t in texts) and "So I taught\nit to edit" in texts,
               f"A7 the CapCut draft carries every EDL caption and the hook verbatim ({sum(nl(t) == 3 for t in texts)} 3-line texts)")
else:
    print("SKIP A7: no CapCut draft store on this Mac")

# A8 preview: the creator's frame with the approved rule shows 3 lines where 2 would overflow
put({"caption": {"max_lines": 3, "cap_px": 58, "y": 0.0}})
spec = stylecfg.load("talking-head", fmt="vertical")["text"]["caption"]
f = render.short_font(spec, 58)
words = "Your captions look like this".split()[:spec.get("max_words", 8)]
best = lambda k: min(max(render.line_width(" ".join(words[a:b]), f, 58) for a, b in zip((0, *c), (*c, len(words))))
                     for c in itertools.combinations(range(1, len(words)), k - 1))
w2, w3 = best(2), best(3)
put({"caption": {"max_lines": 3, "cap_px": 58, "y": 0.0, "max_line_px": int((w2 + w3) / 2)}})
pv = T / "preview"
r = subprocess.run([sys.executable, str(HERE / "preview_still.py"), "talking-head", "-", str(pv)], env=env, capture_output=True, text=True)
bb = next((list(map(int, ln.split()[2:])) for ln in r.stdout.splitlines() if ln.startswith("ink_bbox: caption")), None)
pitch = spec.get("line_pitch", 1.2)
report(bb is not None and bb[3] - bb[1] > 58 * (1 + 1.5 * pitch),
       f"A8 preview: 'Your captions look like this' at max_line_px {int((w2 + w3) / 2)} draws 3 lines (ink {bb and bb[3] - bb[1]} px tall, "
       f"2 lines ~{58 * (1 + pitch):.0f}, 3 lines ~{58 * (1 + 2 * pitch):.0f})")
put(None)
print(f"applied: {n - bad} passed, {bad} failed")
PYEOF
fi

# ------------------------------------------------------------------ learner: fixture board through --begin/--prep/--record/--synth
if want learner; then
echo "== learner (§8.2; FM 11-26, 33-35, 39-43)"
FX="$JOB/fx"
[ -n "${KEEP:-}" ] || rm -rf "$JOB/fx" "$JOB/cfg-board"
mkdir -p "$FX"
"$PY" "$HERE/../fixtures/synthetic-style/make_fixture.py" "$FX" || { echo "FAIL fixture render" | tee -a "$OUT/results.txt"; }
VE_CONFIG="$CFG" "$PY" - "$HERE" "$T" "$FX" "$JOB" "$OUT" <<'PYEOF' 2>"$OUT/learner.stderr" | tee -a "$OUT/results.txt"
import json, os, re, shutil, subprocess, sys, time
from pathlib import Path
HERE, T, FX, JOB, OUT = map(Path, sys.argv[1:6])
SKILL = HERE.parent
sys.path.insert(0, str(HERE))
import patchable as P
n = bad = 0
def report(ok, msg):
    global n, bad
    n += 1; bad += not ok
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
ANS = SKILL / "fixtures/synthetic-style/answers"
truth = json.loads((FX / "truth.json").read_text())
REF = {v["ref"]: v["id"] for v in truth.values()}
ID = {k: v["id"] for k, v in truth.items()}
NAME = {v["id"]: k for k, v in truth.items()}
expected = json.loads((ANS / "expected.json").read_text())
SHARED = JOB / "cfg-board/kit/learn"  # a real folder: the portal's FILE_ROOTS refuse a symlinked kit/learn; other boards link to it

def answer(name):
    t = (ANS / name).read_text()
    for ref, real in REF.items():
        t = t.replace(ref, real)
    return json.loads(t)

def cfg(tag, names, fonts=(), colours=(), pending=False):
    c = JOB / "cfg-board" if tag == "board" else T / f"cfg-{tag}"
    if tag == "board":
        for x in [x for x in c.iterdir() if x.name != "kit"] if c.is_dir() else []:  # keep kit/learn (KEEP=1 reuses it)
            shutil.rmtree(x) if x.is_dir() else x.unlink()
        shutil.rmtree(c / "kit/main", ignore_errors=True)
    kit = c / "kit/main"
    kit.mkdir(parents=True)
    for pocket in ("past", "inspo"):
        (kit / pocket).symlink_to(FX / pocket)
    full = json.loads((FX / "kit.json").read_text())
    k = {p: [r for r in full[p] if Path(r["file"]).stem in names] for p in ("past", "inspo")}
    if fonts:
        (kit / "fonts").mkdir()
        for f in fonts:
            shutil.copyfile(SKILL.parents[2] / "assets/fonts/Oswald/Oswald-Bold.ttf", kit / "fonts" / f)
        k["fonts"] = [{"file": f"fonts/{f}", "family": Path(f).stem, "owned": True} for f in fonts]
    k["colours"] = list(colours)
    (kit / "kit.json").write_text(json.dumps(k))
    if tag == "board":
        SHARED.mkdir(parents=True, exist_ok=True)
    else:
        (c / "kit/learn").symlink_to(SHARED)
    if pending:
        (c / "config.json").write_text(json.dumps({"style_pending": "custom", "keep": 1}))
    return c

def learn(c, *args, check=False, env=None):
    r = subprocess.run([sys.executable, str(HERE / "learn.py"), *args], env=dict(os.environ, VE_CONFIG=str(c), **(env or {})),
                       capture_output=True, text=True)
    if check and r.returncode:
        print(r.stderr[-1500:], file=sys.stderr)
    return r

def put(obj):
    p = T / f"a-{time.time_ns()}.json"
    p.write_text(json.dumps(obj))
    return str(p)

def close(a, b, tol):
    return a is not None and abs(a - b) <= tol

def run_of(rid):  # one file per run: LEARN/log/runs/learn.<run>.json
    return json.loads((SHARED / f"log/runs/learn.{rid}.json").read_text())

def live_runs():
    out = []
    for p in (SHARED / "log/runs").glob("learn.*.json"):
        d = json.loads(p.read_text())
        if d.get("ended") is None and (d.get("lease_until") or 0) > time.time():
            out.append(d)
    return out

# ---------------- board scenario: 5 sources
C = cfg("board", ["style-a", "style-b", "style-c", "style-short", "style-long"], pending=True)
for f in SHARED.glob("*/learn.json"):  # KEEP=1 keeps media and transcripts, never the answers: every --record runs again
    f.unlink()
r0 = learn(C, "--begin", "--force", check=True)
r2 = learn(C, "--begin")
report(r2.returncode != 0 and "live" in r2.stderr and "--force" in r2.stderr, f"P2 --begin refuses to replace a live run without --force ({r2.stderr.strip()[-160:]})")
r = learn(C, "--begin", "--force", check=True)
report(r.returncode == 0, "P2 --begin --force replaces the live run")
old, lv = run_of(json.loads(r0.stdout)["run"]), live_runs()
report(len(lv) == 1 and lv[0]["run"] == json.loads(r.stdout)["run"] and old["ended"] is not None,
       f"FM68 (your-videos 59) --begin --force ends the superseded run: one live learn.<run>.json, the old one ended ({[d['run'] for d in lv]}, old ended {old['ended']})")
plan = json.loads(r.stdout)
srcs = {s["id"]: s for s in plan["sources"]}
order = [NAME[s["id"]] for s in plan["sources"]]
report(order == ["style-a", "style-b", "style-short", "style-long", "style-c"], f"order: own posts first, newest first, then inspo ({order})")
report(plan["frames_total"] <= 900 and all(40 <= json.loads((SHARED / 'log/plan.json').read_text())["items"][i]["budget"] <= 200
                                            for i in range(5)), f"FM11 frames {plan['frames_total']} <= 900, every budget 40-200")
items = {i["id"]: i for i in json.loads((SHARED / "log/plan.json").read_text())["items"]}
lf = items[ID["style-long"]]["frames"]
report(lf[:10] == [float(x) for x in range(10)] and lf[10:35] == [float(x) for x in range(10, 60, 2)] and len(lf) <= 200
       and lf[-1] >= 715 and all(b > a for a, b in zip(lf, lf[1:])), f"frame plan: 1/s to 10 s, 1/2 s to 60 s, even to the end ({len(lf)} frames, last {lf[-1]})")
report(len(items[ID["style-a"]]["frames"]) == 20, "a 30 s post: 10 hook frames + 10 at 1/2 s")
sf = items[ID["style-short"]]["frames"]
report(len(sf) >= 8 and sf == [i * 0.5 for i in range(12)], f"FM40 the 6 s clip: 1 frame / 0.5 s, >= 8 frames ({len(sf)})")
rf = run_of(plan["run"])
report(rf["lease_until"] - time.time() <= 600 and rf["ended"] is None, "FM21 the in-session lease lapses within 600 s")
report(srcs[ID["style-long"]].get("long_video_minutes") == round(720 * 0.15 / 60), "FM41 the 12-min clip announces 'about N minutes'")
sys.path.insert(0, str(HERE))
import learn as L
fake = [{"id": f"p-{i:08x}", "kind": "past" if i % 2 else "inspo", "duration_s": 300.0, "added": f"2026-01-{i + 1:02d}", "_pos": i} for i in range(30)]
keep, dropped = L.budgets(fake)
report(sum(len(i["frames"]) for i in keep) <= 900 and dropped and all(f["added"] < min(k["added"] for k in keep) for f in fake if f["id"] in dropped),
       f"FM43 30 sources: the oldest {len(dropped)} drop to 'not studied this time', the rest fit 900")

t0 = time.time()
timings = {}
for sid in [s["id"] for s in plan["sources"]]:
    t1 = time.time()
    r = learn(C, "--prep", sid, check=True)
    timings[NAME[sid]] = round(time.time() - t1, 1)
    report(r.returncode == 0, f"--prep {NAME[sid]} ({timings[NAME[sid]]} s)")
    if r.returncode:
        continue
    pr = json.loads(r.stdout)
    report(all(Path(s).name.startswith("sheet-") and str(SHARED) not in s for s in pr["sheets"]) and str(C) not in pr["user"]
           and NAME[sid] not in pr["user"], f"{NAME[sid]}: sheets reach the model under neutral names (no kit path, no file name)")
    if sid.startswith("i-"):
        report("quokka" not in pr["user"].lower() and "first words" not in pr["user"], "inspo prompt carries no transcript words")
(OUT / "timings.json").write_text(json.dumps(timings))
# portrait sheets: frame-area tiles (270x480) with the label in a strip below; cites and the zone grid share learn.zone_rect
from PIL import Image
a_id = ID["style-a"]
sheet = Image.open(SHARED / a_id / "sheets" / f"{a_id}-01.jpg").convert("RGB")
report(sheet.size == (810, 3 * (480 + 36)), f"portrait source: 3x3 tiles of 270x480 + a 36 px label strip ({sheet.size})")
k = items[a_id]["frames"].index(4.0)  # t 4.0: caption at zone 8, the hook title gone
def frac(box, test):
    px = sheet.crop(tuple(round(v) for v in box)).getdata()
    return sum(1 for q in px if test(q)) / max(1, len(px))
white = lambda q: min(q) > 215  # noqa: E731
yellow = lambda q: q[0] > 220 and q[1] > 200 and q[2] < 60  # noqa: E731
z = {zz: frac(L.zone_rect(k, zz, 540, 960), white) for zz in range(1, 10)}
report(max(z, key=z.get) == 8 and z[8] > 0.02 and all(z[zz] < 0.005 for zz in (1, 2, 3, 4, 6)),
       f"portrait zone mapping: the fixture's zone-8 caption lands in learn.zone_rect zone 8 of tile {k + 1} ({ {kk: round(v, 3) for kk, v in z.items()} })")
x0, y0, x1, y1 = L.zone_rect(k, 1, 540, 960)
_, _, x3, _ = L.zone_rect(k, 3, 540, 960)
report(frac((x0, y0, x3, y1), yellow) == 0 and frac((x0, (k // 3) * 516 + 480, x3, (k // 3) * 516 + 516), yellow) > 0.0005,
       "portrait: the id/time label sits in the strip below the frame, none of it over zones 1-3")
for name, tr in truth.items():
    m = json.loads((SHARED / tr["id"] / "measure.json").read_text())
    cuts = m["cuts"]
    report(len(cuts) == len(tr["cuts_s"]) and all(abs(a - b) <= 0.1 for a, b in zip(cuts, tr["cuts_s"])),
           f"FM12 {name}: {len(cuts)} cuts within 0.1 s of {len(tr['cuts_s'])} rendered")
    b = [0.0] + [float(x) for x in tr["cuts_s"]] + [float(tr["duration_s"])]
    avg = sum(y - x for x, y in zip(b, b[1:])) / (len(b) - 1)
    report(abs(m["shot_s"]["avg"] - avg) <= 0.1, f"{name}: shot avg {m['shot_s']['avg']} within 0.1 s of {avg:.2f}")
    report(close(m["loudness"]["i_lufs"], tr["lufs"], 1.0), f"{name}: loudness {m['loudness']['i_lufs']} LUFS within 1 LU of {tr['lufs']}")
    wins = m.get("audio_windows") or [[0, tr["duration_s"]]]
    sp = sum(max(0.0, min(e, s0 + ln) - max(s, s0)) for s, e in tr["speech_spans"] for s0, ln in wins)
    want = 100 * sp / sum(ln for _, ln in wins)
    report(abs(m["speech_pct"] - want) <= 10, f"{name}: speech share {m['speech_pct']} % within 10 points of {want:.1f} %")
    report(m["music_likely"] == tr["music"], f"{name}: music bed {'found' if tr['music'] else 'not found'} (music_pct {m['music_pct']})")
ml = json.loads((SHARED / ID["style-long"] / "measure.json").read_text())
report(len(ml["audio_windows"]) == 4 and sum(w[1] for w in ml["audio_windows"]) <= 480
       and len(list((SHARED / ID["style-long"] / "transcript").glob("vo-*.json"))) == 4,
       f"FM41 the 12-min clip is transcribed as 4 windows, {sum(w[1] for w in ml['audio_windows'])} s <= 8 min")
tm = json.loads((SHARED / ID["style-long"] / "timing.json").read_text())
est = tm["transcribe_s"] + 5 * (tm["measure_s"] - tm["transcribe_s"])  # audio is capped at 8 min at any length; video passes scale
report(est <= 900, f"FM41 12-min clip measured in {tm['measure_s']} s ({tm['transcribe_s']} s WhisperX); a 60-min one extrapolates to {est / 60:.1f} min <= 15")
copy = T / "changed.mp4"
shutil.copyfile(FX / "past/style-a.mp4", copy)
with open(copy, "r+b") as f:
    f.seek(200); f.write(b"\x00\x01")
report(L.board_id("past", copy) != ID["style-a"], "FM13 changed bytes = a new id = a new LEARN folder (no stale transcript)")

# --record: refusals first (one invalid answer = second_look; the valid one then lands)
a = answer("style-a.json")
bad_cite = json.loads(json.dumps(a)); bad_cite["captions"]["frames"] = [{"sheet": 9, "tile": 1}]
r = learn(C, "--record", ID["style-a"], put(bad_cite))
report(r.returncode == 1 and "past the 20 sampled frames" in r.stderr, "FM18 a cite outside the sampled frames is refused")
c_bad = answer("style-c.json") | {"text_seen": ["THEIR CAPTION"]}
r = learn(C, "--record", ID["style-c"], put(c_bad))
report(r.returncode == 1 and "text_seen" in r.stderr, "FM15 an inspo answer carrying text_seen is refused")
fn = json.loads(json.dumps(a)); fn["font"]["name"] = "Helvetica Neue"
r = learn(C, "--record", ID["style-b"], put(fn))
report(r.returncode == 1, "FM14 a free-text font field is refused by the schema")
for name in ("style-a", "style-b", "style-short"):
    r = learn(C, "--record", ID[name], put(answer(f"{name}.json")))
    report(r.returncode == 0, f"--record {name} with the frozen answer validates ({r.stdout.strip() or r.stderr.strip()[-200:]})")
report("run --synth now (first rules)" in r.stdout, "after min(3, total) sources the run says: synth the first rules")

def synth(c, base, name_or_obj):
    obj = answer(name_or_obj) if isinstance(name_or_obj, str) else name_or_obj
    r = learn(c, "--synth", "--base", base, "--answer", put(obj), check=True)
    lj = json.loads((c / "styles" / base / "learned.json").read_text()) if r.returncode == 0 else None
    log = json.loads((SHARED / f"log/synth-{base}.json").read_text()) if r.returncode == 0 else None
    return r, lj, log

board = answer("synth.board.json")
first3 = {ID["style-a"], ID["style-b"], ID["style-short"]}
part = {"items": []}
for it in board["items"]:
    ev = [e for e in it["evidence"] if e["id"] in first3]
    if ev:
        part["items"].append(it | {"evidence": ev, "seen_n": len({e["id"] for e in ev}), "of_n": 3})
r, lj, log = synth(C, "talking-head", part)
partial_rules = {x["key"]: x for x in (lj or {}).get("rules", [])}
report(r.returncode == 0 and lj["partial"] is True and "still studying 2 more" in r.stdout, f"first --synth after 3 sources writes partial: true ({r.stdout.strip()[-90:]})")
report(not json.loads((C / "config.json").read_text()).get("style_pending") and json.loads((C / "config.json").read_text()).get("keep") == 1,
       "style_pending cleared by --synth, other config keys kept")

# approve through the portal (lane A's rule_ok on main: child stylecfg.load, user layer write)
import urllib.error, urllib.request
def http(url, method="GET", body=None):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"} if body is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)
def jget(url):
    s, b, _ = http(url)
    return json.loads(b) if s == 200 else {}
def start(job, work, env, tag):
    """The real portal server (shipped: portal/scripts/portal_server.py) on 127.0.0.1, its URL file in the temp dir."""
    url = work / f"{tag}.url"
    p = subprocess.Popen([sys.executable, str(SKILL.parent / "portal/scripts/portal_server.py"), str(job), str(url)], env=env,
                         stdout=open(work / f"{tag}.log", "w"), stderr=subprocess.STDOUT)
    for _ in range(200):
        if url.exists() and url.read_text().strip():
            return p, url.read_text().strip()
        if p.poll() is not None:
            break
        time.sleep(0.1)
    return p, None
job = T / "portal-job"; (job / "edit").mkdir(parents=True); (job / "input").mkdir(); (job / "input/manifest.json").write_text('{"clips": []}')
penv = {**os.environ, "VE_CONFIG": str(C), "HOME": str(T)}
def approve(key, style="talking-head"):
    p, url = start(job, T, penv, tag=f"srv-{time.time_ns()}")
    try:
        base, tok = url.split("/?t=")
        v = jget(f"{base}/api/stuff?t={tok}")
        st = next(x for x in v["learned"] if x["style"] == style)
        s, b, _ = http(f"{base}/api/stuff/rule_ok?t={tok}", "POST", {"style": style, "key": key, "sha": st["sha"]})
        v = jget(f"{base}/api/stuff?t={tok}")
        return s, b, {r["key"]: r["approved"] for x in v["learned"] if x["style"] == style for r in x["rules"]}
    finally:
        p.terminate(); p.wait()
s, b, appr = approve("caption-font")
layer = json.loads((C / "styles/talking-head.json").read_text())
report(s == 200 and layer["text"]["caption"]["font"] == "assets/fonts/Montserrat/Montserrat[wght].ttf" and appr.get("caption-font"),
       f"rule_ok through the portal lands caption-font in the user layer ({s} {b[:80]})")

for name in ("style-long", "style-c"):
    r = learn(C, "--record", ID[name], put(answer(f"{name}.json")))
    report(r.returncode == 0, f"--record {name} validates ({'second_look cleared' if name == 'style-c' else 'ok'})")
report("run --synth now (final)" in r.stdout, "after the last source the run says: final synth")
pr = learn(C, "--synth", "--base", "talking-head").stdout
low = pr.lower()
hits = [w for w in ("quokka", "marmalade", "zeppelin", "tangerine", "style-c", "synthetic caption three", "inspo/") if w in low]
hits += [w for w in ("WATERMARK",) if w in pr]  # the inspo clip's on-screen text (the schema's own word is lowercase)
hits += [n_ for n_ in truth if n_ in pr]
report(not hits, f"FM20b the rendered synth prompt has no inspo words, file names or text (hits: {hits})")
(OUT / "synth-prompt.txt").write_text(pr)

r, lj, log = synth(C, "talking-head", "synth.board.json")
exp = expected["synth.board.json"]
report(r.returncode == 0 and lj["partial"] is False, "final --synth clears partial")
got = {x["key"]: x for x in lj["rules"]}
for key, e in exp["rules"].items():
    g = got.get(key)
    ok = g is not None and g["from"] == e["from"] and g["seen"] == e["seen"]
    for pth, val in (e.get("patch") or {}).items():
        gv = (g or {}).get("patch", {}).get(pth)
        ok = ok and (abs(gv - val) <= expected["tol"] if isinstance(val, (int, float)) and isinstance(gv, (int, float)) else gv == val)
    ok = ok and all(k in (g or {}).get("patch", {}) for k in e.get("patch_keys", []))
    report(ok, f"board {key}: from {e['from']}, '{e['seen']}', patch as frozen ({(g or {}).get('from')}, {(g or {}).get('seen')}, {(g or {}).get('patch')})")
report(set(got) == set(exp["rules"]), f"board: exactly the frozen rules ({sorted(got)})")
report(all(k in {x['key'] for x in lj['notes']} for k in exp["notes"]), f"board notes include {exp['notes']}")
report(all(p in P.PATCHABLE[x["key"]]["paths"] for x in lj["rules"] for p in x["patch"]), "FM17 every patch path is a PATCHABLE path of its key")
cl = got["caption-look"]
report(all(f["file"].startswith(ID["style-a"]) or f["file"].startswith(ID["style-b"]) for f in cl["frames"]), "caption-look cites no frame of the watermarked inspo")
for x in lj["rules"]:
    for f in x["frames"]:
        pth = (SHARED / f["file"]).resolve()
        ok = pth.is_file() and pth.is_relative_to(SHARED.resolve()) and f["file"].split("/")[0] == Path(f["file"]).name.rsplit("-", 1)[0]
        tsampled = f["t"] in items[f["file"].split("/")[0]]["frames"]
        if not (ok and tsampled):
            report(False, f"FM18 {x['key']} frame {f['file']} is a sampled frame under LEARN/<id>/")
report(True, "FM18 every cited frame file exists under LEARN/<id>/frames and is a sampled time")
lc = json.loads((SHARED / ID["style-long"] / "learn.json").read_text())["captions"]["frames"]
late = [L.cite_t(items[ID["style-long"]]["frames"], c["sheet"], c["tile"]) for c in lc]
report(any(t_ and t_ > 480 for t_ in late), f"the 12-min clip's late zone change (480 s) is on a cited frame (cites map to {late} s)")
pac = got["pacing"]["patch"]
report(pac["pacing.avg_shot_s"][0] <= pac["pacing.avg_shot_s"][1] <= pac["pacing.max_shot_s"], f"pacing values are ordered ({pac})")
report(all(len({e['id'] for e in it['evidence']}) <= it["seen_n"] for it in board["items"]) and all(g["confidence"] <= 1 for g in lj["rules"]), "FM20 seen agrees with the evidence")
pf, ff = partial_rules.get("caption-font", {}), got.get("caption-font", {})
same = lambda r_: {k: r_.get(k) for k in ("key", "patch", "grade")}  # noqa: E731
report(pf and pf["seen"] != ff["seen"] and same(pf) == same(ff),
       f"FM39 partial (3 sources) -> final (5): caption-font's seen changed ({pf.get('seen')} -> {ff.get('seen')}), its key/patch/grade did not")
s, b, appr = approve("caption-case")
report(s == 200 and appr.get("caption-case") and appr.get("caption-font") is True,
       "FM39 the final synth keeps the approval of the unchanged caption-font rule (rule hash over key/patch/grade: lane A, PR #18)")
r, lj2, _ = synth(C, "talking-head", "synth.board.json")
_, _, appr = approve("caption-look")
report(appr.get("caption-case") is True, "FM39 a re-synth whose rule did not change keeps its approval")
rev = answer("synth.board.json")
for it in rev["items"]:
    if it["key"] == "caption-case":
        it["fields"] = {"captions": {"case": "sentence"}}
synth(C, "talking-head", rev)
_, _, appr = approve("caption-look")
report(appr.get("caption-case") is False, "a revised rule shows as not approved")
synth(C, "talking-head", "synth.board.json")

r, lj, log = synth(C, "talking-head", "synth.refusals.json")
exp = expected["synth.refusals.json"]
report(r.returncode == 0 and not lj["rules"], f"refusals: no rule survives ({[x['key'] for x in lj['rules']]})")
for key, why in exp["refused"].items():
    report(log["refused"].get(key, "").startswith(why), f"refused {key}: {why} (got {log['refused'].get(key)})")
report(all(f"refused {k}" in r.stderr for k in exp["refused"]), "every refusal is logged by name and the run continued")

# the layer through stylecfg at both formats + a job override; and the voiceover-short base
synth(C, "talking-head", "synth.board.json")
s, b, _ = approve("caption-position"); approve("caption-size"); approve("caption-lines"); approve("caption-look"); approve("pacing")
for base in ("talking-head", "voiceover-short"):
    rr, lj, _ = synth(C, base, "synth.board.json")
    report(rr.returncode == 0 and all(base in P.PATCHABLE[x["key"]]["bases"] for x in lj["rules"]), f"{base}: learned.json written, only its own keys")
vs = json.loads((C / "styles/voiceover-short/learned.json").read_text())
report(next(x for x in vs["rules"] if x["key"] == "caption-size")["patch"]["capcut.size.caption"] == 7.0, "voiceover-short CapCut size = its own ratio (7/46) x 46")
def load(base, fmt, what, jobdir=None):
    code = ("import json,sys; sys.path.insert(0,sys.argv[1]); import stylecfg; s=stylecfg.load(sys.argv[2], job=sys.argv[4] or None, fmt=sys.argv[3])\n"
            "for k in sys.argv[5].split('.'): s=s[k]\nprint(json.dumps(s))")
    r = subprocess.run([sys.executable, "-c", code, str(HERE), base, fmt, str(jobdir or ""), what], env=dict(os.environ, VE_CONFIG=str(C)),
                       capture_output=True, text=True)
    return json.loads(r.stdout) if r.returncode == 0 else r.stderr.strip()[-200:]
report(load("talking-head", "vertical", "text.caption.y") == -0.42 and load("talking-head", "youtube", "text.caption.y") == -0.72,
       "FM25 talking-head with the learned layer: vertical -0.42, youtube keeps -0.72")
report(load("talking-head", "vertical", "text.caption.cap_px") == 46, "the approved caption size lands (46 px)")
jd = T / "job-ov"; (jd / "input").mkdir(parents=True); (jd / "input/style_overrides.json").write_text('{"text": {"caption": {"cap_px": 52}}}')
report(load("talking-head", "vertical", "text.caption.cap_px", jd) == 52 and load("talking-head", "youtube", "text.caption.cap_px", jd) == 52,
       "a job style_overrides.json still wins over the learned layer at both formats")
for base in ("talking-head", "voiceover-short"):
    for fmt in ("vertical", "youtube"):
        v = load(base, fmt, "canvas.frame")
        report(isinstance(v, list), f"stylecfg.load('{base}', {fmt}) passes with the learned layer ({v})")

# preview stills: the real renderer, effective style, after approval (FM 26)
frame = SHARED / ID["style-a"] / "frames" / f"{ID['style-a']}-1.0.jpg"
def stills(base):
    r = subprocess.run([sys.executable, str(HERE / "preview_still.py"), base, str(frame), str(C / "styles" / base / "preview")],
                       env=dict(os.environ, VE_CONFIG=str(C)), capture_output=True, text=True)
    return {l.split()[1]: list(map(int, l.split()[2:])) for l in r.stdout.splitlines() if l.startswith("ink_bbox:")}, r
bb, r = stills("talking-head")
W_, H_ = 1080, 1920
cb = bb.get("caption")
safe = (W_ * 0.06, H_ * 0.125, W_ * 0.87, H_ * 0.75)
report(cb and W_ / 3 <= (cb[0] + cb[2]) / 2 <= 2 * W_ / 3 and (cb[1] + cb[3]) / 2 >= 2 * H_ / 3 and cb[0] >= safe[0] and cb[2] <= safe[2] and cb[1] >= safe[1] and cb[3] <= safe[3],
       f"preview caption.png: glyph bbox centred in zone 8 and inside the safe rect ({cb}; {r.stderr.strip()[-150:]})")
report((C / "styles/talking-head/preview/caption.png").is_file() and (C / "styles/talking-head/preview/hook-title.png").is_file(), "caption.png and hook-title.png written")
shutil.copyfile(C / "styles/talking-head/preview/caption.png", OUT / "preview-talking-head-caption.png")
shutil.copyfile(C / "styles/talking-head/preview/hook-title.png", OUT / "preview-talking-head-hook-title.png")
bb, _ = stills("voiceover-short")
before = bb.get("caption")
report(before and H_ / 3 <= (before[1] + before[3]) / 2 <= 2 * H_ / 3, f"FM26 voiceover-short before approval: the caption still shows the starter's middle zone ({before})")
shutil.copyfile(C / "styles/voiceover-short/preview/caption.png", OUT / "preview-voiceover-short-before.png")
approve("caption-position", "voiceover-short"); approve("caption-case", "voiceover-short")
bb, _ = stills("voiceover-short")
after = bb.get("caption")
report(after and (after[1] + after[3]) / 2 >= 2 * H_ / 3 and after[3] <= safe[3], f"FM26 after approving caption-position the still is re-made with the approved layer (zone 8: {after})")
shutil.copyfile(C / "styles/voiceover-short/preview/caption.png", OUT / "preview-voiceover-short-after.png")

# ---------------- one video, a 6 s clip, an inspo-only board (FM 40-42)
for tag, names, ans in (("one", ["style-a"], "synth.one-video.json"), ("short", ["style-short"], "synth.short-clip.json"),
                        ("inspo", ["style-c"], "synth.inspo-only.json")):
    c = cfg(tag, names)
    b = json.loads(learn(c, "--begin", check=True).stdout)
    report(b["first_synth_after"] == 1 and b["sources"][0]["state"] == "done",
           f"{tag}: a 1-video board synthesizes as soon as that one is studied (reused from LEARN: {b['sources'][0]['state']})")
    if tag == "inspo":
        report("pacing comes from your own posts" in b.get("note", ""), "FM42 inspo-only: the run says pacing comes from your own posts")
    r, lj, log = synth(c, "talking-head", ans)
    exp = expected[ans]
    got = {x["key"]: x for x in (lj or {}).get("rules", [])}
    for key, e in exp["rules"].items():
        g = got.get(key)
        ok = g is not None and g["from"] == e["from"] and g["seen"] == e["seen"]
        for pth, val in (e.get("patch") or {}).items():
            gv = (g or {}).get("patch", {}).get(pth)
            ok = ok and (all(abs(x - y) <= expected["tol"] for x, y in zip(gv, val)) if isinstance(val, list) and isinstance(gv, list)
                         else abs(gv - val) <= expected["tol"] if isinstance(val, (int, float)) and isinstance(gv, (int, float)) else gv == val)
        report(ok, f"{tag} {key}: from {e['from']}, '{e['seen']}', patch as frozen ({(g or {}).get('seen')}, {(g or {}).get('patch')})")
    report(set(got) == set(exp["rules"]), f"{tag}: exactly the frozen rules ({sorted(got)})")
    report(all(x["confidence"] <= exp["confidence_max"] for x in got.values()), f"{tag}: every confidence <= {exp['confidence_max']}")
    report(all(x["seen"] == "From 1 video" for x in got.values()), f"{tag}: every rule labelled 'From 1 video' (none hidden)")
    report(all(k in {x["key"] for x in lj["notes"]} for k in exp["notes"]), f"{tag}: notes include {exp['notes']}")
    for key, why in exp["refused"].items():
        report(log["refused"].get(key, "").startswith(why), f"{tag}: refused {key}: {why} (got {log['refused'].get(key)})")
    if tag == "inspo":
        report(not any(k in got for k in ("pacing", "series", "colour")) and all(x["from"] == "inspo" for x in got.values()),
               "FM42 inspo-only: caption rules only, each 'Borrowed', no pacing/series/colour")

# ---------------- band, fonts, kit font and colour, grade (lane 0 band requirement, FM 19, 23, 24, 35)
c = cfg("kit", ["style-a", "style-b", "style-c"], fonts=["Brand-Bold.ttf"], colours=["#E9C46A", "#F4D35E"])
learn(c, "--begin", check=True)
A, B_, CC = ID["style-a"], ID["style-b"], ID["style-c"]
def item(key, ev, fields, kind="rule", seen=None):
    return {"key": key, "kind": kind, "seen_n": seen or len(set(ev)), "of_n": 3, "confidence": 0.7, "rule": f"{key} test.",
            "evidence": [{"id": i, "sheet": 1, "tile": 4} for i in ev], "fields": fields}
band = {"items": [item("caption-lines", [A, B_], {"captions": {"lines_max": 3, "words_per_line": [1, 2]}}),
                  item("caption-position", [A, B_], {"captions": {"zone": 8}}),
                  item("hook-title", [A, B_], {"hook": {"zone": 8, "size_class": "xl", "title_case": "upper"}}),
                  item("colour", [A, B_], {}),
                  item("caption-font", [CC], {"font": {"class": "condensed-sans", "weight": "bold", "italic": False}}, seen=2),
                  item("caption-look", [A, B_], {"captions": {"colour_class": "yellow", "stroke": "thin", "shadow": "hard"}})]}
r, lj, log = synth(c, "talking-head", band)
got = {x["key"]: x for x in lj["rules"]}
report(log["refused"].get("caption-lines", "").startswith("3 lines at 40 px"), f"3 lines at the lowest zone at 40 px (> 39.4) is refused ({log['refused'].get('caption-lines')})")
report(log["refused"].get("hook-title", "").startswith("3 lines at 128 px"), f"a 128 px hook at the lowest zone leaves the band: refused ({log['refused'].get('hook-title')})")
report("caption-position" in got, "the position rule itself survives the band check")
report(got.get("colour", {}).get("grade") is True and got["colour"]["patch"] == {"colour.grade": "match"}, "FM19 a colour rule from 2 own posts carries grade: true")
f = got.get("caption-font", {}).get("patch", {})
report(f.get("text.caption.font") == "kit:fonts/Brand-Bold.ttf" and "text.caption.variation" in f and f["text.caption.variation"] is None
       and "fonts.capcut_kinds.caption" not in f,
       f"FM35 kit font first, even from an inspo source; bold = no CapCut block ({f})")
look = got.get("caption-look", {})
report(look.get("patch", {}).get("text.caption.color") == "#F4D35E" and "#F4D35E" in look.get("rule", ""),
       f"yellow lands on the creator's own kit colour within dE 20 (#F4D35E, 13.1; #E9C46A is 25.8 away), named in the rule ({look.get('rule')})")
small = {"items": [item("caption-lines", [A, B_], {"captions": {"lines_max": 3, "words_per_line": [1, 2]}}),
                   item("caption-size", [A, B_], {"captions": {"size_class": "xs"}}),
                   item("caption-font", [A, B_], {"font": {"class": "grotesk", "weight": "medium", "italic": False}})]}
c2 = cfg("nokit", ["style-a", "style-b", "style-c"])
learn(c2, "--begin", check=True)
r, lj, log = synth(c2, "talking-head", small)
got = {x["key"]: x for x in lj["rules"]}
report("caption-lines" in got and "caption-size" in got, f"3 lines at xs 28 px (< 39.4) stays in the band ({sorted(got)}, {log['refused']})")
f = got.get("caption-font", {}).get("patch", {})
report(f.get("text.caption.font") == "assets/fonts/Geist/Geist-Variable.ttf" and f.get("text.caption.variation") == "Medium"
       and f.get("fonts.capcut_kinds.caption", {}).get("path", "").endswith("CapCutSansText-Medium.otf"), f"FM24 medium weight -> Geist Medium + the CapCut Medium block ({f})")
cond = {"items": [item("caption-font", [A, B_], {"font": {"class": "condensed-sans", "weight": "bold", "italic": False}})]}
r, lj, _ = synth(c2, "talking-head", cond)
f = lj["rules"][0]["patch"]
report(f == {"text.caption.font": "assets/fonts/Oswald/Oswald-Bold.ttf", "text.caption.variation": None}, f"FM23 static Oswald: variation null ({f})")
r = subprocess.run([sys.executable, "-c", "import sys,json; sys.path.insert(0,sys.argv[1]); import stylecfg; stylecfg.fonts_ok({'text': {'caption': json.loads(sys.argv[2])}}, 't')",
                    str(HERE), json.dumps({k.rsplit('.', 1)[1]: v for k, v in f.items()})], env=dict(os.environ, VE_CONFIG=str(c2)), capture_output=True, text=True)
report(r.returncode == 0, f"FM23 the mapped static face passes fonts_ok ({r.stderr.strip()[-120:]})")

# a failed source is not counted (FM 22)
c3 = cfg("failed", ["style-a", "style-b"])
(SHARED / B_ / "learn.json").rename(SHARED / B_ / "learn.json.keep")
b = json.loads(learn(c3, "--begin", check=True).stdout)
learn(c3, "--prep", B_, check=True)
learn(c3, "--record", B_, put({"nope": 1})); learn(c3, "--record", B_, put({"nope": 1}))
st = run_of(b["run"])["clips"]  # --prep / --record by run id land in this run's file (FM68)
one = answer("synth.one-video.json")
r, lj, _ = synth(c3, "talking-head", one)
report(st[B_] == "failed" and st[A] == "done" and [s["id"] for s in lj["sources"]] == [A] and all(x["seen"] == "From 1 video" for x in lj["rules"]),
       f"FM22 a failed source is not counted in of_n ({st[B_]}; sources {len(lj['sources'])})")
(SHARED / B_ / "learn.json.keep").rename(SHARED / B_ / "learn.json")
# ---------------- enoch P1-P3 probes
def strict(path):
    def bad_const(x):
        raise ValueError(f"non-finite {x}")
    return json.loads(Path(path).read_text(), parse_constant=bad_const)
cfgs = C
k = json.loads((FX / "kit.json").read_text())
(C / "kit/main/kit.json").write_text(json.dumps({"past": [r_ for r_ in k["past"] if Path(r_["file"]).stem in ("style-a", "style-b", "style-long")], "inspo": []}))
for nm in ("style-a", "style-b", "style-long"):
    (SHARED / ID[nm] / "learn.json").unlink(missing_ok=True)
learn(C, "--begin", "--force", check=True)
for nm in ("style-a", "style-b", "style-long"):
    a_ = answer(f"{nm}.json")
    a_["text_seen"] = a_["text_seen"] + ["SEE YOU NEXT TIME"]
    r = learn(C, "--record", ID[nm], put(a_))
    report(r.returncode == 0, f"series board: --record {nm} with a shared on-screen phrase")
ser = {"items": [{"key": "series", "kind": "rule", "seen_n": 3, "of_n": 3, "confidence": 0.8, "rule": "Every video ends on the same sign-off.",
                  "evidence": [{"id": ID[nm], "sheet": 1, "tile": 1} for nm in ("style-a", "style-b", "style-long")],
                  "fields": {"text_seen": ["SEE YOU NEXT TIME"]}}]}
r, lj, log = synth(C, "talking-head", ser)
sr = {x["key"]: x for x in (lj or {}).get("rules", [])}.get("series")
report(r.returncode == 0 and sr and sr["patch"].get("series_phrase") == "see you next time",
       f"P1 a series rule from 3 own posts lands (series_phrase: '_' in the first path segment; rc {r.returncode} {r.stderr.strip()[-200:]})")
s, b, appr = approve("series") if sr else (0, b"", {})
lay = json.loads((C / "styles/talking-head.json").read_text()) if (C / "styles/talking-head.json").is_file() else {}
report(s == 200 and appr.get("series") and lay.get("series_phrase") == "see you next time",
       f"P1 the series rule approves through rule_ok and lands series_phrase in the layer (needs lane A's '_' fix, #18; {s} {b[:120]})")
good = (C / "styles/talking-head/learned.json").read_text()
nan_ans = put(None)
Path(nan_ans).write_text(json.dumps(ser).replace('"confidence": 0.8', '"confidence": NaN'))
r = learn(C, "--synth", "--base", "talking-head", "--answer", nan_ans)
report(r.returncode != 0 and "non-finite" in r.stderr, f"P1 a NaN confidence in the synth answer is refused ({r.stderr.strip()[-120:]})")
Path(nan_ans).write_text(json.dumps(ser).replace('"confidence": 0.8', '"confidence": 1e999'))
r = learn(C, "--synth", "--base", "talking-head", "--answer", nan_ans)
report(r.returncode != 0 and "non-finite" in r.stderr, "P1 an overflowing number (1e999 -> inf) is refused too")
try:
    strict(C / "styles/talking-head/learned.json"); ok = (C / "styles/talking-head/learned.json").read_text() == good
except ValueError as ex:
    ok = False
report(ok, "P1 learned.json is still the last valid file and parses with a strict (no NaN/Infinity) parser")
rec = answer("style-a.json"); rec_p = put(None)
Path(rec_p).write_text(json.dumps(rec).replace('"zone": 8', '"zone": NaN', 1))
learn(C, "--begin", "--force", check=True)
(SHARED / ID["style-a"] / "learn.json").unlink(missing_ok=True)
learn(C, "--begin", "--force", check=True)
r = learn(C, "--record", ID["style-a"], rec_p)
report(r.returncode != 0 and "non-finite" in r.stderr, f"P1 --record refuses a non-finite number in an answer ({r.stderr.strip()[-100:]})")
learn(C, "--record", ID["style-a"], put(answer("style-a.json")))
for f in list(SHARED.glob("*/learn.json")) + list(SHARED.glob("*/measure.json")) + list((C / "styles").glob("*/learned.json")):
    try:
        strict(f)
    except ValueError:
        report(False, f"P1 {f.name} parses strictly")
report(True, "P1 every learn.json, measure.json and learned.json parses with a strict parser")
# homoglyph / fullwidth / zero-width font names (FM 14 hardening)
for txt, what in (("Set the captions in \u0397elvetica.", "Greek Eta"), ("Set the captions in \u041delvetica.", "Cyrillic En"),
                  ("Set the captions in \uff28\uff45\uff4c\uff56\uff45\uff54\uff49\uff43\uff41.", "fullwidth"),
                  ("Set the captions in Hel\u200bvetica.", "zero-width space"), ("Set the captions in G\u043et\u04bbam.", "Cyrillic o/h")):
    it_ = {"key": "caption-case", "kind": "rule", "seen_n": 3, "of_n": 3, "confidence": 0.7, "rule": json.loads(f'"{txt}"'),
           "evidence": [{"id": ID["style-a"], "sheet": 1, "tile": 4}], "fields": {"captions": {"case": "upper"}}}
    r, lj, log = synth(C, "talking-head", {"items": [it_]})
    report(r.returncode == 0 and (log or {}).get("refused", {}).get("caption-case") == "font name in rule text",
           f"P3 FM14 a font name written with {what} is refused ({(log or {}).get('refused')})")
# INSPO_BANNED stays as defence in depth: today every key that can patch a banned path is past_only, so it never fires; the probe
# drops colour's past_only in-process and shows the second gate still refuses an inspo-derived colour.* patch
import copy as _copy
saved = _copy.deepcopy(L.P.PATCHABLE["colour"])
L.P.PATCHABLE["colour"]["past_only"] = False
L.P.PATCHABLE["colour"].pop("min_past_sources", None)
fake = {CC: {"kind": "inspo", "name": "x", "note": "", "frames": [0.0], "measure": {"duration_s": 20.0},
             "learn": {"text_seen": [], "identity": {"watermark_or_logo": False, "handle_on_screen": False, "series_lockup": False}}}}
try:
    _, rf = L.synth("talking-head", {"items": [{"key": "colour", "kind": "rule", "seen_n": 1, "of_n": 1, "confidence": 0.5, "rule": "Warm look.",
                                                 "evidence": [{"id": CC}], "fields": {}}]}, None, fake, False)
except SystemExit as ex:
    rf = {"_exit": str(ex)}
finally:
    L.P.PATCHABLE["colour"] = saved
report(rf.get("colour") == "inspo rule patches a banned path", f"P3 INSPO_BANNED refuses an inspo colour.* patch if a key ever loses past_only ({rf})")
# leases: --prep renews the in-session lease while it measures (FM 21/41), so a long source never loses the run
short = {"VE_LEARN_LEASE_S": "1.5"}
learn(C, "--begin", "--force", check=True, env=short)
for f in [SHARED / ID["style-b"] / "measure.json", SHARED / ID["style-b"] / "learn.json", *(SHARED / ID["style-b"] / "sheets").glob("*.jpg")]:
    f.unlink(missing_ok=True)
rid = json.loads(learn(C, "--begin", "--force", check=True, env=short).stdout)["run"]
lease0 = run_of(rid)["lease_until"]
t1 = time.time()
r = learn(C, "--prep", ID["style-b"], env=short)
took = time.time() - t1
lease1 = run_of(rid)["lease_until"]
report(took > 3 and lease1 - lease0 > took - 1, f"P2 --prep renews the lease while it measures ({took:.1f} s prep moved lease_until by {lease1 - lease0:.1f} s)")
r = learn(C, "--record", ID["style-b"], put(answer("style-b.json")), env=short)
report(r.returncode == 0, f"P2 after a {took:.1f} s --prep under a 1.5 s lease the run is still open: --record rc {r.returncode} {r.stderr.strip()[-80:]}")
print(f"learner: {n - bad} passed, {bad} failed")
PYEOF
fi

grep -c '^PASS' "$OUT/results.txt" | sed 's/^/TOTAL PASS /'
grep -c '^FAIL' "$OUT/results.txt" | sed 's/^/TOTAL FAIL /'
if grep -q '^FAIL' "$OUT/results.txt"; then echo "E2E LEARN FAIL"; exit 1; fi
echo "E2E LEARN PASS"
