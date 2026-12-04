"""Takes on the timeline, in code (portal Screening room, plans/portal-screens.v2): which EDL a take was rendered from, what
sits under a moment of a take, and whether a range the creator kept survived the takes after it.

  timeline.py <job> at <take> <t>    the segment under t seconds of take N: {"segment", "clip", "src", "over"}
  timeline.py <job> keeps            every "Keep this part" range from the portal: kept or re-cut in each later take

A take (edit/takes.json, written by take.py) names the EDL snapshot render.py wrote for it (work/edl-<sha12>.json), so a
note on take 1 maps through take 1's EDL even after edit/edl.json has moved on.
"""

import hashlib
import json
import sys
from pathlib import Path

PLANS = ("edit/story.json", "edit/beats.json", "edit/inserts.json")  # vlog, short, talk: the first that exists is the plan
EPS = 0.05


def load(p):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


def sha(p):
    try:
        return hashlib.sha256(Path(p).read_bytes()).hexdigest()
    except OSError:
        return None


def plan_file(job):
    return next((Path(job) / p for p in PLANS if (Path(job) / p).is_file()), None)


def takes(job):
    """edit/takes.json as a list of records; a missing or broken file is no takes."""
    d = load(Path(job) / "edit/takes.json")
    recs = d.get("takes") if isinstance(d, dict) else None
    return [r for r in recs if isinstance(r, dict) and isinstance(r.get("n"), int)] if isinstance(recs, list) else []


def take(job, n):
    return next((r for r in takes(job) if r["n"] == n), None)


def edl_of(job, rec):
    """The EDL take `rec` was rendered from (its snapshot), or None when the snapshot is gone or is not that EDL."""
    p = (Path(job) / str(rec.get("edl", ""))).resolve()
    if Path(job).resolve() not in p.parents or sha(p) != rec.get("edl_sha"):
        return None
    return load(p)


def dur(s):
    return (s["end"] - s["start"]) / (s.get("speed") or 1.0)


def segments(edl, track="main"):
    out = [{"id": s["id"], "clip": s.get("clip") or Path(s["src"]).stem, "t": s["t"], "dur": dur(s), "start": s["start"],
            "end": s["end"], "speed": s.get("speed") or 1.0, "role": s.get("role")}
           for s in edl.get("segments", []) if s.get("track") == track]
    return sorted(out, key=lambda s: s["t"])


def length(edl):
    return max((s["t"] + dur(s) for s in edl.get("segments", [])), default=0.0)


def at(edl, t):
    """The main-track segment under t (and the overlay on top of it, if any), with the source time of that frame."""
    main = next((s for s in segments(edl) if s["t"] <= t < s["t"] + s["dur"]), None)
    if main is None:
        return None
    over = next((s for s in segments(edl, "overlay") if s["t"] <= t < s["t"] + s["dur"]), None)
    return {"segment": main["id"], "clip": main["clip"], "src": round(main["start"] + (t - main["t"]) * main["speed"], 3),
            "over": {"segment": over["id"], "clip": over["clip"]} if over else None}


def material(edl, t0, t1):
    """What plays in [t0, t1) of a cut: main-track source pieces (clip, from, to) in order, plus the overlays shown in it."""
    main = []
    for s in segments(edl):
        a, b = max(t0, s["t"]), min(t1, s["t"] + s["dur"])
        if b - a > EPS:
            main.append((s["clip"], s["start"] + (a - s["t"]) * s["speed"], s["start"] + (b - s["t"]) * s["speed"]))
    over = sorted({(s["clip"], round(s["start"], 2), round(s["end"], 2)) for s in segments(edl, "overlay")
                   if min(t1, s["t"] + s["dur"]) - max(t0, s["t"]) > EPS})
    return main, over


def survives(pieces, over, edl):
    """True when every kept source piece plays unbroken, in the same order, in `edl`, with the same overlays over it."""
    segs, last = segments(edl), -1.0
    found = []
    for clip, a, b in pieces:
        s = next((s for s in segs if s["clip"] == clip and s["start"] <= a + EPS and s["end"] >= b - EPS and s["t"] > last - EPS), None)
        if s is None:
            return False, None
        t = s["t"] + (a - s["start"]) / s["speed"]
        found.append((t, t + (b - a) / s["speed"]))
        last = t
    for (t0, t1), (u0, _) in zip(found, found[1:]):
        if abs(u0 - t1) > EPS * 2:  # something new was put between two kept pieces
            return False, None
    t0, t1 = found[0][0], found[-1][1]
    return material(edl, t0, t1)[1] == over, [round(t0, 2), round(t1, 2)]


def keeps(job, rows):
    """Every keep row (portal Screening room) checked against each later take: {take, from, to, batch, later: [{take, kept, at}]}."""
    out, recs = [], takes(job)
    for r in rows:
        if r.get("type") != "keep" or not isinstance(r.get("take"), int):
            continue
        rec = take(job, r["take"])
        edl = edl_of(job, rec) if rec else None
        if edl is None:
            continue
        pieces, over = material(edl, r["from"], r["to"])
        later = []
        for m in recs:
            if m["n"] > r["take"]:
                e2 = edl_of(job, m)
                ok, where = survives(pieces, over, e2) if e2 and pieces else (False, None)
                later.append({"take": m["n"], "kept": ok, "at": where})
        out.append({"take": r["take"], "from": r["from"], "to": r["to"], "batch": r.get("batch"), "later": later})
    return out


def feedback(job):
    p = Path(job) / "edit/feedback.jsonl"
    rows = []
    for ln in (p.read_text().splitlines() if p.is_file() else []):
        try:
            x = json.loads(ln)
        except ValueError:
            continue
        if isinstance(x, dict):
            rows.append(x)
    return rows


def main():
    a = sys.argv[1:]
    if len(a) < 2 or a[1] not in ("at", "keeps") or (a[1] == "at" and len(a) != 4):
        sys.exit(__doc__.split("\n\n")[1])
    job = Path(a[0])
    if a[1] == "keeps":
        print(json.dumps(keeps(job, feedback(job)), indent=1))
        return
    rec = take(job, int(a[2]))
    edl = edl_of(job, rec) if rec else None
    if edl is None:
        sys.exit(f"take {a[2]}: no such take, or its EDL snapshot is gone")
    print(json.dumps(at(edl, float(a[3]))))


if __name__ == "__main__":
    main()
