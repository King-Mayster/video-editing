"""Plan: the route's plan file (edit/story.json vlog, edit/beats.json short, edit/inserts.json talk) shown as beats through one
adapter per route; Looks right / a note per beat (beat_ok, beat_note), each tied to the plan_rev the server saw."""
import hashlib
import json
import os
import re
import time

import portal_server as core
from portal_server import JOB, LOCK

ID = "plan"
TITLE = "Plan"
TYPES = ("beat_ok", "beat_note")
PLANS = ("edit/story.json", "edit/beats.json", "edit/inserts.json")  # same order as vlog-edit timeline.plan_file


def words(key):
    """Transcript words (punctuation-only tokens dropped, as the assemblers index them) or [] when there is none."""
    if not isinstance(key, str) or not re.fullmatch(r"[\w.-]+", key):
        return []
    tj = core.load(JOB / "transcript" / f"{key}.json") or {}
    ws = [str(w.get("word", "")).strip() for w in tj.get("word_segments", []) if isinstance(w, dict)]
    return [w for w in ws if re.search(r"\w", w)]


def span(ws, a, b):
    return " ".join(ws[a: b + 1]) if isinstance(a, int) and isinstance(b, int) and 0 <= a <= b < len(ws) else ""


def short(d):
    out = []
    for i, b in enumerate(d["beats"]):
        if "raw" in b:
            r = b["raw"]
            out.append({"id": f"beat-{b['beat']}", "line": "Your own sound from this clip", "how": "Camera sound",
                        "clips": [r["clip"]] if r.get("clip") else []})
        else:
            out.append({"id": f"beat-{b['beat']}", "line": " ".join(words(b.get("vo"))) or f"Voiceover line {i + 1}",
                        "how": "Your voiceover", "clips": [s["clip"] for s in b.get("shots", []) if s.get("clip")],
                        "stills": sum(1 for s in b.get("shots", []) if s.get("still_id"))})
    return out


def talk(d):
    ws = words(d.get("take"))
    out = []
    if d.get("hook"):
        out.append({"id": "hook", "at": -1, "line": d["hook"].get("headline", "").replace("\n", " "), "how": "Opening title", "clips": []})
    for i, k in enumerate(d.get("kills", [])):
        out.append({"id": f"cut-{i + 1}", "at": k.get("from", 0), "line": span(ws, k.get("from"), k.get("to")), "how": "Cut out",
                    "why": k.get("why", ""), "clips": []})
    shown = {"paper_card": "Card on screen", "still": "Photo on screen", "logo": "Logo on screen", "footage": "Your clip over it",
             "meme": "Reaction picture", "text": "Text on screen"}
    for i, x in enumerate(d.get("inserts", [])):
        out.append({"id": f"insert-{i + 1}", "at": x.get("word", 0),
                    "line": span(ws, x.get("word"), x.get("until_word", x.get("word"))) or x.get("heading", ""),
                    "how": shown.get(x.get("kind"), "On screen"), "clips": [x["clip"]] if x.get("clip") else []})
    return sorted(out, key=lambda b: b["at"] if isinstance(b["at"], int) else 0)


def vlog(d):
    out = [{"id": "establishing", "line": d["establishing"].get("why", ""), "how": "Opening shot", "clips": [d["establishing"]["clip"]]},
           {"id": "cold-open", "line": "; ".join(p.get("why", "") for p in d["sizzle"]), "how": "Music only",
            "clips": [p["clip"] for p in d["sizzle"]]},
           {"id": "intro", "line": d["intro"].get("why", ""), "how": "Said on camera", "clips": [d["intro"]["clip"]]}]
    for i, e in enumerate(d["events"]):
        takes = e.get("takes", [])
        out.append({"id": f"event-{i + 1}", "title": e.get("label") or "", "line": " ".join(t.get("why", "") for t in takes),
                    "how": "Said on camera" if takes else "Music only",
                    "clips": list(dict.fromkeys([t["clip"] for t in takes] + list(e.get("montage_pool", []))))})
    return out


ADAPT = {"edit/story.json": vlog, "edit/beats.json": short, "edit/inserts.json": talk}


def plan():
    """(beats, plan_rev, route file) or (None, None, None) for no plan, an unknown shape or broken JSON (FM P2)."""
    rel = next((p for p in PLANS if (JOB / p).is_file()), None)
    if rel is None:
        return None, None, None
    raw = (JOB / rel).read_bytes()
    try:
        beats = ADAPT[rel](json.loads(raw))
        assert isinstance(beats, list) and beats
        for b in beats:
            b["clips"] = [c for c in b["clips"] if isinstance(c, str)]
    except Exception:
        return None, None, rel
    return beats, hashlib.sha256(raw).hexdigest(), rel


def mine(rows):
    return [r for r in rows if r.get("screen") == ID and r.get("type") in TYPES]


def view():
    beats, rev, rel = plan()
    if beats is None:
        return {"ready": False}
    rows = mine(core.feedback_lines())
    for b in beats:
        last = [r for r in rows if r.get("beat") == b["id"] and r.get("plan_rev") == rev]
        b["ok"] = bool(last) and last[-1]["type"] == "beat_ok"
        b["notes"] = [{"text": r.get("text", ""), "ts": r.get("ts"), "earlier": r.get("plan_rev") != rev}
                      for r in rows if r.get("beat") == b["id"] and r["type"] == "beat_note"]
        b.pop("at", None)
    return {"ready": True, "route": {"edit/story.json": "vlog", "edit/beats.json": "short", "edit/inserts.json": "talk"}[rel],
            "plan_rev": rev, "beats": beats}


def state():
    v = view()
    if not v["ready"]:
        return None
    return "done" if all(b["ok"] for b in v["beats"]) else "your_turn"


def record(kind):
    def handler(req):
        b = req.body if isinstance(req.body, dict) else {}
        with LOCK:
            beats, rev, _ = plan()
            if beats is None or b.get("beat") not in {x["id"] for x in beats}:
                return 400, {"error": "unknown beat"}
            row = {"ts": time.time(), "type": kind, "batch": os.urandom(4).hex(), "beat": b["beat"], "plan_rev": rev}
            if kind == "beat_note":
                t = b.get("text")
                if not isinstance(t, str) or not t.strip() or len(t) > 2000:
                    return 400, {"error": "bad note"}
                row["text"] = " ".join(t.split())
            core.append([row], screen=ID)
        return 200, {"saved": 1}
    return handler


ROUTES = {
    ("GET", "/api/plan"): lambda req: (200, view()),
    ("POST", "/api/plan/ok"): record("beat_ok"),
    ("POST", "/api/plan/note"): record("beat_note"),
}
