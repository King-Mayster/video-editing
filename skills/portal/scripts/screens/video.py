"""Your video (step 1): the Brief, and three pockets (Raw footage, Audio, Assets) that take uploads into folders the server picks."""
import hashlib
import time
from pathlib import Path

import brief
import kit
import portal_server as core
import runs
import upload
from portal_server import JOB, LOCK
from upload import MB, WRONG, files

ID = "video"
TITLE = "Your video"
TYPES = ("brief", "upload")
BRIEF = JOB / "edit" / "brief.json"
SCRIPT = JOB / "edit" / "script.txt"
SCRIPT_MAX = 20_000
VIDEO, AUDIO, IMAGE, FONT, DOC = (".mov", ".mp4", ".m4v"), (".mp3", ".m4a", ".wav"), (".png", ".jpg", ".jpeg"), (".ttf", ".otf"), (".pdf", ".txt", ".md")
# pocket -> [(extensions, folder, cap, kind, needs the rights box)]
POCKETS = {
    "raw": [(VIDEO, JOB / "input/raw", 50_000 * MB, "video", False)],
    "vo": [(AUDIO, JOB / "audio/vo", 200 * MB, "audio", False)],
    "music": [(AUDIO, JOB / "input/music", 200 * MB, "audio", True)],
    "kit": [(IMAGE, JOB / "input/kit/logo", 10 * MB, "image", False), (FONT, JOB / "input/kit/fonts", 20 * MB, "font", True),
            (DOC, JOB / "input/kit/docs", 20 * MB, "doc", False)],
}
REFUSE = {"raw": WRONG["video"], "vo": WRONG["audio"], "music": WRONG["audio"],
          "kit": "Assets take images (PNG or JPG), fonts (TTF or OTF) and docs (PDF, TXT or MD)."}


def ingest_run():
    """{clip: state} over every live ingest run ({} for a live run with no clips), None when none is live."""
    return runs.live(JOB, "ingest").get("ingest")


def clips():
    m = core.load(JOB / "input/manifest.json") or {}
    return [c for c in m.get("clips", []) if isinstance(c, dict) and c.get("clip") and not c.get("excluded")] if isinstance(m, dict) else []


def footage():
    run = ingest_run()
    live = run or {}
    out, seen = [], set()
    for c in clips():
        cid = str(c["clip"])
        seen.add(cid)
        proxy = JOB / str(c.get("proxy") or f"proxy/{cid}.mp4")
        st = live.get(cid)
        state = ("preparing" if st in ("queued", "working") else "failed" if st == "failed" else
                 "ready" if proxy.is_file() and JOB in proxy.resolve().parents else "waiting")
        try:
            dur = float(c.get("duration") or 0)
        except (TypeError, ValueError):
            dur = 0.0
        out.append({"name": cid, "state": state, "duration": round(dur, 2)})
    for f in files(JOB / "input/raw", VIDEO):
        stem = Path(f["name"]).stem
        if stem in seen:
            continue
        if f["state"] != "copying":
            f["state"] = "preparing" if live.get(stem) in ("queued", "working") else "waiting"
        out.append(f)
    return out, run


def view():
    b = brief.read(BRIEF)
    raw, run = footage()
    kit_files = {k: files(JOB / "input/kit" / k, exts) for k, exts in (("logo", IMAGE), ("fonts", FONT), ("docs", DOC))}
    for d in kit_files["docs"]:
        d["url"] = "/api/video/doc/" + d["name"]
    script = SCRIPT.read_text() if SCRIPT.is_file() else ""
    return {
        "brief": {"platform": b.get("platform"), "goal": b.get("goal", ""), "avoid": b.get("avoid", ""), "format": b.get("format"),
                  "format_by": brief.format_by(b), "saved_at": BRIEF.stat().st_mtime if b.get("platform") else None},
        "vo_mode": b.get("vo_mode"), "script": script,
        "raw": raw, "ingest": {"live": run is not None, "done": sum(1 for v in (run or {}).values() if v == "done"),
                               "total": len(run or {})},
        "vo": files(JOB / "audio/vo", AUDIO), "music": files(JOB / "input/music", AUDIO), "kit": kit_files,
        "stuff": kit.summary(),
    }


def state():
    if ingest_run() is not None:
        return "running"
    has = clips() or any(f["state"] == "ready" for f in files(JOB / "input/raw", VIDEO))
    return "done" if brief.read(BRIEF).get("platform") and has else "your_turn"


def log(changes):
    if changes:
        core.append([{"ts": time.time(), "type": "brief", "changes": changes}], screen=ID)


def save_brief(req):
    b = req.body if isinstance(req.body, dict) else None
    if b is None:
        return 400, {"error": "bad brief"}
    try:
        with LOCK:
            changes = brief.set_fields(JOB, {k: b.get(k, "") if k != "platform" else b.get(k) for k in ("platform", "goal", "avoid")})
            log(changes)
    except ValueError as e:
        return 400, {"error": str(e)}
    return 200, {"saved": len(changes), "brief": view()["brief"]}


def save_script(req):
    text = req.body.get("text") if isinstance(req.body, dict) else None
    if not isinstance(text, str) or len(text) > SCRIPT_MAX:
        return 400, {"error": f"The script can be up to {SCRIPT_MAX:,} characters."}
    with LOCK, brief.locked(SCRIPT):
        if (SCRIPT.read_text() if SCRIPT.is_file() else None) == text:
            return 200, {"saved": 0}
        brief.write_bytes(SCRIPT, text.encode())
        log({"script": {"sha256": hashlib.sha256(text.encode()).hexdigest(), "lines": len(text.splitlines())}})
    return 200, {"saved": 1}


def save_mode(req):
    try:
        with LOCK:
            changes = brief.set_fields(JOB, {"vo_mode": req.body.get("vo_mode") if isinstance(req.body, dict) else None})
            log(changes)
    except ValueError:
        return 400, {"error": "bad mode"}
    return 200, {"saved": len(changes)}


def take(req):
    q = lambda k: req.query.get(k, [""])[0]
    pocket, name = q("pocket"), upload.safe_name(q("name"))
    if pocket not in POCKETS:
        return 400, {"error": "unknown pocket"}
    spec = next((s for s in POCKETS[pocket] if Path(name).suffix.lower() in s[0]), None)
    if spec is None:
        return 415, {"error": REFUSE[pocket]}
    _, folder, cap, kind, own = spec
    if own and q("own") != "1":
        return 400, {"error": "Tick the box to say you own it or have the rights first."}
    code, out = upload.receive(req, folder, name, cap, kind)
    if code == 200:
        core.append([{"ts": time.time(), "type": "upload", "pocket": pocket, "file": out["file"], "size": out["size"], **({"own": True} if own else {})}], screen=ID)
    return code, out


take.raw = True
take.max_bytes = 50_000 * MB  # the largest pocket; each kind's own cap is checked in upload.receive


def doc(req):
    return core.inside(JOB / "input/kit/docs", req.rest)


ROUTES = {
    ("GET", "/api/video"): lambda req: (200, view()),
    ("GET", "/api/video/doc/"): doc,
    ("POST", "/api/video/brief"): save_brief,
    ("POST", "/api/video/script"): save_script,
    ("POST", "/api/video/mode"): save_mode,
    ("POST", "/api/video/upload"): take,
}
