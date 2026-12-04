#!/usr/bin/env bash
# E2E for formats (vertical 9:16 | youtube 16:9) and footage colour, on generated footage only (fixtures/synthetic-formats).
#   e2e_formats.sh                 # all steps; artifacts in <data>/projects/formats-e2e/out
#   E2E_SKIP_ROUTES=1 ...          # matrix + proxies + colour renders only (no WhisperX)
# Steps: 1 matrix -> 2 oracle (avconvert / Apple BT.709 decode / self) -> 3 ingest -> proxies vs oracle (dims, tags, colour)
#        -> 4 colour render per format (route short) vs oracle -> 5 short + talk routes per format: canvas, frames,
#        no blind crops, text inside the format's safe zone, paper_card note at youtube -> contact sheets.
# Exit: 0 PASS; 1 a check failed; 4 UNVERIFIED (an encoder or the Swift toolchain for the Apple oracle is missing). Routes that reach
# their CapCut step with no store (exit 3) count as passed up to the draft and are reported as such.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PY="${VE_PY:-${VE_PYTHON:-}}"  # VE_PYTHON: set by `ve run` (the data-dir Python)
for c in "$HERE/../../../../.venv/bin/python" "${VE_HOME:-$HOME/VideoEditor}/.venv/bin/python"; do
  [ -n "$PY" ] || { [ -x "$c" ] && PY="$c"; } || true
done
[ -n "$PY" ] || { echo "E2E FAIL: no Python venv" >&2; exit 1; }
export VE_PYTHON="$PY"  # ingest/render children and the route e2es run on this Python
FX="$HERE/../fixtures/synthetic-formats"
DATA="$("$PY" -c "import sys; sys.path.insert(0, sys.argv[1]); import userenv; print(userenv.DATA)" "$HERE")"
JOB="$DATA/projects/formats-e2e"; OUT="$JOB/out"; MX="$JOB/mx"
rm -rf "$JOB"; mkdir -p "$OUT"
step() { echo; echo "== $*"; }
fails=0; unverified=0
res() { if [ "$1" -eq 0 ]; then echo "STEP PASS  $2"; elif [ "$1" -eq 4 ]; then echo "STEP UNVERIFIED  $2"; unverified=$((unverified + 1));
        else echo "STEP FAIL  $2 (exit $1)"; fails=$((fails + 1)); fi; }
# the routes read their style + format from this sandbox config (the creator's real config is never touched)
CFG="$JOB/cfg"; mkdir -p "$CFG"
cfg() { printf '{"talk_style": "talking-head", "short_style": "voiceover-short", "format": "%s"}\n' "$1" > "$CFG/config.json"; }

step "1  footage matrix"
"$PY" "$FX/make_matrix.py" "$MX" | tee "$OUT/matrix.txt"; res "${PIPESTATUS[0]}" matrix
step "2  colour oracle"
"$PY" "$FX/colour.py" oracle "$MX" | tee "$OUT/oracle.txt"; r=${PIPESTATUS[0]}; grep -q UNVERIFIED "$OUT/oracle.txt" && r=4; res "$r" oracle
step "3  ingest (every route) -> proxies vs oracle"
VE_CONFIG="$CFG" "$PY" "$HERE/ingest.py" --src "$MX/src" --job "$JOB" --min-free-gb 2 > "$OUT/ingest.txt" 2>&1; res $? ingest
tail -3 "$OUT/ingest.txt"
"$PY" "$FX/colour.py" proxies "$MX" "$JOB" | tee "$OUT/proxies.txt"; res "${PIPESTATUS[0]}" proxies

step "3b ingest with ' , : = in the job path and the file name (FAILURE-MODES 100)"
# two cases, so a ' (always linked) cannot hide a : or = bug: Finder's "shoot 10/20" is "shoot 10:20" on disk
n=0
for pair in "the creator's SSD/job|Sam's clip, take 2" "shoot 10:20/job|take=2: final"; do
  n=$((n + 1)); QJ="$JOB/${pair%%|*}"; CLIP="${pair#*|}"
  mkdir -p "$QJ/../src"; cp "$MX/src/hlg.mov" "$QJ/../src/$CLIP.mov"
  VE_CONFIG="$CFG" "$PY" "$HERE/ingest.py" --src "$QJ/../src" --job "$QJ" --min-free-gb 2 > "$OUT/ingest-path-$n.txt" 2>&1; r=$?
  "$PY" - "$QJ" "$CLIP" <<'PYEOF' | tee -a "$OUT/quote-checks.txt"; r2=${PIPESTATUS[0]}
