# Video Editing setup, doctor and style choice. Sourced by bin/ve (POSIX sh), which sets SETUP (this skill's folder) and
# ROOT (the plugin folder). Until uv's Python is installed it uses only curl, tar, shasum, xattr, sysctl, sw_vers, df.
# Everything lands in the data dir D; settings stay in ~/.config/video-editor.

STARTER_TALK=talking-head
STARTER_SHORT=voiceover-short
PY_VERSION=3.12.13
MODEL_DIR=faster-whisper-large-v3-turbo
TAB=$(printf '\t')
PINS=$SETUP/pins.tsv

die() { code=$1; shift; printf '%s\n' "$*" >&2; exit "$code"; }

data_dir() {
  if [ -n "${CLAUDE_PLUGIN_DATA:-}" ]; then D=$CLAUDE_PLUGIN_DATA; return 0; fi
  [ -n "${ROOT:-}" ] || return 1
  _pp=$(dirname "$ROOT"); _mp=$(dirname "$_pp"); _c=$(dirname "$_mp")
  [ "$(basename "$_c")" = cache ] && [ "$(basename "$(dirname "$_c")")" = plugins ] || return 1
  D=$(dirname "$_c")/data/$(printf '%s-%s' "$(basename "$_pp")" "$(basename "$_mp")" | tr -c 'A-Za-z0-9_-' '-')
}

need_data_dir() {
  data_dir || die 1 "Video Editing cannot find its data folder (it is not running from an installed plugin). Reinstall Video Editing from the plugin store, then say 'set up Video Editing'."
  mkdir -p "$D/setup" || die 1 "Video Editing cannot create its data folder at $D."
  STATE=$D/setup/state
  touch "$STATE"
}

ve_env() {
  export PATH="$D/bin:$D/whisperx/bin:/usr/bin:/bin:/usr/sbin:/sbin"
  export UV_NO_CONFIG=1 UV_PYTHON_PREFERENCE=only-managed UV_PYTHON_DOWNLOADS=never UV_PYTHON_INSTALL_BIN=0
  export UV_PYTHON_INSTALL_DIR="$D/python" UV_CACHE_DIR="$D/cache/uv" UV_TOOL_DIR="$D/uv-tools" UV_TOOL_BIN_DIR="$D/uv-tools/bin"
  export HF_HOME="$D/hf" HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 TORCH_HOME="$D/torch" NLTK_DATA="$D/nltk"
  export XDG_CACHE_HOME="$D/cache" MPLCONFIGDIR="$D/cache/matplotlib" ORT_DISABLE_TELEMETRY=1
  export VE_PYTHON="$D/venv/bin/python" VE_WHISPER_MODEL="$D/models/$MODEL_DIR"
}

