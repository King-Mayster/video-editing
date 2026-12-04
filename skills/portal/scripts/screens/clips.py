"""Clips screen: labels, names, states and quotes from the shot logs, transcripts and run files (all code);
relabel/rename/hide/show/undo rows (no `screen` key: they predate it).

State per clip, first match wins: done (valid log, prompt in ACCEPT) / failed (the live run says so) / second_look (live
shotlog lease) / rewatching (failed log, live lease working on it) / failed (failed log) / reviewing (live shotlog lease) /
preparing (live ingest lease) / not_reviewed (proxy) / not_ready.
Run states come from every live run of the stage (scripts/runs.py; vlog-edit/scripts/progress.py writes one file per run);
a clip in two live runs takes the newest-started run's state."""
import re
import secrets
import subprocess
import threading
import time

import portal_server as core
import runs
from portal_server import JOB, LOCK, load

ID = "clips"
TITLE = "Clips"
LABELS = ("talking-head", "talking", "b-roll", "action", "unusable")
ACCEPT = {"shotlog-v3", "shotlog-v4", "shotlog-v5"}  # as vlog-edit/scripts/shotlog.py: a valid v3/v4 log is done
SMALL = {"a", "an", "the", "of", "in", "into", "inside", "on", "at", "to", "with", "and", "or", "from", "for", "by", "while", "as",
         "is", "are", "his", "her", "their", "its", "what", "that", "no"}
LIVE = {"reviewing", "rewatching", "second_look", "preparing"}
EDITS = ("relabel", "rename", "hide", "show")
TYPES = (*EDITS, "undo")
FRAMES = JOB / "log" / "portal"
FF = threading.Semaphore(2)
FRAME_LOCKS = {}


def label(log):
    if not log.get("usable"):
        return "unusable"
    framing = log.get("talk_framing")
    if framing == "framed":
        return "talking-head"
    if framing == "selfie":
        return "talking"
    speech = (log.get("speech") or {}).get("has_speech")
    if framing is None and (log.get("shot_type") == "selfie-talk" or "talk" in log.get("scene_role", [])
                            or (log.get("shot_type") == "selfie-walk" and speech)):
        return "talking"
    if log.get("shot_type") == "action":
        return "action"
    return "b-roll"


def live_run(stage):
    return runs.live(JOB, stage).get(stage, {})


def quote(log, cid):
    """The transcript segment that overlaps the best moment, else the first; <= 90 chars, cut at a word boundary."""
    if not log or not (log.get("speech") or {}).get("has_speech"):
        return None
    segs = [x for x in ((load(JOB / "transcript" / f"{cid}.json") or {}).get("segments") or [])
            if isinstance(x, dict) and isinstance(x.get("text"), str) and x["text"].strip()]
    if not segs:
        return None
    bm = log.get("best_moment") or {}
    t0 = bm.get("t") if isinstance(bm.get("t"), (int, float)) else None
    t1 = t0 + (bm.get("dur") or 0) if t0 is not None else None
    hit = next((x for x in segs if t0 is not None and x.get("start", 0) < t1 and x.get("end", 0) > t0), segs[0])
    text = " ".join(hit["text"].split())
    if len(text) <= 90:
        return text
    return text[:90].rsplit(" ", 1)[0].rstrip(",;: ") + "\u2026"


def clip_name(log, cid):
    """The shot log's `name` (v5) when it is 2-5 words and <= 40 chars after stripping quotes and end punctuation; else the
    summary's first sentence, minus a leading "Someone, description,", up to its next comma, cut to 5 words and 40 chars on a
    word boundary, without trailing small words."""
    q = "\"'`\u201c\u201d\u2018\u2019 "
    n = " ".join(log["name"].split()).lstrip(q).rstrip(q + ".!?,;:\u2026") if isinstance(log.get("name"), str) else ""
    if 2 <= len(n.split()) <= 5 and len(n) <= 40:
        return n[0].upper() + n[1:]
    s = re.split(r"[.!?;:](?:\s|$)", log["summary"].strip() if isinstance(log.get("summary"), str) else "", maxsplit=1)[0]
    s = re.sub(r"^[^,]{1,30}, [^,]{1,60}, ", "", s).split(",")[0]
    words = s.split()[:5]
    while len(" ".join(words)) > 40:
        words.pop()
    while words and (words[-1].lower() in SMALL or words[-1].endswith(("'s", "\u2019s"))):
        words.pop()
    s = " ".join(words)
    return s[0].upper() + s[1:] if s else cid


def shotlog(cid):
    """(valid log or None, failed: bool)."""
    failed = False
    for backend in ("claude_frames", "gemini_video"):
        log = load(JOB / "log" / backend / f"{cid}.json")
        if isinstance(log, dict) and log.get("status") != "failed" and log.get("summary") and log.get("prompt") in ACCEPT:
            return log, False
        failed = failed or (isinstance(log, dict) and log.get("status") == "failed")
    return None, failed


def manifest():
    m = load(JOB / "input" / "manifest.json") or {}
    clips = [c for c in m.get("clips", []) if isinstance(c, dict) and c.get("clip") and not c.get("excluded")]
    if clips:
        return clips
    ids = sorted({p.stem for b in ("claude_frames", "gemini_video") for p in (JOB / "log" / b).glob("*.json") if not p.name.startswith("_")})
    return [{"clip": i, "proxy": f"proxy/{i}.mp4"} for i in ids]


def live_edits(lines):
    undone = {x.get("batch") for x in lines if x.get("type") == "undo"}
    return [x for x in lines if x.get("type") in EDITS and x.get("batch") not in undone]


