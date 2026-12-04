"""U3/U4 shot log: one schema-valid log per clip -> <job>/log/<backend>/<clip>.json + _summary.md.

Code builds inputs (clip facts, qc_measured, transcript excerpt), the LLM fills judgment fields only.
Validate against schemas/shotlog.schema.json + time bounds; retry once with the error; else write a
failed record. Idempotent: a valid log newer than its transcript is skipped.

  shotlog.py --job projects/<job> --backend claude_frames|gemini_video --clips all|C0001,C0002 [--jobs 4] [--limit N]
  shotlog.py ... --recheck C0001,C0002          re-log these clips even if their log is valid
  shotlog.py ... --begin C0001,C0002            in-session vision: open the run, print the batches (JSON) for the session
  shotlog.py ... --record C0001 <answer.json>   in-session vision: validate one clip's answer, write its log like a backend run
Every run writes its own file, log/runs/shotlog.<run>.json (progress.py), for the portal, so a --recheck can run beside a full
run. The full run's to-do list is fixed at start: it re-logs a clip a concurrent recheck just finished (one wasted call, a
valid log replaced by an equally valid one; accepted, failure-modes/clips.md 67).
"""

import argparse
import copy
import importlib
import json
import math
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from jsonschema import Draft202012Validator

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
sys.path.insert(0, str(HERE))
from contact_sheets import COLS, MIN_FRAMES, ROWS, STEP  # noqa: E402
import progress  # noqa: E402
import userenv  # noqa: E402

PROMPT = SKILL / "prompts/shotlog.v5.md"
ACCEPT = {"shotlog-v3", "shotlog-v4", "shotlog-v5"}  # a valid v3/v4 log is done: v4 adds talk_framing, v5 name (re-log with --recheck)
SCHEMA = json.loads(userenv.read(SKILL / "schemas/shotlog.schema.json"))
VALIDATOR = Draft202012Validator(SCHEMA)
CODE_FIELDS = {"backend", "prompt", "model", "sampled_fps", "src", "captured_at", "captured_at_source", "duration",
               "fps", "orientation", "qc_measured", "tokens", "elapsed_s"}
BATCH_CLIPS, BATCH_SHEETS = 8, 8
MIX = {"selfie": {"selfie-talk", "selfie-walk"}, "people": {"hang", "crowd-party"},
       "interiors/food": {"interior", "food"}, "scenic": {"scenic", "establishing"}, "drone": {"drone"}, "action": {"action"},
       "transit/other": {"transit", "other"}}


def load_prompt(path):
    text = userenv.read(path)
    front, body = text.split("\n---\n", 1)
    version = next(line.split(":", 1)[1].strip() for line in front.splitlines() if line.startswith("version:"))
    parts, cur = {}, None
    for line in body.splitlines():
        if line.startswith("## ") and line[3:].strip() in ("system", "user", "clip"):
            cur = line[3:].strip()
            parts[cur] = []
        elif cur:
            parts[cur].append(line)
    return f"shotlog-v{version}", {k: "\n".join(v).strip() for k, v in parts.items()}


def llm_schema():
    defs = SCHEMA["$defs"]

    def inline(s):
        if isinstance(s, dict):
            if "$ref" in s:
                return copy.deepcopy(defs[s["$ref"].rsplit("/", 1)[1]])
            return {k: inline(v) for k, v in s.items()}
        return [inline(v) for v in s] if isinstance(s, list) else s

    props = {k: inline(v) for k, v in SCHEMA["properties"].items() if k not in CODE_FIELDS}
    return {"type": "object", "additionalProperties": False, "required": [k for k in SCHEMA["required"]
            if k not in CODE_FIELDS] + ["talk_framing", "name"], "properties": props}