pins_file() {
  PINS=$SETUP/pins.tsv
  [ -n "${VE_PINS:-}" ] || return 0
  [ -L "$VE_PINS" ] && die 1 "VE_PINS refused: $VE_PINS is a symlink."
  _d=$(cd "$(dirname "$VE_PINS")" 2>/dev/null && pwd -P) || die 1 "VE_PINS: $VE_PINS not found"
  _f=$_d/$(basename "$VE_PINS")
  [ -f "$_f" ] || die 1 "VE_PINS: $VE_PINS not found"
  case "$_f" in
    "$ROOT"/*) ;;
    *) awk -F'\t' '!/^#/ && NF && $3 !~ /^file:\/\//' "$_f" | grep -q . &&
         die 1 "VE_PINS refused: a pins file outside the plugin may only use file:// URLs." ;;
  esac
  PINS=$_f
}

pin_row() { awk -F'\t' -v id="$1" '!/^#/ && $1 == id' "$PINS" | head -1; }
pin_ids() { awk -F'\t' '!/^#/ && NF { print $1 }' "$PINS"; }
all_ids() { for _i in $(pin_ids); do echo "$_i"; [ "$_i" = uv ] && printf 'python\napp\nwhisperx\n'; done; }
lock_hash() { shasum -a 256 "$SETUP/env/$1/uv.lock" | cut -d' ' -f1; }
marker() {
  case $1 in
    python) echo "python $PY_VERSION" ;;
    app | whisperx) echo "$1 lock:$(lock_hash "$1")" ;;
    *) printf '%s %s\n' "$1" "$(pin_row "$1" | cut -f4)" ;;
  esac
}
present() {
  case $1 in
    python) for _x in "$D/python/cpython-$PY_VERSION"-*/bin/python3; do [ -x "$_x" ] && return 0; done; return 1 ;;
    app) [ -x "$D/venv/bin/python" ] ;;
    whisperx) [ -x "$D/whisperx/bin/whisperx" ] ;;
    *)
      case $2 in
        file) [ -s "$D/$3" ] ;;
        *) if [ "$3" = bin ]; then [ -x "$D/bin/$1" ]; else for _x in "$D/$3"/*; do [ -e "$_x" ] && return 0; done; return 1; fi ;;
      esac ;;
  esac
}
is_done() {
  grep -qxF "$(marker "$1")" "$STATE" 2>/dev/null || return 1
  _r=$(pin_row "$1")
  present "$1" "$(printf '%s' "$_r" | cut -f6)" "$(printf '%s' "$_r" | cut -f7)"
}
forget() { for _f in "$@"; do sed -i '' "/^$_f /d" "$STATE"; done; }
record() {
  { grep -v "^$1 " "$STATE"; marker "$1"; } > "$STATE.tmp" && mv "$STATE.tmp" "$STATE"
}

label() {
  case $1 in
    ffmpeg) echo "the video tools (ffmpeg by Martin Riedl, GPLv3)" ;;
    ffprobe) echo "the video inspector (ffprobe)" ;;
    uv) echo "the Python installer (uv)" ;;
    python) echo "Python $PY_VERSION" ;;
    app) echo "the Video Editing Python libraries" ;;
    whisperx) echo "the transcription engine (WhisperX)" ;;
    whisper-*) echo "the speech model" ;;
    wav2vec2) echo "the word-timing model" ;;
    silero-vad) echo "the voice detector" ;;
    punkt-tab) echo "the sentence splitter" ;;
    *) echo "$1" ;;
  esac
}

gb() { awk -v b="$1" 'BEGIN { printf "%.1f", b / 1e9 }'; }
log() { echo "$(date +%s) $*" >> "$D/setup/log"; }
progress() { printf '%s\t%s\n' "$1" "$2" > "$D/setup/progress"; echo "$2"; }

room_for() {
  _free=$(( $(df -k "$D" | awk 'NR == 2 { print $4 }') * 1024 ))
  [ "$_free" -ge "$1" ] && return 0
  die 1 "Not enough free space: $(label "$2") needs about $(gb "$1") GB and this Mac has $(gb "$_free") GB free. Free up space, then say 'set up Video Editing' again."
}

smoke() {
  case $1 in
    ffmpeg)
      _e=$("$2/ffmpeg" -hide_banner -encoders 2>/dev/null) || return 1
      for _x in h264_videotoolbox aac_at libx264; do printf '%s\n' "$_e" | grep -q " $_x " || return 1; done ;;
    ffprobe) "$2/ffprobe" -hide_banner -version > /dev/null 2>&1 ;;
    uv) "$2/uv" --version 2>/dev/null | grep -q "^uv $3 " ;;
    *) return 0 ;;
  esac
}

fetch_fail() {
  case $1 in
    28) die 1 "The download of $(label "$2") stalled (no data for a minute). Check the internet connection, then say 'set up Video Editing' again; it continues where it stopped." ;;
    6 | 7) die 1 "Video Editing needs the internet for this one-time setup, and the download could not connect. Check your connection, then say 'set up Video Editing' again." ;;
    22) die 1 "The download server refused $(label "$2") (it may be down). Try again later; if it keeps happening, the plugin needs an update." ;;
    *) die 1 "The download of $(label "$2") stopped (curl error $1). Say 'set up Video Editing' again to continue where it left off." ;;
  esac
}

install_pin() {
  IFS="$TAB" read -r _id _ver _url _sha _bytes _kind _dest <<EOF
$1
EOF
  [ -n "$_dest" ] || die 1 "pins: bad row for $_id"
  _part=$D/dl/$_id-$(printf '%.12s' "$_sha").part
  for _x in "$D/dl/$_id.part" "$D/dl/$_id"-????????????.part; do [ "$_x" = "$_part" ] || rm -f "$_x"; done
  _have=$(stat -f %z "$_part" 2>/dev/null || echo 0)
  [ "$_have" -gt "$_bytes" ] && { rm -f "$_part"; _have=0; }
  if [ "$_kind" = file ]; then room_for $(( _bytes - _have + 200000000 )) "$_id"; else room_for $(( _bytes - _have + _bytes * 3 )) "$_id"; fi
  mkdir -p "$D/dl"
  progress "$_id" "Downloading $(label "$_id") ($(gb "$_bytes") GB)"
  log "start $_id"
  _t0=$(date +%s)
  if [ "$_have" -lt "$_bytes" ]; then
    curl -fsSL --proto-redir =https --connect-timeout 15 --speed-limit 1 --speed-time 60 --retry 3 --retry-delay 2 --retry-max-time 120 \
      -C - -o "$_part" "$_url" & CURL_PID=$!
    wait $CURL_PID; _rc=$?
    if [ $_rc = 33 ]; then
      rm -f "$_part"; curl -fsSL --proto-redir =https --connect-timeout 15 --speed-limit 1 --speed-time 60 --retry 3 --retry-max-time 120 \
        -o "$_part" "$_url" & CURL_PID=$!
      wait $CURL_PID; _rc=$?
    fi
    CURL_PID=
    [ $_rc = 0 ] || fetch_fail $_rc "$_id"
  fi
  _got=$(stat -f %z "$_part" 2>/dev/null || echo 0)
  if [ "$_got" != "$_bytes" ] || [ "$(shasum -a 256 "$_part" | cut -d' ' -f1)" != "$_sha" ]; then
    rm -f "$_part"
    die 1 "The download of $(label "$_id") was damaged (it does not match the expected fingerprint), so Video Editing threw it away. Say 'set up Video Editing' to try again. If this happens twice, the download source has changed and the plugin needs an update."
  fi
  _st=$D/.staging/$_id
  rm -rf "${_st:?}"; mkdir -p "$_st"
  case $_kind in
    file) mv "$_part" "$_st/$(basename "$_dest")" ;;
    zip) tar -xf "$_part" -C "$_st" ;;
    tgz | txz) tar -xf "$_part" -C "$_st" --strip-components 1 ;;
    *) die 1 "pins: unknown kind $_kind for $_id" ;;
  esac || die 1 "Could not unpack $(label "$_id"). Free up some space, then say 'set up Video Editing' again."
  xattr -dr com.apple.quarantine "$_st" 2>/dev/null
  smoke "$_id" "$_st" "$_ver" || die 1 "$(label "$_id") downloaded but does not run on this Mac. Video Editing needs an Apple Silicon Mac with macOS 14 or newer."
  if [ "$_kind" = file ]; then
    mkdir -p "$(dirname "$D/$_dest")" && mv -f "$_st/$(basename "$_dest")" "$D/$_dest" ||
      die 1 "Could not put $(label "$_id") in place in $D. Free up space, then say 'set up Video Editing' again."
  else
    mkdir -p "$D/$_dest" || die 1 "Could not create $D/$_dest."
    for _x in "$_st"/* "$_st"/.[!.]*; do
      [ -e "$_x" ] || continue
      rm -rf "${D:?}/$_dest/$(basename "$_x")"
      mv "$_x" "$D/$_dest/" || die 1 "Could not put $(label "$_id") in place in $D. Free up space, then say 'set up Video Editing' again."
    done
    case $_dest in bin) for _x in "$D/bin"/*; do chmod 755 "$_x"; done ;; esac
  fi
  rm -rf "${_st:?}" "$_part"
  record "$_id"
  log "done $_id $(( $(date +%s) - _t0 ))s $_bytes"
}

install_python() {
  [ -x "$D/bin/uv" ] || die 1 "Python needs the Python installer first: say 'set up Video Editing'."
  room_for 200000000 python
  progress python "Installing $(label python)"
  log "start python"; _t0=$(date +%s)
  UV_PYTHON_DOWNLOADS=automatic "$D/bin/uv" python install "$PY_VERSION" --no-bin > "$D/setup/uv-python.log" 2>&1 ||
    die 1 "Installing Python failed (details in $D/setup/uv-python.log). Check the internet connection, then say 'set up Video Editing' again."
  record python
  log "done python $(( $(date +%s) - _t0 ))s"
}

install_env() {
  [ -x "$D/bin/uv" ] && is_done python || die 1 "$(label "$1") needs Python first: say 'set up Video Editing'."
  case $1 in app) _venv=$D/venv; _room=400000000 ;; *) _venv=$D/whisperx; _room=3000000000 ;; esac
  room_for "$_room" "$1"
  progress "$1" "Installing $(label "$1")"
  log "start $1"; _t0=$(date +%s)
  (cd "$SETUP/env/$1" && UV_PROJECT_ENVIRONMENT="$_venv" "$D/bin/uv" sync --frozen --no-install-project --python "$PY_VERSION" > "$D/setup/uv-$1.log" 2>&1) ||
    die 1 "Installing $(label "$1") failed (details in $D/setup/uv-$1.log). Check the internet connection, then say 'set up Video Editing' again."
  case $1 in
    app) "$_venv/bin/python" -I -c 'import PIL, numpy, jsonschema' ;;
    *) [ -x "$_venv/bin/whisperx" ] ;;
  esac || die 1 "$(label "$1") installed but does not start. Say 'set up Video Editing' again."
  record "$1"
  log "done $1 $(( $(date +%s) - _t0 ))s"
}

take_lock() {
  _l=$D/setup/lock
  if ! mkdir "$_l" 2>/dev/null; then
    _p=$(cat "$_l/pid" 2>/dev/null)
    [ -n "$_p" ] && kill -0 "$_p" 2>/dev/null && die 3 "Setup is already running. Say 'how is setup going?' to see where it is."
    rm -rf "${_l:?}"; mkdir "$_l" || die 1 "Cannot lock $_l."
  fi
  echo $$ > "$_l/pid"
  CURL_PID=
  trap 'rm -rf "$D/setup/lock"' EXIT
  trap '[ -n "$CURL_PID" ] && kill "$CURL_PID" 2>/dev/null; exit 130' INT TERM HUP
}

check_mac() {
  [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = 1 ] || die 1 "Video Editing needs a Mac with Apple Silicon (M1 or newer). This Mac has an Intel processor."
  [ "$(sw_vers -productVersion | cut -d. -f1)" -ge 14 ] 2>/dev/null || die 1 "Video Editing needs macOS 14 (Sonoma) or newer. Update macOS in System Settings, then try again."
}

cmd_setup() {
  check_mac
  need_data_dir
  pins_file
  ve_env
  take_lock
  rm -rf "${D:?}/.staging"
  if [ $# = 0 ]; then set -- $(all_ids); _all=1; else _all=0; fi
  _n=$#; _i=0; _changed=0
  for _id in "$@"; do
    _i=$((_i + 1))
    case $_id in python | app | whisperx) ;; *) [ -n "$(pin_row "$_id")" ] || die 2 "unknown part: $_id" ;; esac
    is_done "$_id" && continue
    printf 'Step %s of %s: ' "$_i" "$_n"
    case $_id in
      python) install_python ;;
      app | whisperx) install_env "$_id" ;;
      *) install_pin "$(pin_row "$_id")" ;;
    esac
    _changed=1
  done
  [ $_all = 1 ] && [ $_changed = 1 ] && "$D/bin/uv" cache clean > /dev/null 2>&1
  rmdir "$D/dl" 2>/dev/null
  rm -f "$D/setup/progress"
  if [ $_changed = 0 ]; then echo "Everything is ready. Nothing to download."; else echo "Setup finished. Everything is ready."; fi
}

cmd_status() {
  need_data_dir
  pins_file
  if [ -d "$D/setup/lock" ] && kill -0 "$(cat "$D/setup/lock/pid" 2>/dev/null)" 2>/dev/null && [ -f "$D/setup/progress" ]; then
    IFS="$TAB" read -r _id _txt < "$D/setup/progress"
    _b=$(pin_row "$_id" | cut -f5)
    _have=$(stat -f %z "$D/dl/$_id-$(pin_row "$_id" | cut -f4 | cut -c1-12).part" 2>/dev/null || echo 0)
    if [ -n "$_b" ] && [ "$_have" -gt 0 ]; then
      echo "Setup is running: downloading $(label "$_id") ($_id), $(gb "$_have") of $(gb "$_b") GB."
    else
      echo "Setup is running: $_txt."
    fi
  else
    echo "Setup is not running."
    brief
  fi
}

missing() {
  _st=$(cat "$STATE")
  { awk -F'\t' '!/^#/ && NF { print $1 " " $4 "\t" $6 "\t" $7 }' "$PINS"; for _i in python app whisperx; do printf '%s\t-\t-\n' "$(marker "$_i")"; done; } |
    while IFS="$TAB" read -r _m _k _dst; do
      case "
$_st
" in *"
$_m
"*) present "${_m%% *}" "$_k" "$_dst" && continue ;; esac
      echo "${_m%% *}"
    done
}

brief() {
  _m=$(missing | wc -l | tr -d ' ')
  if [ "$_m" = 0 ]; then _s="Video Editing: ready."; else _s="Video Editing: setup not finished ($_m parts missing). Say 'set up Video Editing'."; fi
  if [ -n "${CLAUDE_PLUGIN_DATA:-}" ]; then
    _cpd=$CLAUDE_PLUGIN_DATA; unset CLAUDE_PLUGIN_DATA
    data_dir && [ "$D" != "$_cpd" ] && _s="$_s (warning: data folder mismatch, $D vs $_cpd)"
    D=$_cpd
  fi
  echo "$_s"
}

line() { printf '%-5s %s\n' "$1" "$2"; [ -n "${3:-}" ] && printf '      -> %s\n' "$3"; [ "$1" = FAIL ] && _red=$((_red + 1)); return 0; }
parts_ok() { for _p in "$@"; do is_done "$_p" || return 1; done; }

cmd_doctor() {
  if [ "${1:-}" = --brief ]; then need_data_dir; pins_file; brief; return 0; fi
  _red=0; FIX="say 'set up Video Editing'"
  if [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = 1 ]; then line OK "Apple Silicon Mac"; else line FAIL "Apple Silicon Mac: this Mac has an Intel processor" "Video Editing needs an M1 or newer Mac"; fi
  _v=$(sw_vers -productVersion)
  if [ "$(echo "$_v" | cut -d. -f1)" -ge 14 ] 2>/dev/null; then line OK "macOS $_v"; else line FAIL "macOS $_v" "update to macOS 14 or newer"; fi
  need_data_dir; pins_file; ve_env
  _left=0; for _i in $(missing); do _b=$(pin_row "$_i" | cut -f5); _left=$((_left + ${_b:-500000000})); done
  _free=$(( $(df -k "$D" | awk 'NR == 2 { print $4 }') * 1024 ))
  if [ "$_free" -ge $((_left + 5000000000)) ]; then line OK "Free space: $(gb "$_free") GB"; else line FAIL "Free space: $(gb "$_free") GB, setup and your videos need about $(gb $((_left + 5000000000))) GB" "free up space on this Mac"; fi
  if parts_ok ffmpeg ffprobe && smoke ffmpeg "$D/bin" && smoke ffprobe "$D/bin"; then line OK "Video tools (ffmpeg, ffprobe)"; else forget ffmpeg ffprobe; line FAIL "Video tools (ffmpeg, ffprobe): missing or broken" "$FIX"; fi
  if parts_ok uv && smoke uv "$D/bin" "$(pin_row uv | cut -f2)"; then line OK "Python installer (uv)"; else forget uv; line FAIL "Python installer (uv): missing or broken" "$FIX"; fi
  parts_ok python || forget python
  if parts_ok python app && "$D/venv/bin/python" -I -c 'import PIL, numpy, jsonschema' 2>/dev/null; then line OK "Python $PY_VERSION and the Video Editing libraries"; else forget app; line FAIL "Python and the Video Editing libraries: missing or broken" "$FIX"; fi
  if parts_ok whisperx; then line OK "Transcription engine (WhisperX)"; else forget whisperx; line FAIL "Transcription engine (WhisperX): missing or broken" "$FIX"; fi
  _bad=; _mids=$(pin_ids | grep -vE '^(ffmpeg|ffprobe|uv)$')
  for _i in $_mids; do
    _r=$(pin_row "$_i"); _dest=$(echo "$_r" | cut -f7); _k=$(echo "$_r" | cut -f6)
    if ! is_done "$_i"; then _bad="$_bad $_i"
    elif [ "$_k" = file ] && [ "$(stat -f %z "$D/$_dest" 2>/dev/null)" != "$(echo "$_r" | cut -f5)" ]; then _bad="$_bad $_i"
    elif [ "${1:-}" = --deep ] && [ "$_k" = file ] && [ "$(shasum -a 256 "$D/$_dest" | cut -d' ' -f1)" != "$(echo "$_r" | cut -f4)" ]; then _bad="$_bad $_i"
    elif [ "$_k" != file ] && [ -z "$(ls -A "$D/$_dest" 2>/dev/null)" ]; then _bad="$_bad $_i"
    fi
  done
  if [ -z "$_bad" ]; then line OK "Speech, timing and voice models"
  else
    forget $_bad
    line FAIL "Models missing or damaged:$_bad" "$FIX"
  fi
  if [ "${1:-}" = --deep ] && [ $_red = 0 ]; then
    _t=$(mktemp -d "$D/setup/deep.XXXXXX")
    say -o "$_t/t.aiff" "Testing one two three, the mountain trip." && "$D/bin/ffmpeg" -v error -y -i "$_t/t.aiff" -ar 16000 -ac 1 "$_t/t.wav" &&
      "$D/whisperx/bin/whisperx" "$_t/t.wav" --model "$VE_WHISPER_MODEL" --language en --device cpu --compute_type int8 --batch_size 4 \
        --vad_method silero --output_format json --output_dir "$_t" --print_progress False --log-level warning > "$_t/log" 2>&1
    if grep -qi mountain "$_t/t.json" 2>/dev/null; then line OK "Test transcription (offline)"; else line FAIL "Test transcription failed (details in $_t/log)" "$FIX"; fi
    grep -qi mountain "$_t/t.json" 2>/dev/null && rm -rf "${_t:?}"
  fi
  if [ -x /usr/bin/avconvert ]; then line OK "avconvert (iPhone HDR clips)"; else line FAIL "avconvert is missing" "update macOS"; fi
  if [ -d /Applications/CapCut.app ] || [ -d "$HOME/Applications/CapCut.app" ]; then line OK "CapCut desktop"; else line WARN "CapCut desktop is not installed" "install CapCut to get editable drafts; MP4 export works without it"; fi
  _cd=${VE_CONFIG:-$HOME/.config/${VE_APP:-video-editor}}; _cfg=$_cd/config.json
  if ! { grep -q '"talk_style"' "$_cfg" 2>/dev/null && grep -q '"short_style"' "$_cfg" 2>/dev/null; }; then line WARN "No style chosen yet" "say 'set up Video Editing' and pick a style"
  elif cat "$_cd"/styles/*/approved.json 2>/dev/null | grep -qE '"sha"|"[0-9a-f]{64}"'; then line OK "Styles chosen (customized)"
  elif grep -q '"style_pending"' "$_cfg" 2>/dev/null; then line WARN "Style not customized yet: add videos in Your stuff" "say 'customize my style'"
  else line OK "Styles chosen (starter)"; fi
  echo
  if [ $_red = 0 ]; then echo "doctor: ready"; else echo "doctor: $_red to fix. Say 'set up Video Editing'."; return 1; fi
}

