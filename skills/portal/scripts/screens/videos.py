"""Your videos: one card per job folder under DATA/projects, its lane computed by code from four cheap reads, first match wins:
running (a live progress run, runs.live) / waiting_ok (edit/gate.json from `ve gate`) / done (Send's own state(job)) / your_turn.
Status only: a card never acts on another job. The one file served from a job is <job>/log/portal/home.jpg (the card image),
made on first GET by reusing a frame the job already has, else one ffmpeg frame from the newest proxy (failure-modes/videos.md)."""
import importlib
import math
import os
import re
import stat
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import portal_server as core
import runs

ID = "videos"
TITLE = "Your videos"
TYPES = ()
STEPS = {"video": "Your video", "clips": "Clips", "plan": "Plan", "graphics": "Graphics", "screening": "Screening room", "send": "Send"}
DOING = {"ingest": "Getting your clips ready", "shotlog": "Watching your clips"}
JOB_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,80}")
JPEG = b"\xff\xd8\xff"
CTRL = re.compile(r"[\x00-\x1f\x7f]")
VLOG = Path(__file__).resolve().parents[3] / "vlog-edit" / "scripts"
LOCKS = {}
FF = threading.Semaphore(2)

try:  # a portal without vlog-edit still starts; the page then says it can't find the videos folder
    if str(VLOG) not in sys.path:
        sys.path.insert(0, str(VLOG))
    DATA = Path(importlib.import_module("userenv").DATA).resolve()
    JOBS = (DATA / "projects").resolve()
    # images only where the core's SERVE check accepts the folder (under DATA, no dot-named folder anywhere in the path):
    # anything else would stop the whole portal, so images go off and the home still works
    SERVE = (str(JOBS) + "/*/log/portal/home.jpg",) if DATA in JOBS.parents and not any(x.startswith(".") for x in JOBS.parts) else ()
except Exception:
    JOBS, SERVE = None, ()


def real(p):
    return p.exists() and not p.is_symlink()


def regular(p):
    """A regular file, not a symlink, FIFO or folder: the only thing this screen ever opens (a FIFO would hang the read)."""
    try:
        return stat.S_ISREG(os.lstat(p).st_mode)
    except OSError:
        return False


def num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def is_job(p):
    return not p.name.startswith(".") and not p.is_symlink() and p.is_dir() and (real(p / "edit") or real(p / "input/manifest.json"))


def jobs():
    """Direct children of JOBS only, never a request value; dot names, symlinks, files and plain folders are skipped."""
    try:
        return sorted(p for p in JOBS.iterdir() if is_job(p))
    except OSError:
        return []


def load(p):
    return core.load(p) if regular(p) else None


def exports_ok(job):
    """out/exports.json is absent or a regular file, so send.state(job) and send.exports(job) never open a FIFO."""
    f = job / "out/exports.json"
    return not os.path.lexists(f) or regular(f)


def mtime(p):
    try:
        return p.stat().st_mtime if not p.is_symlink() else 0
    except OSError:
        return 0


def gate(job):
    g = load(job / "edit/gate.json")
    if not isinstance(g, dict) or g.get("open") not in STEPS or num(g.get("since")) is None:
        return None
    q = g.get("question")
    return {"open": g["open"], "since": g["since"], "question": CTRL.sub("", q).strip()[:120] if isinstance(q, str) else ""}


def screen(sid):
    return next((m for m in getattr(core, "SCREENS", ()) if m.ID == sid), None)


def lane(job):
    """(lane, line, since, progress, exported) for one job folder."""
    if runs.live(job):  # any live stage, a lease with no clips included; runs.py skips FIFOs and a linked log/runs
        p = runs.progress(job)
        since = max((s for s in (num(d.get("started")) for d in runs.files(job) if runs.is_live(d)) if s is not None), default=None)
        line = f"{DOING.get(p['stage'], 'Working on it')}, {p['done']} of {p['total']}" if p and p.get("total") else "Working on it"
        return "running", line, since, p, None
    g = gate(job)
    if g:
        line = f"Claude asked: “{g['question']}”" if g["question"] else f"Claude is waiting for your OK on {STEPS[g['open']]}"
        return "waiting_ok", line, g["since"], None, None
    send = screen("send")
    try:
        done = send is not None and exports_ok(job) and send.state(job=job) == "done"
    except Exception:
        done = False
    if done:
        rows = send.exports(job)
        last = rows[-1] if rows else {}
        name = str(last.get("name") or Path(str(last.get("file") or "")).name or "your video")
        at = mtime(job / "out/exports.json") or None
        return "done", f"Exported {name}", at, None, {"name": name, "at": at}
    return "your_turn", None, None, None, None


