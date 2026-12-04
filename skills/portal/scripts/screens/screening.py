"""Screening room: takes (edit/takes.json, written by take.py), timecoded notes and keep ranges mapped to the take's own EDL
(timeline.py), "How this cut was built" (edit/explain/take-N.json), plan changes, and transcripts that become captions
(edit/captions_fix.json, written here; lane D's captionfix.py diffs a line and the assemblers apply it)."""
import hashlib
import importlib
import json
import os
import re
import sys
import time
from pathlib import Path

import portal_server as core
from portal_server import JOB, LOCK

ID = "screening"
TITLE = "Screening room"
TYPES = ("note", "keep", "plan_change", "caption_fix", "transcript_ok")
FIXES = JOB / "edit" / "captions_fix.json"
VLOG = Path(__file__).resolve().parents[3] / "vlog-edit" / "scripts"
MAXTEXT = 2000
SPEAKING = ("talk", "raw")  # segment roles whose own sound plays, so their words can become captions


def vlog(name):
    """A vlog-edit script as a module (timeline, captionfix, assemble_short), imported on first use: a portal without the
    vlog-edit skill still starts, and this screen then shows no takes."""
    if str(VLOG) not in sys.path:
        sys.path.insert(0, str(VLOG))
    return importlib.import_module(name)


def takes():
    """Takes whose file still exists (FM S1), oldest first."""
    try:
        tl = vlog("timeline")
    except ImportError:
        return []
    return [r for r in tl.takes(JOB) if core.inside(JOB, str(r.get("file", "")))]


def state():
    return "your_turn" if takes() else None


def sha_bytes(p):
    try:
        return hashlib.sha256(p.read_bytes()).hexdigest()
    except OSError:
        return None