style_exists() { [ -f "$ROOT/styles/$1/style.json" ] || [ -f "$ROOT/../styles/$1/style.json" ]; }

cmd_style() {
  need_data_dir
  case ${1:-} in
    starter | custom) ;;
    *) die 2 "usage: ve setup-style starter|custom" ;;
  esac
  [ -x "$D/venv/bin/python" ] || die 1 "Finish setup first: say 'set up Video Editing'."
  for _s in "$STARTER_TALK" "$STARTER_SHORT"; do
    style_exists "$_s" || die 1 "The starter style '$_s' is not in this version of Video Editing, so nothing was changed. Update the plugin, then try again."
  done
  "$D/venv/bin/python" -I -c '
import json, os, sys, tempfile
p, talk, short, mode = sys.argv[1:5]
p = os.path.realpath(p)
d = {}
if os.path.exists(p):
    try:
        d = json.load(open(p))
    except ValueError:
        d = None
    if not isinstance(d, dict):
        sys.exit(f"{p} is not valid settings (JSON), so Video Editing left it alone. Fix or delete it, then try again.")
os.makedirs(os.path.dirname(p), exist_ok=True)
d["talk_style"], d["short_style"] = talk, short
if mode == "custom":
    d["style_pending"] = "custom"
else:
    d.pop("style_pending", None)
