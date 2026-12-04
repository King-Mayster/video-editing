#!/usr/bin/env bash
# E2E for the short route (9:16, voiceover-led) on the synthetic fixture (fixtures/synthetic-short): no real footage, nothing
# downloaded once WhisperX's models are cached. Runs the same in the source repo and in an installed copy.
#   e2e_vo_short.sh                       # job <data>/projects/synthetic-short-e2e, rebuilt; style = short_style in config.json
#   E2E_STYLE=<name> e2e_vo_short.sh      # pass --style <name> instead
#   KEEP=1 e2e_vo_short.sh                # reuse that job's media + transcripts
# Steps: fixture media -> WhisperX (--vo) -> anchors resolved -> assemble_short (per-shot pacing) -> render -> canvas, frame
# count, lockup text, loudness -> CapCut draft into a TEMP store (symlinks to the real store, never written) -> verify_draft.
# Exit: 0 PASS; 1 a check failed; 3 everything up to the draft passed, no CapCut store on this Mac (draft skipped).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PY="${VE_PY:-${VE_PYTHON:-}}"  # VE_PYTHON: set by `ve run` (the data-dir Python)
for c in "$HERE/../../../../.venv/bin/python" "${VE_HOME:-$HOME/VideoEditor}/.venv/bin/python"; do
  [ -n "$PY" ] || { [ -x "$c" ] && PY="$c"; } || true
done
[ -n "$PY" ] || { echo "E2E FAIL: no Python venv (repo .venv or \$VE_HOME/.venv); run: ${VE_CLI:-ve} doctor --fix" >&2; exit 1; }
export VE_PYTHON="$PY"  # transcribe.sh runs on this Python, never on the python3 on PATH
env_() { "$PY" -c "import sys; sys.path.insert(0, sys.argv[1]); import userenv; print(userenv.$1)" "$HERE"; }
DATA="$(env_ DATA)"; DRAFTS="$(env_ DRAFTS)"; CLI="$(env_ CLI)"
FXS="$HERE/../fixtures/synthetic-short"
JOB="$DATA/projects/synthetic-short-e2e"; OUT="$JOB/out"
step() { echo; echo "== $*"; }
fail() { echo "E2E FAIL: $*" >&2; exit 1; }
[ -n "${KEEP:-}" ] || rm -rf "$JOB"
mkdir -p "$OUT"

step "1  synthetic media (say + lavfi)"
"$PY" "$FXS/make_fixture.py" "$JOB"
step "2  WhisperX (--vo)"
bash "$HERE/transcribe.sh" "$JOB" --vo
"$PY" "$FXS/make_fixture.py" "$JOB" --resolve

step "3  assemble_short -> edl.json + pacing.json"
"$PY" "$HERE/assemble_short.py" "$JOB" ${E2E_STYLE:+--style "$E2E_STYLE"} | tee "$OUT/assemble.txt"
"$PY" - "$JOB" <<'PYEOF'
import json, sys
from pathlib import Path
p = json.loads((Path(sys.argv[1]) / "edit/pacing.json").read_text())
# episode-level aggregates (duration, average shot) mean nothing on a ~20 s fixture; per-shot rules still apply
bad = [v for v in p["violations"] if not v.startswith(("duration ", "average shot "))]
sys.exit(f"E2E FAIL: pacing violations {bad}") if bad else print(f"pacing ok per shot ({p['shots']} shots, {p['raw_beats']} raw, {p['sfx']} sfx, {p['memes']} meme)")
PYEOF

step "4  render"
rm -rf "$JOB/work/e2e.mp4" "$JOB/work/e2e.parts"
"$PY" "$HERE/render.py" "$JOB/edit/edl.json" --name e2e --keep-parts > "$OUT/render.log" 2>&1 || { tail -20 "$OUT/render.log"; fail "render"; }
cp "$JOB/work/e2e.mp4" "$JOB/work/e2e.qc.txt" "$OUT/"

