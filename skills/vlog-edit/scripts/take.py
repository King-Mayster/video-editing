"""Takes: a record of what each render was made from (portal Screening room, plans/portal-screens.v2). Code only; the
explanation itself is the LLM's (portal prompts/cut-explain.v1.md), checked and stored here.

  take.py <job> [--file work/cut-vN.mp4] [--notes b1,b2]   record a render as the next take (default: the newest cut-vN)
  take.py <job> --summary [N]                              the cut-explain inputs for take N (default: the newest), JSON;
                                                           "cached": true means edit/explain/take-N.json already fits
  take.py <job> --explain N <answer.json>                  check the model's answer and store it as edit/explain/take-N.json

edit/takes.json: {"takes": [{n, file, edl, edl_sha, plan_rev, fixes_sha, fixes, notes_addressed, made_at}]}. `edl` and
`edl_sha` are what render.py wrote in the render's qc.txt, so a take is tied to the EDL it was rendered from, not to
whatever edit/edl.json holds now. `fixes` is a copy of edit/captions_fix.json at that moment (the page's "fixes not yet
in a take" chip compares against it).
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import timeline as tl

NOTE_TYPES = ("note", "keep", "plan_change", "beat_note", "gfx_note", "caption_fix")


def write(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False) + "\n")
    os.replace(tmp, p)


def fixes_state(job):
    """(fixes, sha) of edit/captions_fix.json now; (None, None) when there is no file."""
    p = job / "edit/captions_fix.json"
    d = tl.load(p) if p.is_file() else None
    if not isinstance(d, dict):
        return None, None
    return d, hashlib.sha256(json.dumps(d, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def qc(job, mp4):
    q = mp4.with_suffix(".qc.txt")
    text = q.read_text() if q.is_file() else ""
    m, s = re.search(r"^edl_sha256: ([0-9a-f]{64})$", text, re.M), re.search(r"^edl_snapshot: (\S+)", text, re.M)
    if not (m and s):
        sys.exit(f"{q.name}: no edl_sha256 / edl_snapshot line; render this take again")
    snap = Path(s[1]).name
    if tl.sha(job / "work" / snap) != m[1]:
        sys.exit(f"work/{snap}: missing or not the EDL {mp4.name} was rendered from")
    return m[1], f"work/{snap}"


def record(job, file, notes):
    recs = tl.takes(job)
    if file is None:
        cuts = [(int(m[1]), p) for p in (job / "work").glob("cut-v*.mp4") if (m := re.fullmatch(r"cut-v(\d+)\.mp4", p.name))]
        if not cuts:
            sys.exit("no work/cut-vN.mp4 to record")
        file = max(cuts)[1]
    else:
        file = (job / file).resolve()
        if job.resolve() not in file.parents or not file.is_file() or file.suffix != ".mp4":
            sys.exit(f"{file}: not an mp4 inside the job")
    rel = str(file.resolve().relative_to(job.resolve()))
    if any(r.get("file") == rel for r in recs):
        sys.exit(f"{rel} is already take {next(r['n'] for r in recs if r.get('file') == rel)}")
    bad = [b for b in notes if not re.fullmatch(r"[0-9a-f]{8}", b)]
    if bad:
        sys.exit(f"--notes: not batch ids: {bad}")
    edl_sha, edl = qc(job, file)
    fixes, fsha = fixes_state(job)
    plan = tl.plan_file(job)
    rec = {"n": max((r["n"] for r in recs), default=0) + 1, "file": rel, "edl": edl, "edl_sha": edl_sha,
           "plan_rev": tl.sha(plan) if plan else None, "fixes_sha": fsha, "fixes": fixes, "notes_addressed": notes,
           "made_at": round(time.time(), 1)}
    write(job / "edit/takes.json", {"takes": recs + [rec]})
    print(f"take {rec['n']}: {rel} (EDL {edl_sha[:12]}, {len(notes)} note batch(es))")


def mmss(t):
    return f"{int(t // 60)}:{t % 60:04.1f}"


def summary(job, n):
    recs = tl.takes(job)
    rec = tl.take(job, n) if n else (recs[-1] if recs else None)
    if rec is None:
        sys.exit("no such take")
    edl = tl.edl_of(job, rec)
    if edl is None:
        sys.exit(f"take {rec['n']}: its EDL snapshot {rec.get('edl')} is gone")
    rows = tl.feedback(job)
    names = {r["clip"]: r["to"] for r in rows if r.get("type") == "rename" and isinstance(r.get("to"), str)}
    caps = [x for x in edl.get("text", []) if x.get("kind") == "caption"]
    shown = [x for x in edl.get("text", []) if x.get("kind") != "caption"]
    lines = []
    for s in tl.segments(edl):
        t0, t1 = s["t"], s["t"] + s["dur"]
        said = " ".join(c["content"].replace("\n", " ") for c in caps if t0 - tl.EPS <= c["t"] < t1 - tl.EPS)
        over = [o["clip"] for o in tl.segments(edl, "overlay") if o["t"] < t1 and o["t"] + o["dur"] > t0]
        text = [x["content"].replace("\n", " ") for x in shown if x["t"] < t1 and x["t"] + x["dur"] > t0]
        lines.append(f"{mmss(t0)}-{mmss(t1)}  {names.get(s['clip'], s['clip'])} ({s['role'] or 'shot'})"
                     + (f"  said: \"{said}\"" if said else "") + (f"  on screen: {', '.join(text)}" if text else "")
                     + (f"  pops up: {', '.join(over)}" if over else ""))
    asked = [r for r in rows if r.get("batch") in rec.get("notes_addressed", []) and r.get("type") in NOTE_TYPES]
    notes = [f"- {r['type']}" + (f" at {mmss(r['t'])}" if isinstance(r.get("t"), (int, float)) else "")
             + (f" {mmss(r['from'])}-{mmss(r['to'])}" if r.get("type") == "keep" else "") + (f": {r['text']}" if r.get("text") else "")
             for r in asked]
    prev = tl.take(job, rec["n"] - 1)
    pe = tl.load(job / f"edit/explain/take-{prev['n']}.json") if prev else None
    prev_s = "none (this is the first take)" if not prev else (
        "\n".join(f"- {b['why']}" for b in pe.get("built", [])) if isinstance(pe, dict) else "not explained")
    plan = tl.plan_file(job)
    ex = tl.load(job / f"edit/explain/take-{rec['n']}.json")
    print(json.dumps({"take": rec["n"], "cached": isinstance(ex, dict) and ex.get("edl_sha") == rec["edl_sha"],
                      "plan": plan.read_text() if plan else "(no plan file)", "edl_summary": "\n".join(lines),
                      "notes_addressed": "\n".join(notes) or "none", "previous_take_summary": prev_s}, indent=1, ensure_ascii=False))


def num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0


def explain(job, n, answer):
    rec = tl.take(job, n)
    if rec is None:
        sys.exit(f"take {n}: no such take")
    a = tl.load(answer)
    ok = (isinstance(a, dict) and isinstance(a.get("built"), list) and a["built"] and isinstance(a.get("changed_since_last"), list)
          and all(isinstance(b, dict) and num(b.get("t_from")) and num(b.get("t_to")) and b["t_to"] > b["t_from"]
                  and isinstance(b.get("why"), str) and b["why"].strip() for b in a["built"])
          and all(isinstance(c, str) and c.strip() for c in a["changed_since_last"]))
    if not ok:
        print(f"{answer}: not the cut-explain shape {{built: [{{t_from, t_to, why}}], changed_since_last: [str]}}; nothing written",
              file=sys.stderr)
        sys.exit(2)
    write(job / f"edit/explain/take-{n}.json", {"take": n, "edl_sha": rec["edl_sha"], "prompt": "cut-explain.v1",
                                                 "built": [{k: b[k] for k in ("t_from", "t_to", "why")} for b in a["built"]],
                                                 "changed_since_last": a["changed_since_last"]})
    print(f"take {n}: explanation stored")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("job", type=Path)
    ap.add_argument("--file")
    ap.add_argument("--notes", default="")
    ap.add_argument("--summary", nargs="?", const=0, type=int)
    ap.add_argument("--explain", nargs=2, metavar=("N", "ANSWER"))
    a = ap.parse_args()
    if a.summary is not None:
        summary(a.job, a.summary)
    elif a.explain:
        explain(a.job, int(a.explain[0]), a.explain[1])
    else:
        record(a.job, a.file, [b for b in a.notes.split(",") if b])


if __name__ == "__main__":
    main()