def clips():
    edits = live_edits(core.feedback_lines())
    review, ingest = live_run("shotlog"), live_run("ingest")
    listed = manifest()
    known = {str(c["clip"]) for c in listed}
    listed += [{"clip": c} for c in ingest if c not in known]  # first ingest: no manifest until it ends
    out = {}
    for c in listed:
        cid = str(c["clip"])
        log, failed = shotlog(cid)
        proxy = JOB / str(c.get("proxy") or f"proxy/{cid}.mp4")
        has_proxy = proxy.is_file() and JOB in proxy.resolve().parents
        rs, gs = review.get(cid), ingest.get(cid)
        state = ("done" if log else "failed" if rs == "failed" else "second_look" if rs == "second_look"
                 else "rewatching" if failed and rs == "working" else "failed" if failed
                 else "reviewing" if rs in ("queued", "working") else "preparing" if gs in ("queued", "working")
                 else "not_reviewed" if has_proxy else "not_ready")
        dur = (log or {}).get("duration") or c.get("duration") or 0
        try:
            dur = float(dur)
        except ValueError:
            dur = 0.0
        out[cid] = {
            "id": cid, "duration": round(dur, 2), "hidden": False,
            "state": state, "quote": quote(log, cid),
            "label": label(log) if log else None,
            "name": clip_name(log, cid) if log else cid, "summary": (log or {}).get("summary", ""),
            "reason": (log["quality"].get("notes") or "Nothing usable in this clip") if log and label(log) == "unusable"
                      else (log or {}).get("best_moment", {}).get("why", ""),
            "video": str(proxy.relative_to(JOB)) if has_proxy else None,
            # display size after rotation (ingest manifest): cards and the player keep the clip's own shape
            "w": c.get("width") if isinstance(c.get("width"), int) else None,
            "h": c.get("height") if isinstance(c.get("height"), int) else None,
        }
    for e in edits:
        c = out.get(e.get("clip"))
        if not c:
            continue
        if e["type"] == "relabel" and e.get("to") in LABELS:
            c["label"] = e["to"]
        elif e["type"] == "rename" and isinstance(e.get("to"), str):
            c["name"] = e["to"]
        elif e["type"] in ("hide", "show"):
            c["hidden"] = e["type"] == "hide"
    batches = [x["batch"] for x in edits]
    total = len(review)
    return {"clips": list(out.values()), "can_undo": bool(batches), "job": JOB.name,
            "review": {"done": sum(v in ("done", "failed") for v in review.values()), "total": total} if total else None,
            "running": any(c["state"] in LIVE for c in out.values())}


def state():
    """Step chip: In progress while a run is live; Your turn once every clip is done or failed; else none."""
    lv = runs.live(JOB)
    if "shotlog" in lv or "ingest" in lv:
        return "running"
    cs = clips()["clips"]
    return "your_turn" if cs and all(c["state"] in ("done", "failed") for c in cs) else None


def frame(cid, n):
    view = {c["id"]: c for c in clips()["clips"]}.get(cid)
    if not view or not view["video"] or n not in ("1", "2"):
        return None
    FRAMES.mkdir(parents=True, exist_ok=True)
    out = FRAMES / f"{cid}-{n}.jpg"
    with LOCK:
        flock = FRAME_LOCKS.setdefault(out.name, threading.Lock())
    with flock:
        return out if out.exists() else make_frame(view, out, n)


def make_frame(view, out, n):
    t = max(view["duration"], 0.1) * (1 if n == "1" else 2) / 3
    tmp = out.with_name(f"{out.stem}.{secrets.token_hex(4)}.part.jpg")
    with FF:
        r = subprocess.run([core.FFMPEG, "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(JOB / view["video"]), "-frames:v", "1",
                            "-vf", "scale=360:-2", "-q:v", "4", str(tmp)], capture_output=True)
    if r.returncode or not tmp.exists():
        tmp.unlink(missing_ok=True)
        return None
    tmp.rename(out)
    return out


def apply(changes):
    if not isinstance(changes, list) or not changes or len(changes) > 2000:
        return 400, {"error": "bad request"}
    with LOCK:
        lines = core.feedback_lines()
        now = time.time()
        if changes == [{"type": "undo"}]:
            edits = live_edits(lines)
            if not edits:
                return 409, {"error": "nothing to undo"}
            rows = [{"ts": now, "type": "undo", "batch": edits[-1]["batch"]}]
        else:
            view = {c["id"]: c for c in clips()["clips"]}
            batch = secrets.token_hex(4)
            rows = []
            for c in changes:
                if not isinstance(c, dict) or c.get("type") not in EDITS or not isinstance(c.get("clip"), str) or c["clip"] not in view:
                    return 400, {"error": "bad change"}
                cur = view[c["clip"]]
                row = {"ts": now, "batch": batch, "type": c["type"], "clip": c["clip"]}
                if c["type"] == "relabel":
                    if c.get("to") not in LABELS or cur["state"] != "done":
                        return 400, {"error": "bad label"}
                    row |= {"from": cur["label"], "to": c["to"]}
                elif c["type"] == "rename":
                    to = c.get("to")
                    if not isinstance(to, str) or not to.strip() or len(to) > 120:
                        return 400, {"error": "bad name"}
                    row |= {"from": cur["name"], "to": " ".join(to.split())}
                rows.append(row)
        core.append(rows)
    return 200, {"saved": len(rows)}


def frame_route(req):
    m = re.fullmatch(r"([\w.-]+)/([12])", req.rest)
    return frame(m[1], m[2]) if m else None


ROUTES = {
    ("GET", "/api/clips"): lambda req: (200, clips()),
    ("GET", "/frame/"): frame_route,
    ("POST", "/feedback"): lambda req: apply(req.body),
}