import json, subprocess, sys
from pathlib import Path
job, clip = Path(sys.argv[1]), sys.argv[2]; px = job / "proxy" / f"{clip}.mp4"
v = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=color_transfer",
                               "-of", "json", str(px)], capture_output=True, text=True).stdout or "{}").get("streams", [{}])[0]
qc = json.loads((job / "log/qc.json").read_text()) if (job / "log/qc.json").is_file() else {}
ok = [("proxy made", px.is_file()), ("proxy SDR (bt709 transfer)", v.get("color_transfer") == "bt709"),
      ("QC measured the clip", clip in qc and qc[clip].get("yavg_mean") is not None)]
for n, g in ok:
    print(("PASS" if g else "FAIL") + f"  path [{job.parent.name}/{clip}]: " + n)
sys.exit(0 if all(g for _, g in ok) else 1)
PYEOF
  [ $r -eq 0 ] && [ $r2 -eq 0 ] && res 0 "ingest path case $n" || { tail -4 "$OUT/ingest-path-$n.txt"; res 1 "ingest path case $n"; }
done

for F in vertical youtube; do
  step "4  colour render at $F (route short)"
  cfg "$F"; CJ="$JOB/colour-$F"; mkdir -p "$CJ"
  "$PY" "$FX/colour.py" edl "$MX" "$CJ" "$F"
  VE_CONFIG="$CFG" "$PY" "$HERE/render.py" "$CJ/edit/edl.json" --name colour > "$OUT/render-colour-$F.log" 2>&1; r=$?
  res $r "render colour $F"; [ $r -eq 0 ] || tail -5 "$OUT/render-colour-$F.log"
  [ $r -eq 0 ] && { "$PY" "$FX/colour.py" render "$MX" "$CJ" "$F" "$CJ/work/colour.mp4" | tee "$OUT/colour-render-$F.txt"; res "${PIPESTATUS[0]}" "colour $F"; }
  cp "$CJ"/out/colour-*.json "$OUT/" 2>/dev/null
done
cp "$JOB"/out/colour-proxies.json "$OUT/" 2>/dev/null

[ -n "${E2E_SKIP_ROUTES:-}" ] && { echo; echo "routes skipped (E2E_SKIP_ROUTES)"; }
for F in $([ -z "${E2E_SKIP_ROUTES:-}" ] && echo vertical youtube); do
  for R in vo_short talk; do
    step "5  $R route at $F"
    cfg "$F"
    VE_CONFIG="$CFG" E2E_FORMAT="$F" bash "$HERE/e2e_$R.sh" > "$OUT/$R-$F.log" 2>&1; r=$?
    [ $r -eq 3 ] && { echo "(no CapCut store: passed up to the draft)"; r=0; }
    res $r "$R route $F"; [ $r -eq 0 ] || tail -8 "$OUT/$R-$F.log"
    j="$DATA/projects/synthetic-$([ $R = talk ] && echo talk || echo short)-e2e"
    "$PY" "$FX/route_checks.py" "$j" "$F" "$R" | tee "$OUT/route-$R-$F.txt"; res "${PIPESTATUS[0]}" "route checks $R $F"
    [ -f "$j/work/e2e.mp4" ] && ffmpeg -v error -y -i "$j/work/e2e.mp4" -vf "fps=1/2,scale=-2:360,tile=6x2" -frames:v 1 "$OUT/sheet-$R-$F.png"
  done
done

echo
[ $fails -eq 0 ] && [ $unverified -eq 0 ] && { echo "E2E PASS  artifacts: $OUT"; exit 0; }
[ $fails -eq 0 ] && { echo "E2E UNVERIFIED ($unverified step(s))  artifacts: $OUT"; exit 4; }
echo "E2E FAIL ($fails step(s), $unverified unverified)  artifacts: $OUT"; exit 1
