#!/usr/bin/env bash
# E2E for transcript fixes -> captions (scripts/captionfix.py; plans/portal-screens.v2 FM 40-46), on the synthetic short
# and talk jobs. Builds both with e2e_vo_short.sh / e2e_talk.sh (KEEP=1 reuses them), then re-assembles with fixes:
#   no file, an empty file -> byte-identical EDL; edits (1:1, 2->1 merge, an insert with new punctuation, a delete) -> caption
#   text changes as edited while every caption's timing, the clip segments and every other item stay identical; a fix
#   for an older transcript and a broken file -> ignored with a flag, EDL identical; respell == the same fix.
#   e2e_captionfix.sh            exit 0 PASS, 1 a check failed
# Fixes are created through captionfix.diff from an edited line, the way the portal saves them.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PY="${VE_PY:-${VE_PYTHON:-}}"
for c in "$HERE/../../../../.venv/bin/python" "${VE_HOME:-$HOME/VideoEditor}/.venv/bin/python"; do
  [ -n "$PY" ] || { [ -x "$c" ] && PY="$c"; } || true
done
[ -n "$PY" ] || { echo "E2E FAIL: no Python venv" >&2; exit 1; }
export VE_PYTHON="$PY"
CK="$HERE/../fixtures/captionfix/check.py"
DATA="$("$PY" -c "import sys; sys.path.insert(0, sys.argv[1]); import userenv; print(userenv.DATA)" "$HERE")"
fails=0
step() { echo; echo "== $*"; }
ok() { "$@" || fails=$((fails + 1)); }

step "0  build the synthetic short and talk jobs"
for r in vo_short talk; do
  bash "$HERE/e2e_$r.sh" > "/dev/null" 2>&1; rc=$?
  [ $rc -eq 0 ] || [ $rc -eq 3 ] || { echo "E2E FAIL: e2e_$r.sh exit $rc"; exit 1; }
done

