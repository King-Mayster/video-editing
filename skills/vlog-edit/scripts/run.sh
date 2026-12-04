#!/usr/bin/env bash
# vlog-edit stage runner: run.sh <stage> <job>   (job = folder name under projects/)
set -euo pipefail
STAGE="${1:?usage: run.sh ingest|transcribe|sheets|group|assemble|library <job>}"
JOB_NAME="${2:-}"
ROOT="$(cd "$(dirname "$0")/../../../.." && pwd)"
HERE="$ROOT/.claude/skills/vlog-edit/scripts"
JOB="$ROOT/projects/$JOB_NAME"
PY="$ROOT/.venv/bin/python"
# Source folder: $SRC, else the one recorded in the job's manifest by the first ingest.
if [ -z "${SRC:-}" ] && [ -f "$JOB/input/manifest.json" ]; then
  SRC="$("$PY" -c 'import json,sys; print(json.load(open(sys.argv[1]))["source_dir"])' "$JOB/input/manifest.json")"
fi

[ "$STAGE" = library ] || [ -n "$JOB_NAME" ] || { echo "usage: run.sh <stage> <job>" >&2; exit 2; }

case "$STAGE" in
  ingest) : "${SRC:?set SRC=<camera folder> for the first ingest}"; "$PY" "$HERE/ingest.py" --src "$SRC" --job "$JOB" --jobs "${JOBS:-2}" ${MIN_FREE_GB:+--min-free-gb "$MIN_FREE_GB"} ${LOCAL_OFFSET_H:+--local-offset-h "$LOCAL_OFFSET_H"} ;;
  transcribe) "$HERE/transcribe.sh" "$JOB" ;;
  sheets) "$PY" "$HERE/contact_sheets.py" --job "$JOB" ;;
  group)    "$PY" "$HERE/group.py" --job "$JOB" ;;
  assemble) "$PY" "$HERE/assemble.py" --job "$JOB" ${TARGET_MIN:+--target-min "$TARGET_MIN"} ;;
  library)  "$PY" "$HERE/capcut_library.py" ;;
  *) echo "unknown stage: $STAGE" >&2; exit 2 ;;
esac
