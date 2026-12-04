"""Graphics: one still per graphic of the newest take (on-screen text that is not a caption, and pictures laid over the cut
that are not the creator's footage), cut from that take's own file at the graphic's midpoint, shown in the take's format frame
with the stylecfg.FORMATS safe zone. Looks right / a note per graphic (gfx_ok, gfx_note)."""
import importlib
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

import portal_server as core
from portal_server import JOB, LOCK

ID = "graphics"
TITLE = "Graphics"
TYPES = ("gfx_ok", "gfx_note")
VLOG = Path(__file__).resolve().parents[3] / "vlog-edit" / "scripts"
STILLS = JOB / "log" / "portal"
FF = threading.Semaphore(2)
SHOWN = {"hook-title": "Opening title", "hook-sub": "Opening line", "location-title": "Place name", "section-label": "Section label",
         "context-line": "Context line", "series-title": "Series name", "series-day": "Episode number", "series-tag": "Show tag"}


def vlog(name):
    if str(VLOG) not in sys.path:
        sys.path.insert(0, str(VLOG))
    return importlib.import_module(name)


def newest():
    """(take record, its EDL) for the newest take whose file and EDL snapshot exist, else (None, None)."""
    try:
        tl = vlog("timeline")
    except ImportError:
        return None, None
    for r in reversed(tl.takes(JOB)):
        edl = tl.edl_of(JOB, r) if core.inside(JOB, str(r.get("file", ""))) else None
        if edl:
            return r, edl
    return None, None


def picture(clip):
    for pre, name in (("gfx-", "Graphic"), ("logo-", "Logo"), ("meme-", "Reaction picture")):
        if clip.startswith(pre):
            return name
    return "Photo"


def items(edl):
    footage = {str(c.get("clip")) for c in (core.load(JOB / "input" / "manifest.json") or {}).get("clips", []) if isinstance(c, dict)}
    out = [{"id": x["id"], "kind": SHOWN.get(x["kind"], "Text on screen"), "text": x["content"].replace("\n", " "), "t": x["t"],
            "dur": x["dur"], "x": x.get("x", 0), "y": x.get("y", 0)}
           for x in edl.get("text", []) if x.get("kind") != "caption"]
    for s in vlog("timeline").segments(edl, "overlay"):
        if s["clip"] not in footage and not (JOB / "transcript" / f"{s['clip']}.json").is_file():
            out.append({"id": s["id"], "kind": picture(s["clip"]), "text": "", "t": s["t"], "dur": s["dur"]})
    return sorted(out, key=lambda g: g["t"])


def fmt(edl):
    try:
        forms = vlog("stylecfg").FORMATS
    except (ImportError, SystemExit):
        return None
    return next(({"name": f["name"], "frame": f["frame"], "safe": f["safe"]} for f in forms.values()
                 if f["frame"] == [edl["width"], edl["height"]]), None)


def view():
    rec, edl = newest()
    if rec is None:
        return {"take": None}
    rows = [r for r in core.feedback_lines() if r.get("screen") == ID and r.get("take") == rec["n"]]
    gs = items(edl)
    for g in gs:
        last = [r for r in rows if r.get("segment") == g["id"]]
        g["ok"] = bool(last) and last[-1]["type"] == "gfx_ok"
        g["notes"] = [r["text"] for r in last if r["type"] == "gfx_note"]
    return {"take": rec["n"], "format": fmt(edl), "width": edl["width"], "height": edl["height"], "graphics": gs}


def state():
    v = view()
    if not v["take"] or not v["graphics"]:
        return None
    return "done" if all(g["ok"] for g in v["graphics"]) else "your_turn"


def still(req):
    rec, edl = newest()
    if rec is None or not re.fullmatch(r"[\w.-]+", req.rest or ""):
        return None
    g = next((g for g in items(edl) if g["id"] == req.rest), None)
    if g is None:
        return None
    STILLS.mkdir(parents=True, exist_ok=True)
    out = STILLS / f"gfx-{rec['edl_sha'][:12]}-take{rec['n']}-{g['id']}.jpg"
    if out.exists():
        return out
    tmp = out.with_name(f"{out.stem}.{secrets.token_hex(4)}.part.jpg")
    with FF:
        r = subprocess.run([core.FFMPEG, "-v", "error", "-y", "-ss", f"{g['t'] + g['dur'] / 2:.3f}", "-i", str(JOB / rec["file"]),
                            "-frames:v", "1", "-vf", "scale=720:-2", "-q:v", "3", str(tmp)], capture_output=True)
    if r.returncode or not tmp.exists():
        tmp.unlink(missing_ok=True)
        return None
    os.replace(tmp, out)
    return out


def record(kind):
    def handler(req):
        b = req.body if isinstance(req.body, dict) else {}
        with LOCK:
            rec, edl = newest()
            if rec is None or b.get("segment") not in {g["id"] for g in items(edl)}:
                return 400, {"error": "unknown graphic"}
            row = {"ts": time.time(), "type": kind, "batch": os.urandom(4).hex(), "segment": b["segment"], "take": rec["n"]}
            if kind == "gfx_note":
                t = b.get("text")
                if not isinstance(t, str) or not t.strip() or len(t) > 2000:
                    return 400, {"error": "bad note"}
                row["text"] = " ".join(t.split())
            core.append([row], screen=ID)
        return 200, {"saved": 1}
    return handler


ROUTES = {
    ("GET", "/api/graphics"): lambda req: (200, view()),
    ("GET", "/api/graphics/still/"): still,
    ("POST", "/api/graphics/ok"): record("gfx_ok"),
    ("POST", "/api/graphics/note"): record("gfx_note"),
}
