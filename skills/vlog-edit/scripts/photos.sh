#!/usr/bin/env bash
# Photos.app access by album name or date range. Run as: ve run photos.sh albums | export "<album>" <dest> | export-dates <from> <to> <dest>
# <dest> must be a job's input/raw folder. Names and dates reach AppleScript as arguments, never as script text.
set -euo pipefail

say_denied() { echo "Photos is not allowed yet. Open System Settings > Privacy & Security > Automation, switch on Photos under Terminal (or Claude), then ask me again." >&2; }

osa() {  # osa <applescript> args... ; turn the permission error (-1743) into one plain sentence
  local err rc=0 out
  err=$(mktemp); out=$(osascript -e "$1" "${@:2}" 2>"$err") || rc=$?
  if [ $rc -ne 0 ]; then
    if grep -q -- '-1743' "$err"; then say_denied; else echo "Photos did not answer: $(tr '\n' ' ' <"$err")" >&2; fi
    rm -f "$err"; return 1
  fi
  rm -f "$err"; printf '%s\n' "$out"
}

dest_ok() {  # must be a job's input/raw folder (checked before and after the folder is made, so a link cannot lead elsewhere)
  local bad="photos: the destination must be inside the job's input/raw folder"
  case $1 in */input/raw | */input/raw/*) ;; *) echo "$bad" >&2; exit 2 ;; esac
  mkdir -p "$1"; DEST=$(cd "$1" && pwd -P)
  case $DEST in */input/raw | */input/raw/*) ;; *) echo "$bad" >&2; exit 2 ;; esac
}

date_ok() { [[ $1 =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] && date -j -f %Y-%m-%d "$1" +%Y-%m-%d >/dev/null 2>&1 || { echo "photos: '$1' is not a date like 2025-03-31" >&2; exit 2; }; }

ALBUMS='tell application "Photos"
  set out to ""
  repeat with a in albums
    set out to out & (name of a) & tab & (count of media items of a) & linefeed
  end repeat
  return out
end tell'

EXPORT_ALBUM='on run argv
  tell application "Photos"
    if not (exists album (item 1 of argv)) then error "no album called " & (item 1 of argv) number -1728
    set items_ to media items of album (item 1 of argv)
    with timeout of 3600 seconds
      export items_ to (POSIX file (item 2 of argv) as alias) with using originals
    end timeout
    return (count of items_) & " items exported"
  end tell
end run'

EXPORT_DATES='on run argv
  set d1 to current date
  set day of d1 to 1
  set {year of d1, month of d1, day of d1, time of d1} to {(item 1 of argv) as integer, (item 2 of argv) as integer, (item 3 of argv) as integer, 0}
  set d2 to current date
  set day of d2 to 1
  set {year of d2, month of d2, day of d2, time of d2} to {(item 4 of argv) as integer, (item 5 of argv) as integer, (item 6 of argv) as integer, 86399}
  tell application "Photos"
    set items_ to media items whose date ≥ d1 and date ≤ d2
    if (count of items_) is 0 then return "0 items in that range"
    with timeout of 3600 seconds
      export items_ to (POSIX file (item 7 of argv) as alias) with using originals
    end timeout
    return (count of items_) & " items exported"
  end tell
end run'

case "${1:-}" in
  albums) osa "$ALBUMS" ;;
  export)
    [ $# -eq 3 ] || { echo "usage: photos.sh export \"<album>\" <dest>" >&2; exit 2; }
    dest_ok "$3"; osa "$EXPORT_ALBUM" "$2" "$DEST" ;;
  export-dates)
    [ $# -eq 4 ] || { echo "usage: photos.sh export-dates <YYYY-MM-DD> <YYYY-MM-DD> <dest>" >&2; exit 2; }
    date_ok "$2"; date_ok "$3"; [[ $2 < $3 || $2 == "$3" ]] || { echo "photos: the first date is after the second" >&2; exit 2; }
    dest_ok "$4"
    IFS=- read -r y1 m1 d1 <<<"$2"; IFS=- read -r y2 m2 d2 <<<"$3"
    osa "$EXPORT_DATES" "$y1" "$((10#$m1))" "$((10#$d1))" "$y2" "$((10#$m2))" "$((10#$d2))" "$DEST" ;;
  *) echo "usage: photos.sh albums | export \"<album>\" <dest> | export-dates <YYYY-MM-DD> <YYYY-MM-DD> <dest>" >&2; exit 2 ;;
esac