def canon(d):
    return hashlib.sha256(json.dumps(d, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def read_fixes():
    d = core.load(FIXES)
    return d if isinstance(d, dict) else {}


def write_fixes(d):
    FIXES.parent.mkdir(parents=True, exist_ok=True)
    tmp = FIXES.with_name(f".{FIXES.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
    os.replace(tmp, FIXES)


def key_fixes(d, key, sha):
    """This transcript's fixes as {idx: text}, and whether the file holds fixes made for an older transcript."""
    raw = d.get(key)
    base = d.get("_base") if isinstance(d.get("_base"), dict) else {}
    if not isinstance(raw, dict):
        return {}, False
    if base.get(key) != sha:
        return {}, bool(raw)
    return {int(k): v for k, v in raw.items() if re.fullmatch(r"\d+", str(k)) and isinstance(v, str)}, False


def key_sha(d, key, sha):
    return canon({"fixes": {str(k): v for k, v in key_fixes(d, key, sha)[0].items()}, "base": sha})


def clip_names():
    """Clip names as the Clips screen shows them (shot-log name, renames applied): its own view, not a copy of its rules."""
    m = next((m for m in getattr(core, "SCREENS", []) if m.ID == "clips"), None)
    try:
        return {c["id"]: c["name"] for c in m.clips()["clips"]} if m else {}
    except Exception:
        return {}


def transcript_keys(edl):
    """Speaking clips and voiceovers in this take that have a transcript: [(key, kind, used source ranges or None)]."""
    out, seen = [], set()
    for v in edl.get("voiceover", []) or []:
        k = str(v.get("id", ""))
        if re.fullmatch(r"[\w.-]+", k) and not k.startswith(".") and k not in seen and (JOB / "transcript" / f"{k}.json").is_file():
            seen.add(k)
            out.append((k, "vo", None))
    speaking = [s for s in vlog("timeline").segments(edl) if s["role"] in SPEAKING]  # b-roll plays muted: never captioned
    for s in speaking:
        k = s["clip"]
        if k not in seen and re.fullmatch(r"[\w.-]+", k) and (JOB / "transcript" / f"{k}.json").is_file():
            seen.add(k)
            out.append((k, "clip", [(x["start"], x["end"]) for x in speaking if x["clip"] == k]))
    return out


def take_time(edl, key, kind, src):
    """Where source second `src` of transcript `key` plays in this take (FM S29): a voiceover from its EDL slot, a clip from the
    speaking main segment that plays it. None when it does not play."""
    if kind == "vo":
        v = next((v for v in edl.get("voiceover", []) or [] if v.get("id") == key), None)
        return round(v["t"] + src - (v.get("src_in") or 0), 2) if v else None
    for s in vlog("timeline").segments(edl):
        if s["clip"] == key and s["role"] in SPEAKING and s["start"] - 0.05 <= src < s["end"]:
            return round(s["t"] + (max(src, s["start"]) - s["start"]) / s["speed"], 2)
    return None


def lines_of(key, used=None):
    """One line per WhisperX segment, over the words assemble_short.vo_words gives (the index both assemblers caption from:
    lane D's contract). A word belongs to the segment it starts in. Only lines that play in the take when `used` is given."""
    tj = JOB / "transcript" / f"{key}.json"
    words = vlog("assemble_short").vo_words(tj)
    segs = (core.load(tj) or {}).get("segments") or []
    starts = sorted(float(s["start"]) for s in segs if isinstance(s, dict) and isinstance(s.get("start"), (int, float)))
    groups = {}
    for i, w in enumerate(words):
        g = max((j for j, s in enumerate(starts) if s <= w["start"] + 0.01), default=0)
        groups.setdefault(g, []).append(i)
    out = []
    for idx in groups.values():
        if used is not None and not any(a - 0.05 <= words[i]["start"] < b for i in idx for a, b in used):
            continue
        out.append({"start": idx[0], "n": len(idx), "t": round(words[idx[0]]["start"], 2)})
    return words, out


def transcripts(edl, rows, d):
    """(cards, notes). A transcript that cannot be read drops its own card with a plain note, never the screen (FM S30)."""
    out, notes, vo_n, names = [], [], 0, None
    for key, kind, used in transcript_keys(edl):
        tj = JOB / "transcript" / f"{key}.json"
        sha = sha_bytes(tj)
        try:
            words, lines = lines_of(key, used)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            vo_n += kind == "vo"
            notes.append(f"{'Voiceover, part ' + str(vo_n) if kind == 'vo' else 'One clip'}: its transcript could not be read, so it is "
                         "not shown. Ask Claude to transcribe it again.")
            continue
        fixes, stale = key_fixes(d, key, sha)
        ksha = key_sha(d, key, sha)
        for ln in lines:
            starts = [w["start"] for w in words[ln["start"]: ln["start"] + ln["n"]]]
            first = next((x for x in starts if used is None or any(a - 0.05 <= x < b for a, b in used)), starts[0])
            ln["t"] = take_time(edl, key, kind, first)
            orig = [w["w"] for w in words[ln["start"]: ln["start"] + ln["n"]]]
            cur = [fixes.get(ln["start"] + i, w) for i, w in enumerate(orig)]
            ln.update(original=" ".join(orig), text=" ".join(w for w in cur if w), fixed=cur != orig)
        if not lines:
            continue
        oks = [r for r in rows if r.get("type") == "transcript_ok" and r.get("key") == key]
        vo_n += kind == "vo"
        if kind == "clip" and names is None:
            names = clip_names()
        label = f"Voiceover, part {vo_n}" if kind == "vo" else names.get(key) if names.get(key, key) != key else "Your clip"
        out.append({"key": key, "label": label, "kind": kind,
                    "sha": sha, "fixes_sha": ksha, "fixes": len(fixes), "stale": stale, "lines": lines,
                    "approved": bool(oks) and oks[-1].get("fixes_sha") == ksha})
    return sorted(out, key=lambda c: c["lines"][0]["t"] if c["lines"][0]["t"] is not None else 1e9), notes


def safe_transcripts(edl, rows, d):
    try:
        return transcripts(edl, rows, d)
    except ImportError:  # a portal without the vlog-edit assemblers: no transcript cards
        return [], []


def pending(d, newest):
    """Fixes (key, word) that differ from the newest take's copy of the file: the "not yet in a take" chip (FM S24). Only keys
    whose fixes still fit their transcript count: stale ones will never apply (FM S32)."""
    base = d.get("_base") if isinstance(d.get("_base"), dict) else {}
    live = {k for k in d if k != "_base" and re.fullmatch(r"[\w.-]+", k) and not k.startswith(".")
            and base.get(k) == sha_bytes(JOB / "transcript" / f"{k}.json")}
    now = {(k, i) for k, v in d.items() if k in live and isinstance(v, dict) for i in v.items()}
    then = newest.get("fixes") if newest and isinstance(newest.get("fixes"), dict) else {}
    was = {(k, i) for k, v in then.items() if k in live and isinstance(v, dict) for i in v.items()}
    return len({(k, i[0]) for k, i in now ^ was})


def view(q):
    ts = takes()
    if not ts:
        return 200, {"takes": [], "take": None}
    tl = vlog("timeline")
    try:
        want = int(q.get("take", [ts[-1]["n"]])[0])
    except ValueError:
        want = ts[-1]["n"]
    rec = next((r for r in ts if r["n"] == want), ts[-1])
    edl = tl.edl_of(JOB, rec)
    rows = core.feedback_lines()
    hist = []
    for r in ts:
        ex = core.load(JOB / "edit" / "explain" / f"take-{r['n']}.json")
        hist.append({"n": r["n"], "made_at": r.get("made_at"), "answers": len(r.get("notes_addressed") or []),
                     "changed": ex.get("changed_since_last", []) if isinstance(ex, dict) else [],
                     "stale": isinstance(ex, dict) and ex.get("edl_sha") != r.get("edl_sha")})
    ex = core.load(JOB / "edit" / "explain" / f"take-{rec['n']}.json")
    explain = {"built": ex.get("built", []), "stale": ex.get("edl_sha") != rec.get("edl_sha")} if isinstance(ex, dict) else None
    d = read_fixes()
    keeps = {(k["batch"], k["take"], k["from"]): k for k in tl.keeps(JOB, rows)}
    notes = [{"take": r["take"], "t": r["t"], "text": r["text"], "ts": r.get("ts")} for r in rows if r.get("screen") == ID and r.get("type") == "note"]
    keep = [{"take": r["take"], "from": r["from"], "to": r["to"], "ts": r.get("ts"),
             "later": keeps.get((r.get("batch"), r["take"], r["from"]), {}).get("later", [])}
            for r in rows if r.get("screen") == ID and r.get("type") == "keep"]
    plans = [{"take": r["take"], "text": r["text"], "ts": r.get("ts")} for r in rows if r.get("screen") == ID and r.get("type") == "plan_change"]
    cards, tnotes = safe_transcripts(edl, rows, d) if edl else ([], [])
    return 200, {
        "takes": hist, "take": rec["n"], "video": rec["file"],
        "length": round(tl.length(edl), 3) if edl else None,
        "segments": [{k: s[k] for k in ("id", "clip", "t", "dur", "role")} for s in tl.segments(edl)] if edl else [],
        "explain": explain, "notes": notes, "keeps": keep, "plan_changes": plans,
        "transcripts": cards, "transcript_notes": tnotes, "pending_fixes": pending(d, ts[-1]),
    }


def text_of(body, n=MAXTEXT):
    t = body.get("text")
    return " ".join(t.split()) if isinstance(t, str) and t.strip() and len(t) <= n else None


def take_edl(body):
    """The take named in the body (it must exist, file and EDL snapshot), and its EDL."""
    n = body.get("take")
    if not isinstance(n, int) or isinstance(n, bool):
        return None, None
    rec = next((r for r in takes() if r["n"] == n), None)
    edl = vlog("timeline").edl_of(JOB, rec) if rec else None
    return (rec, edl) if edl else (None, None)


def num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v


def note(req):
    b = req.body if isinstance(req.body, dict) else {}
    rec, edl = take_edl(b)
    text, t = text_of(b), b.get("t")
    if not rec or not text or not num(t) or not 0 <= t <= vlog("timeline").length(edl):
        return 400, {"error": "bad note"}
    row = {"ts": time.time(), "type": "note", "batch": os.urandom(4).hex(),
           "take": rec["n"], "t": round(float(t), 2), "text": text, "at": vlog("timeline").at(edl, float(t))}
    core.append([row], screen=ID)
    return 200, {"saved": 1}


def keep(req):
    b = req.body if isinstance(req.body, dict) else {}
    rec, edl = take_edl(b)
    a, z = b.get("from"), b.get("to")
    if not rec or not num(a) or not num(z) or not 0 <= a < z <= vlog("timeline").length(edl) or z - a < 0.2:
        return 400, {"error": "bad range"}
    core.append([{"ts": time.time(), "type": "keep", "batch": os.urandom(4).hex(), "take": rec["n"],
                  "from": round(float(a), 2), "to": round(float(z), 2)}], screen=ID)
    return 200, {"saved": 1}


def plan_change(req):
    b = req.body if isinstance(req.body, dict) else {}
    rec, _ = take_edl(b)
    text = text_of(b)
    if not rec or not text:
        return 400, {"error": "bad plan change"}
    core.append([{"ts": time.time(), "type": "plan_change", "batch": os.urandom(4).hex(), "take": rec["n"],
                  "text": text}], screen=ID)
    return 200, {"saved": 1}


def transcript_of(key):
    """A transcript key the server would show (in some take), or None. Keys never come raw from the page into a path."""
    if not isinstance(key, str) or not re.fullmatch(r"[\w.-]+", key) or key.startswith("."):
        return None
    tl = vlog("timeline")
    for r in takes():
        edl = tl.edl_of(JOB, r)
        if edl and any(k == key for k, _, _ in transcript_keys(edl)):
            return JOB / "transcript" / f"{key}.json"
    return None


def save_fixes(req):
    b = req.body if isinstance(req.body, dict) else {}
    key, edits = b.get("key"), b.get("lines")
    tj = transcript_of(key)
    if tj is None or not isinstance(edits, list) or not edits or len(edits) > 500:
        return 400, {"error": "bad request"}
    cf = vlog("captionfix")
    with LOCK:
        sha = sha_bytes(tj)
        if b.get("sha") != sha:
            return 409, {"error": "This transcript changed. Reload the page."}
        words, lines = lines_of(key)
        known = {(ln["start"], ln["n"]) for ln in lines}
        d = read_fixes()
        fixes, _ = key_fixes(d, key, sha)  # fixes for an older transcript are dropped here (FM S18)
        changed = 0
        for e in edits:
            if not isinstance(e, dict) or (e.get("start"), e.get("n")) not in known or not isinstance(e.get("text"), str) \
                    or len(e["text"]) > MAXTEXT:
                return 400, {"error": "bad line"}
            s, n = e["start"], e["n"]
            new = {s + i: v for i, v in cf.diff([w["w"] for w in words[s: s + n]], e["text"]).items()}
            old = {i: v for i, v in fixes.items() if s <= i < s + n}
            changed += len(set(new.items()) ^ set(old.items()))
            fixes = {i: v for i, v in fixes.items() if not s <= i < s + n} | new
        base = dict(d.get("_base")) if isinstance(d.get("_base"), dict) else {}
        d = {k: v for k, v in d.items() if k not in (key, "_base")}
        if fixes:
            d[key], base[key] = {str(i): fixes[i] for i in sorted(fixes)}, sha
        base = {k: v for k, v in base.items() if k in d}
        if base:
            d["_base"] = base
        write_fixes(d)
        ksha = key_sha(d, key, sha)
        core.append([{"ts": time.time(), "type": "caption_fix", "batch": os.urandom(4).hex(), "key": key,
                      "lines": len(edits), "changed": changed, "fixes": len(fixes), "fixes_sha": ksha}], screen=ID)
    return 200, {"saved": len(edits), "fixes": len(fixes), "fixes_sha": ksha}


def approve(req):
    b = req.body if isinstance(req.body, dict) else {}
    key = b.get("key")
    tj = transcript_of(key)
    if tj is None:
        return 400, {"error": "bad request"}
    with LOCK:
        ksha = key_sha(read_fixes(), key, sha_bytes(tj))
        if b.get("fixes_sha") != ksha:
            return 409, {"error": "The fixes changed since this page loaded. Reload and check again."}
        core.append([{"ts": time.time(), "type": "transcript_ok", "batch": os.urandom(4).hex(), "key": key,
                      "fixes_sha": ksha}], screen=ID)
    return 200, {"saved": 1}


ROUTES = {
    ("GET", "/api/screening"): lambda req: view(req.query),
    ("POST", "/api/screening/note"): note,
    ("POST", "/api/screening/keep"): keep,
    ("POST", "/api/screening/plan"): plan_change,
    ("POST", "/api/screening/fixes"): save_fixes,
    ("POST", "/api/screening/approve"): approve,
}