def sheets_for(job, clip, duration):
    n = max(MIN_FRAMES, int(duration // STEP) + 1)
    want = math.ceil(n / (COLS * ROWS))
    sheets = sorted((job / "log/sheets").glob(f"{clip}-*.jpg"))
    proxy = job / f"proxy/{clip}.mp4"
    if len(sheets) != want or not proxy.exists() or any(s.stat().st_mtime < proxy.stat().st_mtime for s in sheets):
        return None, n
    return [str(s) for s in sheets], n


def transcript_text(job, c):
    if not c.get("has_audio"):
        return "none (clip has no audio track)"
    p = job / f"transcript/{c['clip']}.json"
    if not p.exists():
        return "NOT YET TRANSCRIBED (speech unknown, not absent)"
    segs = json.loads(p.read_text()).get("segments", [])
    if not segs:
        return "none (WhisperX found no speech)"
    return " | ".join(f"[{s['start']:.1f}-{s['end']:.1f}] {s['text'].strip()}" for s in segs)


def qc_measured(q):
    return {"black_s": q["black_s"], "yavg_mean": q["yavg_mean"], "clip_pct": q["clip_pct"],
            "silence_pct": q["silent_pct"]}


def check(log, duration):
    errs = [f"{'/'.join(map(str, e.path)) or '(root)'}: {e.message}" for e in VALIDATOR.iter_errors(log)]
    if log.get("prompt") in ("shotlog-v4", "shotlog-v5") and "talk_framing" not in log:  # v5 `name` is asked for, never required
        errs.append(f"talk_framing: required by {log['prompt']}")
    for i, u in enumerate(log.get("usable", []) if isinstance(log.get("usable"), list) else []):
        if isinstance(u, dict) and isinstance(u.get("in"), (int, float)) and isinstance(u.get("out"), (int, float)):
            if not u["in"] < u["out"] <= duration + 0.05:
                errs.append(f"usable/{i}: need 0 <= in < out <= duration ({duration}); got {u['in']}-{u['out']}")
    bm = log.get("best_moment")
    if isinstance(bm, dict) and isinstance(bm.get("t"), (int, float)) and bm["t"] > duration:
        errs.append(f"best_moment/t: {bm['t']} is past the clip duration {duration}")
    return errs


def is_done(path, job, clip, prompt_id):
    if not path.exists():
        return False
    log = json.loads(path.read_text())
    if log.get("status") == "failed" or log.get("prompt") not in ACCEPT | {prompt_id} or check(log, log.get("duration", 0)):
        return False
    inputs = [job / f"transcript/{clip}.json", job / f"proxy/{clip}.mp4", *(job / "log/sheets").glob(f"{clip}-*.jpg")]
    return not any(p.exists() and p.stat().st_mtime > path.stat().st_mtime for p in inputs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--backend", required=True, choices=sorted(p.stem for p in (HERE / "backends").glob("[a-z]*.py")))
    ap.add_argument("--clips", default="all")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--recheck", default="", help="clips to re-log even when their log is valid")
    ap.add_argument("--begin", default="", help="in-session: clips to open a run for; prints the batches")
    ap.add_argument("--record", nargs=2, metavar=("CLIP", "ANSWER_JSON"), help="in-session: one clip's answer")
    a = ap.parse_args()

    backend = importlib.import_module(f"backends.{a.backend}")
    if hasattr(backend, "available") and not backend.available():
        print(f"SKIPPED: {a.backend} is not available on this machine")
        return

    job = Path(a.job).resolve()
    out_dir = job / "log" / a.backend
    out_dir.mkdir(parents=True, exist_ok=True)
    prompt_id, P = load_prompt(PROMPT)
    schema_llm = llm_schema()
    schema_txt = json.dumps(schema_llm)
    manifest = {c["clip"]: c for c in json.loads((job / "input/manifest.json").read_text())["clips"]}
    qc_path = job / "log/qc.json"
    qc = json.loads(qc_path.read_text()) if qc_path.exists() else {}
    wanted = list(manifest) if a.clips == "all" else [c.strip() for c in a.clips.split(",") if c.strip()]
    force = [c.strip() for c in (a.recheck or a.begin).split(",") if c.strip()]
    if force:
        wanted = force

    if a.record:
        sys.exit(record(a, job, out_dir, manifest, qc, prompt_id))
    todo, waiting = [], []
    for clip in wanted:
        c = manifest.get(clip)
        if c is None:
            sys.exit(f"shotlog: {clip} not in manifest")
        if not force and is_done(out_dir / f"{clip}.json", job, clip, prompt_id):
            continue
        sheets, n = sheets_for(job, clip, c["duration"])
        media_ok = sheets is not None if backend.MEDIA == "frames" else (job / f"proxy/{clip}.mp4").exists()
        if not media_ok or clip not in qc:
            waiting.append(clip)
            continue
        todo.append({"clip": clip, "c": c, "sheets": sheets or [], "proxy": str(job / f"proxy/{clip}.mp4"),
                     "sampled_fps": round(n / c["duration"], 3) if backend.MEDIA == "frames" else backend.SAMPLED_FPS})
    if a.limit:
        todo = todo[:a.limit]
    print(f"shotlog[{a.backend}]: {len(todo)} to log, {len(waiting)} waiting on sheets/qc, "
          f"{len(wanted) - len(todo) - len(waiting)} already valid", flush=True, file=sys.stderr if a.begin else sys.stdout)

    batches, cur = [], []
    for it in todo:
        if cur and (backend.MEDIA == "video" or len(cur) >= BATCH_CLIPS
                    or sum(len(x["sheets"]) for x in cur) + len(it["sheets"]) > BATCH_SHEETS):
            batches.append(cur)
            cur = []
        cur.append(it)
    if cur:
        batches.append(cur)

    def render_user(items, media_fn, note=""):
        blocks = [P["clip"].format(clip=it["clip"], captured_at=it["c"]["captured_at"],
                                   duration=round(it["c"]["duration"], 2), orientation=it["c"]["orientation"],
                                   qc=json.dumps(qc_measured(qc[it["clip"]])), transcript=transcript_text(job, it["c"]),
                                   media=media_fn(it)) for it in items]
        return P["user"].format(n=len(items), clips="\n\n".join(blocks), schema=schema_txt) + note

    def finish(it, llm, res, n):
        return build(a.backend, prompt_id, it, llm, res, n, qc)

    def write(clip, obj):
        write_log(out_dir, clip, obj)

    if a.begin:
        if not todo:
            print("shotlog --begin: nothing to log yet (no contact sheets or QC for these clips); run ingest and the sheets first",
                  file=sys.stderr)
            sys.exit(1)
        progress.Run(job, "shotlog", [it["clip"] for it in todo], lease_s=progress.SESSION_LEASE_S, renew=False)
        print(json.dumps({"system": P["system"], "batches": [
            {"clips": [it["clip"] for it in b], "prompt": render_user(b, lambda it: "contact sheets, Read every one: " + ", ".join(it["sheets"]))}
            for b in batches]}, ensure_ascii=False))
        return
    run = progress.Run(job, "shotlog", [it["clip"] for it in todo]) if todo else None

    def attempt(items, note=""):
        """-> {clip: (log, errs)} ; errs non-empty on failure."""
        try:
            res = backend.run(items, P["system"], lambda its, mf: render_user(its, mf, note), schema_llm)
        except Exception as e:
            return {it["clip"]: (None, [f"backend error: {e}"]) for it in items}, None
        got = {l.get("clip"): l for l in res["logs"] if isinstance(l, dict)}
        if len(items) == 1 and len(res["logs"]) == 1 and isinstance(res["logs"][0], dict):
            got = {items[0]["clip"]: res["logs"][0]}
        out = {}
        for it in items:
            if it["clip"] not in got:
                out[it["clip"]] = (None, ["model returned no log for this clip"])
            else:
                out[it["clip"]] = finish(it, got[it["clip"]], res, len(items))
        return out, res

    def do_batch(items):
        for it in items:
            run.set(it["clip"], "working")
        results, res = attempt(items)
        lines = []
        for it in items:
            log, errs = results[it["clip"]]
            if errs:
                run.set(it["clip"], "second_look")
                note = ("\n\nYour previous answer for this clip failed validation:\n- " + "\n- ".join(errs[:10])
                        + "\nFix these and return the full log again.")
                r2, _ = attempt([it], note)
                log, errs2 = r2[it["clip"]]
                if errs2:
                    if not valid_log(out_dir, it["clip"]):  # a failed re-log never replaces a valid log
                        write(it["clip"], {"clip": it["clip"], "status": "failed", "error": "; ".join(errs2[:10]),
                                           "first_error": "; ".join(errs[:10])})
                    lines.append(f"  {it['clip']} FAILED: {errs2[0]}")
                    run.set(it["clip"], "failed")
                    continue
                lines.append(f"  {it['clip']} ok after retry")
            else:
                lines.append(f"  {it['clip']} ok")
            write(it["clip"], log)
            run.set(it["clip"], "done")
        cost = f" ${res['cost_usd']:.3f}" if res else ""
        return f"batch {','.join(i['clip'] for i in items)}{cost}\n" + "\n".join(lines)

    t0 = time.time()
    try:
        with ThreadPoolExecutor(a.jobs) as ex:
            for f in as_completed([ex.submit(do_batch, b) for b in batches]):
                print(f.result(), flush=True)
    finally:
        if run:
            run.end()
    wall = time.time() - t0
    summarize(out_dir, manifest, wall, waiting)


def build(backend, prompt_id, it, llm, res, n, qc):
    c = it["c"]
    log = {"clip": it["clip"], "backend": backend, "prompt": prompt_id, "model": res["model"],
           "sampled_fps": it["sampled_fps"], "src": c["src"], "captured_at": c["captured_at"],
           "captured_at_source": c["captured_at_source"], "duration": c["duration"], "fps": c["fps"],
           "orientation": c["orientation"]}
    log.update({k: v for k, v in llm.items() if k != "clip" and k not in CODE_FIELDS})
    log.update(qc_measured=qc_measured(qc[it["clip"]]),
               tokens={"in": res["tokens"]["in"] // n, "out": res["tokens"]["out"] // n},
               elapsed_s=round(res["elapsed_s"] / n, 2))
    return log, check(log, c["duration"])


def valid_log(out_dir, clip):
    try:
        log = json.loads((out_dir / f"{clip}.json").read_text())
    except (OSError, ValueError):
        return False
    return isinstance(log, dict) and log.get("status") != "failed" and log.get("prompt") in ACCEPT and not check(log, log.get("duration", 0))


def write_log(out_dir, clip, obj):
    tmp = out_dir / f"{clip}.json.tmp"
    tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False))
    tmp.rename(out_dir / f"{clip}.json")


def record(a, job, out_dir, manifest, qc, prompt_id):
    """In-session vision: one clip's answer -> validated log (as a backend run writes it) + run file. Exit code 0 = written.
    A first invalid answer marks second_look (answer again); a second one writes a failed record, as do_batch does."""
    clip, answer = a.record
    run = progress.Run.resume(job, "shotlog", clip)
    if run is None or run.get(clip) not in progress.OPEN or clip not in manifest or clip not in qc:
        print(f"shotlog --record: no open in-session run for {clip}; start one with --begin {clip}", file=sys.stderr)
        return 2
    try:
        llm = json.loads(Path(answer).read_text())
    except (OSError, ValueError) as e:
        llm, errs = None, [f"answer is not JSON: {e}"]
    c = manifest[clip]
    if llm is not None:
        sheets, n = sheets_for(job, clip, c["duration"])
        it = {"clip": clip, "c": c, "sampled_fps": round(n / c["duration"], 3)}
        log, errs = build(a.backend, prompt_id, it, llm if isinstance(llm, dict) else {}, {"model": "in-session",
                          "tokens": {"in": 0, "out": 0}, "elapsed_s": 0}, 1, qc)
    if errs:
        if run.get(clip) == "second_look":
            if not valid_log(out_dir, clip):  # a failed re-log never replaces a valid log
                write_log(out_dir, clip, {"clip": clip, "status": "failed", "error": "; ".join(errs[:10])})
            run.set(clip, "failed")
        else:
            run.set(clip, "second_look")
        print("shotlog --record: invalid, fix and record again:\n- " + "\n- ".join(errs[:10]), file=sys.stderr)
    else:
        write_log(out_dir, clip, log)
        run.set(clip, "done")
        print(f"shotlog --record: {clip} ok")
    if not run.left():
        run.end()
    return 1 if errs else 0


def summarize(out_dir, manifest, wall, waiting):
    ok, failed = [], []
    for clip in manifest:
        p = out_dir / f"{clip}.json"
        if p.exists():
            log = json.loads(p.read_text())
            (failed if log.get("status") == "failed" or check(log, manifest[clip]["duration"]) else ok).append(log)
    st = Counter(l["shot_type"] for l in ok)
    dur = Counter()
    for l in ok:
        dur[l["shot_type"]] += l["duration"]
    total_d = sum(dur.values()) or 1
    tin, tout = sum(l["tokens"]["in"] for l in ok), sum(l["tokens"]["out"] for l in ok)
    lines = [f"# Shot log summary: {out_dir.name}", "",
             f"- clips in manifest: {len(manifest)}; valid: {len(ok)}; failed: {len(failed)}; "
             f"missing: {len(manifest) - len(ok) - len(failed)}",
             f"- tokens (sum over valid logs, batch totals split evenly): in {tin:,}, out {tout:,}",
             f"- model time (sum of per-clip shares): {sum(l['elapsed_s'] for l in ok) / 60:.1f} min; "
             f"last run wall time: {wall / 60:.1f} min",
             f"- prompts: {dict(Counter(l['prompt'] for l in ok))}", "",
             "## shot_type", "", "| shot_type | clips | share of clips | share of footage time |", "|---|---|---|---|"]
    for k, v in st.most_common():
        lines.append(f"| {k} | {v} | {100 * v / max(len(ok), 1):.0f}% | {100 * dur[k] / total_d:.0f}% |")
    lines += ["", "## Footage mix (style buckets, share of footage time)", "",
              "Reference: Martha's Vineyard ~40% selfie, ~45% people, ~10% interiors/food, ~5% scenic, no drone.", ""]
    for b, types in MIX.items():
        lines.append(f"- {b}: {100 * sum(dur[t] for t in types) / total_d:.0f}%")
    if failed:
        lines += ["", "## Failed", ""] + [f"- {l['clip']}: {l.get('error', 'invalid log')}" for l in failed]
    if waiting:
        lines += ["", f"## Waiting on sheets/qc ({len(waiting)})", "", ", ".join(waiting)]
    (out_dir / "_summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines[:6]))


if __name__ == "__main__":
    main()