for R in short talk; do
  JOB="$DATA/projects/synthetic-$R-e2e"
  if [ $R = short ]; then asm() { "$PY" "$HERE/assemble_short.py" "$JOB" > "$JOB/out/cf-assemble.txt" 2>&1; }
  else asm() { "$PY" "$HERE/assemble_talk.py" "$JOB" > "$JOB/out/cf-assemble.txt" 2>&1; }; fi
  rm -f "$JOB/edit/captions_fix.json"; cp "$JOB/edit/inserts.json" "$JOB/out/cf-inserts.json" 2>/dev/null
  step "$R 1  no fixes file, then an empty one: byte-identical (FM 44)"
  asm || { echo "assemble failed"; tail -3 "$JOB/out/cf-assemble.txt"; exit 1; }
  "$PY" "$CK" snap "$JOB"
  echo '{}' > "$JOB/edit/captions_fix.json"; asm; ok "$PY" "$CK" same "$JOB" "$R empty fixes file"
  rm -f "$JOB/edit/captions_fix.json"

  step "$R 2  edits through captionfix.diff: text changes, nothing moves (FM 40, 41, 43)"
  if [ $R = short ]; then
    ok "$PY" "$CK" fix "$JOB" vo-01 "hill" "ridge"
    ok "$PY" "$CK" fix "$JOB" vo-03 "walked down" "strolled"
    ok "$PY" "$CK" fix "$JOB" vo-02 "small test run" "small, quick test run"
    ok "$PY" "$CK" fix "$JOB" vo-01 "before sunrise" ""
    asm; ok "$PY" "$CK" compare "$JOB" "$R edits" "hill=>ridge" "walked down=>strolled" "small test run=>small quick test run" \
      "before sunrise=>"
    ok "$PY" "$CK" contains "$JOB" "$R edits: the inserted comma lands" "small, quick"
  else
    ok "$PY" "$CK" fix "$JOB" take "mountain trip" "hiking trip"
    ok "$PY" "$CK" fix "$JOB" take "drowning in footage" "buried in clips"
    ok "$PY" "$CK" fix "$JOB" take "real sounds play" "real sound play out"
    asm; ok "$PY" "$CK" compare "$JOB" "$R edits" "mountain trip=>hiking trip" "drowning in footage=>buried in clips" \
      "real sounds play=>real sound play out"
  fi

  step "$R 3  fixes for an older transcript are ignored and flagged (FM 42)"
  rm -f "$JOB/edit/captions_fix.json"
  key=$([ $R = short ] && echo vo-01 || echo take); old=$([ $R = short ] && echo hill || echo "mountain trip")
  ok "$PY" "$CK" fix "$JOB" "$key" "$old" "nope" --stale
  asm; ok "$PY" "$CK" same "$JOB" "$R stale fixes"; ok "$PY" "$CK" flagged "$JOB" "$R stale fixes" "older transcript"

  step "$R 3b a huge index, dirty and over-long fix text: bad entries ignored and flagged, the rest normalised (FM 106)"
  k=$([ $R = short ] && echo vo-01 || echo take); w=$([ $R = short ] && echo hill || echo mountain)
  "$PY" "$CK" raw "$JOB" "$k" "{\"$(printf '9%.0s' $(seq 5000))\": \"x\"}"
  asm; grep -q Traceback "$JOB/out/cf-assemble.txt" && { echo "FAIL  traceback on a huge index"; fails=$((fails + 1)); }
  ok "$PY" "$CK" same "$JOB" "$R huge index"; ok "$PY" "$CK" flagged "$JOB" "$R huge index" "ignored 1 bad entry"
  "$PY" "$CK" raw "$JOB" "$k" "{\"@$w\": \"  ridge\\t\\u0001 \", \"@the\": \"$(printf 'x%.0s' $(seq 300))\"}"
  ph=$([ $R = short ] && echo "the ridge before" || echo "a ridge trip")
  asm; ok "$PY" "$CK" contains "$JOB" "$R dirty text normalised" "$ph"; ok "$PY" "$CK" flagged "$JOB" "$R over-long text" "ignored 1 bad entry"
  rm -f "$JOB/edit/captions_fix.json"

  step "$R 4  a broken fixes file is ignored and flagged, no traceback"
  echo 'not json' > "$JOB/edit/captions_fix.json"
  asm; grep -q Traceback "$JOB/out/cf-assemble.txt" && { echo "FAIL  traceback"; fails=$((fails + 1)); }
  ok "$PY" "$CK" same "$JOB" "$R broken file"; ok "$PY" "$CK" flagged "$JOB" "$R broken file" "captions_fix.json"
  rm -f "$JOB/edit/captions_fix.json"

  if [ $R = talk ]; then
    step "talk 4b a fix too long for its caption: kept as one caption, never split or retimed, flagged (FM 102)"
    # long enough to overflow any style's max_line_px (some styles' lines are much wider than the starter's)
    ok "$PY" "$CK" fix "$JOB" take "mountain trip" "mountainside-ridgeline-overlook-above-the-morning-clouds-at-first-light trip"
    asm; ok "$PY" "$CK" compare "$JOB" "talk long fix" "mountain trip=>mountainside-ridgeline-overlook-above-the-morning-clouds-at-first-light trip"
    ok "$PY" "$CK" flagged "$JOB" "talk long fix" "too long after your fix"
    rm -f "$JOB/edit/captions_fix.json"

    step "talk 5  respell == the same fix (respell folds into captionfix)"
    ok "$PY" "$CK" respell "$JOB" "tweak" "Tweak"; asm; "$PY" "$CK" snap "$JOB" respell
    cp "$JOB/out/cf-inserts.json" "$JOB/edit/inserts.json"
    ok "$PY" "$CK" fix "$JOB" take "tweak" "Tweak."; asm; ok "$PY" "$CK" same "$JOB" "talk respell == fix" respell
    rm -f "$JOB/edit/captions_fix.json"
  fi
  cp "$JOB/out/cf-inserts.json" "$JOB/edit/inserts.json" 2>/dev/null; asm
done

echo
[ $fails -eq 0 ] && { echo "E2E PASS  captionfix"; exit 0; }
echo "E2E FAIL  captionfix ($fails)"; exit 1
