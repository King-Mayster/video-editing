"""ve portal-view <job>: the creator's Clips decisions, resolved by the Clips screen's own code, as {clip: {label, name, hidden, usable}}.
Read-only: nothing is started or written. Story and beat planning read this instead of re-deriving labels."""
import importlib.util
import json
import sys
from pathlib import Path

if len(sys.argv) != 2 or not Path(sys.argv[1]).is_dir():
    sys.exit("usage: ve portal-view <job folder>")
sys.argv = [__file__, sys.argv[1], "/dev/null"]  # portal_server reads the job from argv; served and registered only as __main__
import portal_server  # noqa: E402,F401

spec = importlib.util.spec_from_file_location("screens.clips", Path(__file__).resolve().parent / "screens" / "clips.py")
clips = importlib.util.module_from_spec(spec)
spec.loader.exec_module(clips)
# usable: reviewed (state done, a label), not labelled Unusable, and not hidden by the creator. A clip not reviewed yet (label null) or still being
# prepared by a first ingest (lane A's "preparing", only in the run file) is listed but never offered to the planner.
print(json.dumps({c["id"]: {"label": c["label"], "name": c["name"], "hidden": c["hidden"],
                            "usable": c.get("state") == "done" and c["label"] not in (None, "unusable") and not c["hidden"]}
                  for c in clips.clips()["clips"]}, indent=1, ensure_ascii=False))