def card(job):
    name = job.name.replace("-", " ").replace("_", " ").strip()
    name = name[:1].upper() + name[1:]
    ln, line, since, prog, exported = lane(job)
    touched = max([mtime(job / f) for f in ("edit/feedback.jsonl", "edit/gate.json", "out/exports.json", "edit/brief.json")]
                  + [mtime(p) for p in (job / "log/runs").glob("*.json")] + [mtime(job)])
    return {"id": job.name, "name": name, "lane": ln, "line": line or f"Say “open {name}” in the chat to carry on",
            "since": since, "touched": touched, "current": job.resolve() == core.JOB.resolve(), "progress": prog, "exported": exported,
            "thumb": bool(JOB_ID.fullmatch(job.name)) and source(job) is not None}


def view():
    if JOBS is None or not JOBS.is_dir():
        return {"root_ok": False, "jobs": []}
    return {"root_ok": True, "jobs": sorted((card(j) for j in jobs()), key=lambda c: -c["touched"])}


def files(folder, pattern):
    if not real(folder):
        return []
    return sorted((p for p in folder.glob(pattern) if not p.name.startswith(".") and real(p) and p.is_file()), key=mtime)


def is_jpeg(p):
    if not regular(p):
        return False
    try:
        with open(p, "rb") as fh:
            return fh.read(3) == JPEG
    except OSError:
        return False


def source(job):
    """(kind, path) to make home.jpg from: a Clips card frame, a Graphics still, a contact sheet (all JPEG, copied), else the
    newest proxy (one ffmpeg frame). None when the job has none of them."""
    portal = job / "log/portal"
    for folder, pattern in ((portal, "*-1.jpg"), (portal, "gfx-*.jpg"), (job / "log/sheets", "*-01.jpg")):
        hits = [p for p in files(folder, pattern) if ".part." not in p.name and is_jpeg(p)]
        if hits:
            return "copy", hits[-1]
    proxies = files(job / "proxy", "*.mp4")
    return ("frame", proxies[-1]) if proxies else None


def duration(f):
    fp = str(Path(core.FFMPEG).with_name("ffprobe")) if "/" in core.FFMPEG else "ffprobe"
    try:
        r = subprocess.run([fp, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)], capture_output=True,
                           text=True, timeout=30)
        d = float(r.stdout.strip())
    except (subprocess.TimeoutExpired, ValueError):
        return 0.0
    return d if math.isfinite(d) else 0.0


def make(job, out):
    src = source(job)
    if src is None:
        return
    if out.exists() and mtime(out) >= mtime(src[1]):
        return
    tmp = out.with_name(f".home.{threading.get_ident()}.part.jpg")
    try:
        if src[0] == "copy":
            shutil.copyfile(src[1], tmp)
        else:
            sem = getattr(screen("clips"), "FF", FF)
            with sem:
                subprocess.run([core.FFMPEG, "-v", "error", "-y", "-ss", f"{duration(src[1]) / 3:.2f}", "-i", str(src[1]), "-frames:v", "1",
                                "-vf", "scale=360:-2", "-q:v", "4", str(tmp)], capture_output=True, timeout=30)
        if is_jpeg(tmp):
            tmp.replace(out)
    except subprocess.TimeoutExpired:
        pass
    finally:
        tmp.unlink(missing_ok=True)


def thumb(req):
    """GET /api/videos/thumb/<job id>: <job>/log/portal/home.jpg or 404. Never a symlink, never outside the job, always a JPEG."""
    jid = req.rest
    if JOBS is None or not JOB_ID.fullmatch(jid):
        return None
    job = JOBS / jid
    if not is_job(job) or (job / "log").is_symlink():
        return None
    portal = job / "log/portal"
    out = portal / "home.jpg"
    if portal.is_symlink() or out.is_symlink():
        return None
    with core.LOCK:
        lock = LOCKS.setdefault(jid, threading.Lock())
    with lock:
        portal.mkdir(parents=True, exist_ok=True)
        make(job, out)
    try:
        ok = job.resolve() in out.resolve().parents and is_jpeg(out)
    except OSError:
        ok = False
    return out if ok else None


ROUTES = {("GET", "/api/videos"): lambda req: (200, view()), ("GET", "/api/videos/thumb/"): thumb}
