"""Claude's note that a gate card is pending, for the Your videos home: <job>/edit/gate.json (code-owned, written only here).

  gate.py <job> open <screen> [question]    screen: video clips plan graphics screening send
  gate.py <job> close

The question is stored without control characters, cut at 120 characters. `ve portal <job>` removes the file on start.
"""
import re
import sys
import time
from pathlib import Path

import brief

SCREENS = ("video", "clips", "plan", "graphics", "screening", "send")
USAGE = "usage: ve gate <job folder> open <screen> [question] | ve gate <job folder> close  (screen: " + ", ".join(SCREENS) + ")"


def main(argv):
    if len(argv) < 2 or argv[1] not in ("open", "close") or (argv[1] == "open" and len(argv) < 3) or (argv[1] == "close" and len(argv) > 2):
        return USAGE
    job = Path(argv[0])
    if not job.is_dir():
        return f"ve gate: there is no job folder at {job}"
    if (job / "edit").is_symlink():
        return f"ve gate: {job / 'edit'} is a link to somewhere else, so nothing was written"
    path = job / "edit/gate.json"
    if argv[1] == "close":
        with brief.locked(path):
            path.unlink(missing_ok=True)
        return None
    if argv[2] not in SCREENS:
        return f"ve gate: {argv[2]} is not a screen ({', '.join(SCREENS)})"
    q = re.sub(r"[\x00-\x1f\x7f]", "", " ".join(argv[3:])).strip()[:120]
    brief.update(path, lambda d: {"open": argv[2], "since": time.time(), **({"question": q} if q else {})})
    return None


if __name__ == "__main__":
    err = main(sys.argv[1:])
    if err:
        print(err, file=sys.stderr)
        sys.exit(2)
