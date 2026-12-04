"""Send: what was exported, read only. The CapCut draft is "ready" only when its verify_draft check passed (out/exports.json);
the MP4's shape, length and size come from the file itself (ffprobe). The format choice is the chat's gate, not a button."""
import json
import os
import subprocess
from pathlib import Path

import portal_server as core
from portal_server import JOB

ID = "send"
TITLE = "Send"
TYPES = ()
PROBED = {}


def exports(job=JOB):
    d = core.load(job / "out" / "exports.json")
    rows = d.get("exports") if isinstance(d, dict) else None
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def probe(f):
    st = f.stat()
    key = (str(f), st.st_mtime, st.st_size)
    if key not in PROBED:
        fp = str(Path(core.FFMPEG).with_name("ffprobe")) if os.sep in core.FFMPEG else "ffprobe"
        r = subprocess.run([fp, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration",
                            "-of", "json", str(f)], capture_output=True, text=True)
        try:
            j = json.loads(r.stdout)
            s = j["streams"][0]
            PROBED[key] = {"w": int(s["width"]), "h": int(s["height"]), "duration": round(float(j["format"]["duration"]), 1)}
        except (ValueError, KeyError, IndexError, TypeError):
            PROBED[key] = None
    return PROBED[key]


def capcut(job=JOB):
    c = [r for r in exports(job) if r.get("kind") == "capcut"]
    if not c:
        return {"state": "none"}
    r, ch = c[-1], c[-1].get("checks")
    ok = isinstance(ch, dict) and ch.get("failed") == 0 and isinstance(ch.get("passed"), int) and ch["passed"] > 0
    return {"state": "ready" if ok else "failed", "name": str(r.get("name") or ""), "take": r.get("take"),
            "passed": ch.get("passed") if isinstance(ch, dict) else None, "failed": ch.get("failed") if isinstance(ch, dict) else None}


def mp4():
    listed = [core.inside(JOB, str(r.get("file", ""))) for r in exports() if r.get("kind") == "mp4"]
    files = [f for f in listed if f and f.suffix == ".mp4"] or sorted((JOB / "out").glob("*.mp4"), key=lambda p: p.stat().st_mtime)
    files = [f for f in files if JOB in f.parents and core.inside(JOB, str(f.relative_to(JOB)))]
    if not files:
        return {"state": "none"}
    f = files[-1]
    p = probe(f)
    if p is None:
        return {"state": "none"}
    shape = "vertical" if p["h"] > p["w"] else "youtube"
    return {"state": "ready", "file": str(f.relative_to(JOB)), "name": f.name, "size": f.stat().st_size, **p, "shape": shape}


def state(job=JOB):
    """Done once a verified CapCut draft or an mp4 entry inside the job exists. Your videos calls it with another job folder (resolved)."""
    mp4s = [r for r in exports(job) if r.get("kind") == "mp4" and core.inside(job, str(r.get("file", "")))]
    return "done" if capcut(job)["state"] == "ready" or mp4s else None


ROUTES = {("GET", "/api/send"): lambda req: (200, {"capcut": capcut(), "mp4": mp4()})}