step "5  canvas + frame count + lockup + loudness (-14 ±1 LUFS, TP <= -1)"
"$PY" - "$JOB" "$OUT" "$HERE" <<'PYEOF' | tee "$OUT/checks.txt"
import json, re, subprocess, sys
from pathlib import Path
job, out = Path(sys.argv[1]), Path(sys.argv[2])
edl = json.loads((job / "edit/edl.json").read_text())
main = [s for s in edl["segments"] if s["track"] == "main"]
T = max(s["t"] + (s["end"] - s["start"]) / s.get("speed", 1.0) for s in main)
v = json.loads(subprocess.run(["ffprobe", "-v", "error", "-count_packets", "-select_streams", "v:0", "-show_entries",
    "stream=width,height,r_frame_rate,nb_read_packets", "-of", "json", str(out / "e2e.mp4")], capture_output=True, text=True).stdout)["streams"][0]
fails = []
def check(name, ok, detail):
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}")
    fails.extend([] if ok else [name])
frames = int(v["nb_read_packets"])
import os
want = {"vertical": (1080, 1920), "youtube": (1920, 1080)}[os.environ.get("E2E_FORMAT", "vertical")]  # e2e_formats.sh sets it
check(f"canvas {want[0]}x{want[1]} 30/1", (v["width"], v["height"], v["r_frame_rate"]) == (*want, "30/1"), f"{v['width']}x{v['height']} {v['r_frame_rate']}")
check("frames = EDL duration (+/-1)", abs(frames - round(T * 30)) <= 1, f"{frames} vs {round(T * 30)}")
kinds = {x["kind"] for x in edl["text"]}
check("captions, series-title, series-day present", {"caption", "series-title", "series-day"} <= kinds, sorted(kinds))
sys.path.insert(0, sys.argv[3])
import stylecfg
st = stylecfg.load(edl["style"])
import assemble_short  # the series name in the style's case (upper, or sentence for an all-caps name)
want = sorted(st["text"][k]["content"].format(day=1, name=assemble_short.series_name("TEST RUN", st["text"][k])) for k in ("series-title", "series-day"))
titles = sorted({x["content"] for x in edl["text"] if x["kind"] in ("series-title", "series-day")})
check("lockup content = the style's series-title/day filled from beats.json series", titles == want, titles)
check("lockup shown twice (beat 2 + return on the last beat)", sum(x["kind"] == "series-title" for x in edl["text"]) == 2,
      sum(x["kind"] == "series-title" for x in edl["text"]))
q = (out / "e2e.qc.txt").read_text()
i, tp = float(re.search(r"integrated_lufs: (-?[\d.]+)", q).group(1)), float(re.search(r"true_peak_dbtp: (-?[\d.]+)", q).group(1))
check("loudness -14 +/-1 LUFS, TP <= -1 dBTP", abs(i + 14) <= 1 and tp <= -1, f"{i} LUFS, {tp} dBTP")
print("SHORT CHECKS " + ("PASS" if not fails else f"FAIL: {fails}"))
sys.exit(1 if fails else 0)
PYEOF

step "6  CapCut draft (temp store) + verify_draft"
if [ ! -d "$DRAFTS" ]; then
  echo "E2E INCOMPLETE: no CapCut draft store at $DRAFTS ($CLI calibrate finds it); draft step skipped" >&2; exit 3
fi
STORE="$(mktemp -d)/store"; mkdir -p "$STORE"; STORE="$(cd "$STORE" && pwd -P)"
for p in "$DRAFTS"/*; do ln -s "$p" "$STORE/$(basename "$p")"; done
DRAFT="AI – synthetic-short e2e $(date +%Y%m%dT%H%M%S)"
"$PY" - "$HERE" "$JOB/edit/edl.json" "$DRAFT" "$STORE" <<'PYEOF' 2>&1 | tee "$OUT/capcut_draft.txt"
import sys
sys.path.insert(0, sys.argv[1])
import capcut_draft as cd
cd.capcut_running = lambda: False
sys.argv = ["capcut_draft.py", "--edl", sys.argv[2], "--name", sys.argv[3], "--drafts", sys.argv[4]]
cd.main()
PYEOF
[ -d "$STORE/$DRAFT" ] || fail "capcut_draft refused (see $OUT/capcut_draft.txt)"
"$PY" "$HERE/verify_draft.py" "$STORE/$DRAFT" | tee "$OUT/verify_draft.txt"
echo; echo "E2E PASS  artifacts: $OUT"
