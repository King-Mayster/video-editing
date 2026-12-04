#!/usr/bin/env bash
# WhisperX large-v3 + wav2vec2 alignment per clip: audio/Cxxxx.wav -> transcript/Cxxxx.json (cached),
# then transcript/all.json (per-clip words, clip-relative times). Idempotent.
# Clips that QC found silent (>=98% below -40 dB) get an empty transcript without loading the model.
# VO mode (short form): transcribe.sh <job-dir> --vo  ->  audio/vo/vo-NN.mp3 -> transcript/vo-NN.json (cached).
set -euo pipefail
JOB="${1:?usage: transcribe.sh <job-dir> [--vo]}"
CHUNK="${CHUNK:-40}"
BATCH="${BATCH:-4}"
ROOT="$(cd "$(dirname "$0")/../../../.." && pwd)"
PY="$ROOT/.venv/bin/python"
[ -x "$PY" ] || PY="${VE_PYTHON:?run through ve: the data-dir Python is not set (say set up Video Editing)}"  # installed plugin: no <repo>/.venv
mkdir -p "$JOB/transcript"

if [ "${2:-}" = "--vo" ]; then
  todo=()
  for f in "$JOB"/audio/vo/vo-[0-9]*.mp3; do
    out="$JOB/transcript/$(basename "${f%.mp3}").json"
    if [ ! -f "$out" ] || [ "$f" -nt "$out" ]; then todo+=("$f"); fi
  done
  echo "transcribe --vo: ${#todo[@]} files to run"
  if [ ${#todo[@]} -gt 0 ]; then
    whisperx "${todo[@]}" --model "${VE_WHISPER_MODEL:-large-v3}" --language en --device cpu --compute_type int8 --batch_size "$BATCH" \
      --vad_method silero --output_format json --output_dir "$JOB/transcript" --print_progress False --log-level warning
  fi
  exit 0
fi

LIST="$("$PY" -c '
import json, sys, pathlib
job = pathlib.Path(sys.argv[1])
qc = json.loads((job / "log/qc.json").read_text()) if (job / "log/qc.json").exists() else {}
clips = [c["clip"] for c in json.loads((job / "input/manifest.json").read_text())["clips"]]
for wav in [job / "audio" / f"{c}.wav" for c in clips]:
    if not wav.exists():
        continue
    out = job / "transcript" / f"{wav.stem}.json"
    if out.exists() and out.stat().st_mtime > wav.stat().st_mtime:
        continue
    if qc.get(wav.stem, {}).get("silent_pct", 0) >= 98:
        out.write_text(json.dumps({"segments": [], "word_segments": [], "skipped": "silent"}))
        continue
    print(wav)
' "$JOB")"
todo=()
if [ -n "$LIST" ]; then IFS=$'\n' read -r -d '' -a todo <<<"$LIST" || true; fi

echo "transcribe: ${#todo[@]} clips to run"
for ((i = 0; i < ${#todo[@]}; i += CHUNK)); do
  batch=("${todo[@]:i:CHUNK}")
  echo "transcribe: batch $((i / CHUNK + 1)) (${#batch[@]} clips) $(date +%H:%M:%S)"
  whisperx "${batch[@]}" --model "${VE_WHISPER_MODEL:-large-v3}" --language en --device cpu --compute_type int8 --batch_size "$BATCH" \
    --vad_method silero --output_format json --output_dir "$JOB/transcript" \
    --print_progress False --log-level warning
done

"$PY" - "$JOB" <<'EOF'
import json, sys, pathlib
job = pathlib.Path(sys.argv[1])
clips = []
ids = [c["clip"] for c in json.loads((job / "input/manifest.json").read_text())["clips"]]
for f in [job / "transcript" / f"{c}.json" for c in ids if (job / "transcript" / f"{c}.json").exists()]:
    d = json.loads(f.read_text())
    words = [{"word": w["word"], "start": w.get("start"), "end": w.get("end"), "score": w.get("score")}
             for s in d.get("segments", []) for w in s.get("words", [])]
    clips.append({"clip": f.stem, "text": " ".join(s["text"].strip() for s in d.get("segments", [])),
                  "words": words})
(job / "transcript/all.json").write_text(json.dumps({"clips": clips}, indent=1))
print(f"transcribe: all.json {len(clips)} clips, {sum(1 for c in clips if c['words'])} with speech, "
      f"{sum(len(c['words']) for c in clips)} words")
EOF
