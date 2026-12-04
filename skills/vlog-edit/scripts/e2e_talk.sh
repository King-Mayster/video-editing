#!/usr/bin/env bash
# E2E for the talk route on the synthetic fixture (fixtures/synthetic-talk): no real footage, nothing downloaded once
# WhisperX's models are cached. Runs the same in the source repo and in an installed copy of the skill.
#   e2e_talk.sh                 # job <data>/projects/synthetic-talk-e2e, rebuilt from scratch
#   KEEP=1 e2e_talk.sh          # reuse that job's media + transcript (fast re-run of assemble -> verify)
#   E2E_USER_SFX=1 e2e_talk.sh  # no fixture SFX: the sounds come from this machine (<config>/assets/sfx, assets.lock)
# Steps: fixture media -> WhisperX -> anchors resolved -> per-clip HLG fit (only if the take is HLG) -> assemble_talk
# (pacing per shot) -> render -> talk_checks -> loudness -> CapCut draft into a TEMP store (symlinks to the real store,
# which is never written; drafts named with a timestamp) -> verify_draft.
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
FXS="$HERE/../fixtures/synthetic-talk"
JOB="$DATA/projects/synthetic-talk-e2e"; OUT="$JOB/out"
step() { echo; echo "== $*"; }
fail() { echo "E2E FAIL: $*" >&2; exit 1; }
[ -n "${KEEP:-}" ] || rm -rf "$JOB"
mkdir -p "$OUT"

step "1  synthetic media (say + lavfi + drawn logo)"
"$PY" "$FXS/make_fixture.py" "$JOB" $([ -n "${E2E_USER_SFX:-}" ] && echo --no-sfx)
step "2  WhisperX"
bash "$HERE/transcribe.sh" "$JOB"
"$PY" "$FXS/make_fixture.py" "$JOB" --resolve
if [ "$(ffprobe -v error -select_streams v:0 -show_entries stream=color_transfer -of csv=p=0 "$JOB/input/src/take.mov")" = arib-std-b67 ]; then
  step "2b per-clip HLG fit"; "$PY" "$HERE/hlg_fit.py" "$JOB" take
fi

step "3  assemble_talk -> edl.json + pacing.json"
"$PY" "$HERE/assemble_talk.py" "$JOB"
"$PY" - "$JOB" <<'EOF'
import json, sys
from pathlib import Path
p = json.loads((Path(sys.argv[1]) / "edit/pacing.json").read_text())
# per-cut rules apply; duration / averages / shares are per-EPISODE aggregates a ~30 s fixture need not meet
bad = [v for v in p["violations"] if v.startswith(("hook:", "a kept pause", "insert(s)", "A-roll runs"))]
sys.exit(f"E2E FAIL: pacing violations {bad}") if bad else print("pacing ok per shot")
EOF
step "3b  assemble_talk refuses bad plans (word-text anchored: fixtures/synthetic-talk/refusals.py)"
"$PY" "$FXS/refusals.py" "$JOB" | tee "$OUT/refusals.txt"

step "4  render (--keep-parts)"
rm -rf "$JOB/work/e2e.mp4" "$JOB/work/e2e.parts"
"$PY" "$HERE/render.py" "$JOB/edit/edl.json" --name e2e --keep-parts > "$OUT/render.log" 2>&1 || { tail -20 "$OUT/render.log"; fail "render"; }
cp "$JOB/work/e2e.mp4" "$JOB/work/e2e.qc.txt" "$OUT/"

step "5  talk checks + loudness (-14 ±1 LUFS, TP <= -1)"
TC="$(ls "$HERE"/../fixtures/*/talk_checks.py | head -1)"
"$PY" "$TC" "$JOB" "$OUT/e2e.mp4" | tee "$OUT/talk_checks.txt"
"$PY" - "$OUT/e2e.qc.txt" <<'EOF'
import re, sys
q = open(sys.argv[1]).read()
i, tp = float(re.search(r"integrated_lufs: (-?[\d.]+)", q).group(1)), float(re.search(r"true_peak_dbtp: (-?[\d.]+)", q).group(1))
print(f"loudness {i} LUFS, {tp} dBTP")
sys.exit("E2E FAIL: loudness target") if abs(i + 14) > 1 or tp > -1 else None
EOF

step "6  CapCut draft (temp store) + verify_draft"
if [ ! -d "$DRAFTS" ]; then
  echo "E2E INCOMPLETE: no CapCut draft store at $DRAFTS ($CLI calibrate finds it); draft step skipped" >&2; exit 3
fi
STORE="$(mktemp -d)/store"; mkdir -p "$STORE"; STORE="$(cd "$STORE" && pwd -P)"
for p in "$DRAFTS"/*; do ln -s "$p" "$STORE/$(basename "$p")"; done
DRAFT="AI – synthetic-talk e2e $(date +%Y%m%dT%H%M%S)"
# a temp store is never opened by CapCut, so the running-CapCut refusal (F5, which protects the REAL store) is lifted here only
"$PY" - "$HERE" "$JOB/edit/edl.json" "$DRAFT" "$STORE" <<'EOF' 2>&1 | tee "$OUT/capcut_draft.txt"
import sys
sys.path.insert(0, sys.argv[1])
import capcut_draft as cd
cd.capcut_running = lambda: False
sys.argv = ["capcut_draft.py", "--edl", sys.argv[2], "--name", sys.argv[3], "--drafts", sys.argv[4]]
cd.main()
EOF
[ -d "$STORE/$DRAFT" ] || fail "capcut_draft refused (see $OUT/capcut_draft.txt)"
"$PY" "$HERE/verify_draft.py" "$STORE/$DRAFT" | tee "$OUT/verify_draft.txt"
echo; echo "E2E PASS  artifacts: $OUT"