mode = os.stat(p).st_mode & 0o7777 if os.path.exists(p) else 0o644
fd, tmp = tempfile.mkstemp(dir=os.path.dirname(p), prefix=".config.json.")
os.fchmod(fd, mode)
with os.fdopen(fd, "w") as f:
    json.dump(d, f, indent=2, ensure_ascii=False)
    f.write("\n")
os.replace(tmp, p)
if mode == "custom":
    print(f"Your style starts from the starter styles ({talk} for talking videos, {short} for short videos) until it is learned. Next: add videos in Your stuff.")
else:
    print(f"Styles set: talking videos use {talk}, short videos use {short}.")
' "${VE_CONFIG:-$HOME/.config/${VE_APP:-video-editor}}/config.json" "$STARTER_TALK" "$STARTER_SHORT" "$1"
}

cmd_run() {
  _s=${1:-}
  [ -n "$_s" ] || die 2 "usage: ve run <script in vlog-edit/scripts> [args]"
  shift
  case $_s in
    /* | *..*) die 2 "ve run: give the name of a script inside vlog-edit/scripts" ;;
    *.py | *.sh) ;;
    *) die 2 "ve run: only .py and .sh scripts" ;;
  esac
  _dir=$ROOT/skills/vlog-edit/scripts
  [ -f "$_dir/$_s" ] || die 2 "ve run: there is no $_s in vlog-edit/scripts"
  if data_dir; then
    need_data_dir
    pins_file
    ve_env
    is_done app && [ -x "$VE_PYTHON" ] || die 1 "Finish setup first: say 'set up Video Editing'."
  else
    VE_PYTHON=${VE_PYTHON:-$(cd "$ROOT/.." && pwd -P)/.venv/bin/python}
    [ -x "$VE_PYTHON" ] || die 1 "ve run (source checkout): $VE_PYTHON does not exist. Create the repo .venv or set VE_PYTHON."
    export VE_PYTHON
  fi
  case $_s in
    *.py) exec "$VE_PYTHON" "$_dir/$_s" "$@" ;;
    *) exec bash "$_dir/$_s" "$@" ;;
  esac
}
