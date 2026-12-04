"""U5 group: split the trip into days/events by capture time (code), then name them (LLM, event-label.v1).
Writes edit/groups.json and prints a table. Also home of the job loaders + LLM call assemble.py reuses.

  group.py --job projects/<job> [--logs claude] [--gap-min 40] [--min-group-s 60] [--day-starts-h 5]
"""
import argparse
import collections
import datetime as dt
import hashlib
import json
import math
import os
import pathlib
import re
import subprocess
import sys

import userenv

SKILL = pathlib.Path(__file__).resolve().parents[1]
ROOT = SKILL.parents[2]
QUALITY_FLAGS = ("shaky", "blown", "dark", "black", "out_of_focus")
CLAUDE_FLAGS = ["--tools", "", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
                "--disable-slash-commands", "--setting-sources", "project", "--no-session-persistence", "--safe-mode"]


def ts(s):
    return dt.datetime.fromisoformat(s)


def names(job):
    """input/name_overrides.json {"Jon": "John", ...}: single-word, whole-word swaps (rough-cut rule: never change
    the word count, so timings stay valid)."""
    f = job / "input/name_overrides.json"
    return {k: v for k, v in json.loads(f.read_text()).items() if not k.startswith("_")} if f.exists() else {}


def swap(text, nm):
    for a, b in nm.items():
        text = re.sub(rf"\b{re.escape(a)}\b", b, text)
    return text


def continuation(job):
    f = job / "input/continuation.json"
    return json.loads(f.read_text()) if f.exists() else None


def load_job(job, backend="claude_frames"):
    man = json.loads((job / "input/manifest.json").read_text())["clips"]
    clips = {c["clip"]: c for c in man}
    cont = continuation(job)
    if cont and cont.get("start_capture"):  # continuing the creator's edit: only footage from where the creator's story is up to
        clips = {k: c for k, c in clips.items() if ts(c["captured_at"]) >= ts(cont["start_capture"])}
    logs = {}
    for f in sorted((job / "log" / backend).glob("C*.json")):
        d = json.loads(f.read_text())
        if d.get("clip") in clips:
            logs[d["clip"]] = d
    ov = job / "edit/place_overrides.json"  # hand-editable: {"C0001": {"name": null, "why": "..."}}
    if ov.exists():
        for clip, o in json.loads(ov.read_text()).items():
            if clip in logs:
                logs[clip]["place"].update({k: v for k, v in o.items() if k in ("name", "kind")},
                                           confidence=1.0, overridden=True)
    nm = names(job)
    for lg in logs.values() if nm else []:
        lg["summary"], lg["action"] = swap(lg["summary"], nm), swap(lg["action"], nm)
        lg["speech"]["summary"] = swap(lg["speech"]["summary"], nm)
        if lg["place"]["name"]:
            lg["place"]["name"] = swap(lg["place"]["name"], nm)
    return clips, logs


def load_words(job):
    """clip -> list of {word,start,end}; untimed words get times interpolated from neighbours."""
    allf = job / "transcript/all.json"
    raw = {}
    if allf.exists():
        raw = {c["clip"]: c["words"] for c in json.loads(allf.read_text())["clips"]}
    for f in sorted((job / "transcript").glob("C*.json")):
        if f.stem not in raw:
            d = json.loads(f.read_text())
            raw[f.stem] = [w for s in d.get("segments", []) for w in s.get("words", [])]
    out = {}
    for clip, ws in raw.items():
        ws = [{"word": w["word"], "start": w.get("start"), "end": w.get("end")} for w in ws]
        for i, w in enumerate(ws):
            if w["start"] is None or w["end"] is None:
                prev = next((ws[j]["end"] for j in range(i - 1, -1, -1) if ws[j]["end"] is not None), 0.0)
                nxt = next((ws[j]["start"] for j in range(i + 1, len(ws)) if ws[j]["start"] is not None), prev + 0.3)
                w["start"], w["end"] = prev, max(prev, min(nxt, prev + 0.3))
        out[clip] = drop_hallucinations(ws)
    nm = names(job)
    for ws in out.values() if nm else []:
        for w in ws:
            w["word"] = swap(w["word"], nm)
    return out


HALLUCINATIONS = {"thank you", "you", "thanks"}


def drop_hallucinations(ws, isolation_s=3.0):
    """Whisper invents an isolated "Thank you." / "You" on background noise. A cluster of <= 2 words with no other
    word within isolation_s on either side whose text is one of those is removed, so it is never a take and never
    speech. Runs before indexing: every consumer sees the same word indices."""
    norm = lambda w: "".join(ch for ch in w["word"].lower() if ch.isalpha() or ch == " ").strip()
    clusters, cur = [], []
    for w in ws:
        if cur and w["start"] - cur[-1]["end"] >= isolation_s:
            clusters.append(cur)
            cur = []
        cur.append(w)
    if cur:
        clusters.append(cur)
    return [w for c in clusters
            if not (len(c) <= 2 and " ".join(norm(x) for x in c).strip() in HALLUCINATIONS) for w in c]


def rms_frames(path, a, b, hop=0.05):
    """RMS (dB) of consecutive `hop`-second frames of an audio file over [a, b] (ffmpeg astats). Silence = -120."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(a, 0):.3f}", "-to", f"{b:.3f}", "-i", str(path), "-af",
                        f"aresample=48000,asetnsamples=n={int(48000 * hop)},astats=metadata=1:reset=1,"
                        "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-", "-f", "null", "-"],
                       capture_output=True, text=True)
    out = []
    for x in r.stdout.split():
        if x.startswith("lavfi.astats.Overall.RMS_level="):
            v = x.split("=")[1]
            out.append(-120.0 if v in ("-inf", "inf", "nan") else float(v))
    return out


def word_levels(frames, a, ws, hop=0.05):
    """Per-word level (dB, power mean of the frames inside each word) from frames that start at source time a."""
    out = []
    for w in ws:
        i0, i1 = int((w["start"] - a) / hop), max(int((w["start"] - a) / hop) + 1, int((w["end"] - a) / hop))
        fr = [f for f in frames[max(i0, 0):i1] if f > -119]
        if fr:
            out.append(10 * math.log10(sum(10 ** (f / 10) for f in fr) / len(fr)))
        else:
            out.append(None)
    return out


def flagged(log):
    return bool(log) and any(log["quality"].get(k) for k in QUALITY_FLAGS)


def load_prompt(name):
    text = userenv.read(SKILL / "prompts" / f"{name}.md")
    _, fm, body = text.split("---\n", 2)
    meta = dict(line.split(": ", 1) for line in fm.strip().splitlines())
    parts = dict(re.findall(r"^## (\w+)\n(.*?)(?=^## \w+\n|\Z)", body, flags=re.S | re.M))
    return meta, parts


def call_llm(prompt_name, fill, schema, cache_dir):
    """One non-interactive `claude -p` call, structured output, cached by exact input."""
    meta, parts = load_prompt(prompt_name)
    user = parts["user"]
    for k, v in fill.items():
        user = user.replace("{{" + k + "}}", v if isinstance(v, str) else json.dumps(v, separators=(",", ":")))
    missing = re.findall(r"\{\{(\w+)\}\}", user)
    if missing:
        sys.exit(f"{prompt_name}: unfilled placeholders {missing}")
    model = os.environ.get("VLOG_MODEL", meta["model"])
    key = hashlib.sha256(json.dumps([meta, parts["system"], user, schema, model]).encode()).hexdigest()[:12]
    cache = cache_dir / f"{meta['name']}.v{meta['version']}-{key}.json"
    if cache.exists():
        print(f"llm {prompt_name}: cached {cache.name}")
        return json.loads(cache.read_text())["output"]
    cmd = [os.environ.get("CLAUDE_BIN", "claude"), "-p", "--output-format", "json", "--model", model,
           "--system-prompt", parts["system"].strip(), "--json-schema", json.dumps(schema), *CLAUDE_FLAGS]
    cache_dir.mkdir(parents=True, exist_ok=True)
    print(f"llm {prompt_name}: calling {model} ({len(user)} chars in)...", flush=True)
    r = subprocess.run(cmd, input=user, capture_output=True, text=True, cwd=cache_dir)
    try:
        res = json.loads(r.stdout)
    except json.JSONDecodeError:
        sys.exit(f"{prompt_name}: claude -p failed (rc {r.returncode}): {r.stderr[-800:] or r.stdout[-800:]}")
    if res.get("is_error") or "structured_output" not in res:
        sys.exit(f"{prompt_name}: {res.get('result', res)}")
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"prompt": f"{meta['name']}.v{meta['version']}", "model": model,
                                 "cost_usd": res.get("total_cost_usd"), "user": user,
                                 "output": res["structured_output"]}, indent=1))
    print(f"llm {prompt_name}: ${res.get('total_cost_usd', 0):.3f}")
    return res["structured_output"]


def output_schema(prompt_name):
    _, parts = load_prompt(prompt_name)
    return json.loads(re.search(r"```json\n(.*?)```", parts["output"], flags=re.S).group(1))


def split_groups(clips, gap_min, min_group_s, day_starts_h, local_offset_h=0.0):
    """Days are LOCAL days (camera clock + local_offset_h) that start at day_starts_h, so a 4 a.m. clip belongs
    to the night before. Order and gaps are clock-independent."""
    order = sorted(clips.values(), key=lambda c: (c["captured_at"], c["clip"]))
    shift = dt.timedelta(hours=local_offset_h - day_starts_h)
    day0 = (ts(order[0]["captured_at"]) + shift).date()

    def day(c):
        return ((ts(c["captured_at"]) + shift).date() - day0).days + 1

    groups, prev_end = [], None
    for c in order:
        start = ts(c["captured_at"])
        if not groups or day(c) != groups[-1]["day"] or (start - prev_end).total_seconds() > gap_min * 60:
            groups.append({"day": day(c), "clips": []})
        groups[-1]["clips"].append(c["clip"])
        prev_end = max(prev_end or start, start + dt.timedelta(seconds=c["duration"]))

    def footage(g):
        return sum(clips[x]["duration"] for x in g["clips"])

    def bounds(g):
        a = ts(clips[g["clips"][0]]["captured_at"])
        b = max(ts(clips[x]["captured_at"]) + dt.timedelta(seconds=clips[x]["duration"]) for x in g["clips"])
        return a, b

    while True:
        small = [i for i, g in enumerate(groups) if footage(g) < min_group_s]
        cands = []
        for i in small:
            for j in (i - 1, i + 1):
                if 0 <= j < len(groups) and groups[j]["day"] == groups[i]["day"]:
                    (a0, a1), (b0, b1) = bounds(groups[min(i, j)]), bounds(groups[max(i, j)])
                    cands.append(((b0 - a1).total_seconds(), i, j))
        if not cands:
            break
        _, i, j = min(cands)
        lo, hi = min(i, j), max(i, j)
        groups[lo]["clips"] += groups[hi]["clips"]
        del groups[hi]
    return groups


def split_long(groups, clips, logs, over_min=60, gap_min=15, kind_run=3, part=(20, 90)):
    """Groups spanning more than over_min are cut in code: first at the largest internal gaps >= gap_min, then at
    changes of the shot log's place.kind held >= kind_run clips on both sides. A cut is taken only if both parts
    span >= part[0] min; parts still over over_min recurse. Candidates that leave both parts <= part[1] win."""
    def span(cl):
        a = ts(clips[cl[0]]["captured_at"])
        b = max(ts(clips[x]["captured_at"]) + dt.timedelta(seconds=clips[x]["duration"]) for x in cl)
        return (b - a).total_seconds() / 60

    def cut(cl):
        if span(cl) <= over_min:
            return [cl]
        gaps = []
        for i in range(1, len(cl)):
            p = clips[cl[i - 1]]
            g = (ts(clips[cl[i]]["captured_at"]) - ts(p["captured_at"])).total_seconds() / 60 - p["duration"] / 60
            if g >= gap_min:
                gaps.append((-g, i, "gap"))
        kinds = [logs[x]["place"]["kind"] if x in logs else None for x in cl]
        changes = [(0, i, "place") for i in range(kind_run, len(cl) - kind_run + 1)
                   if kinds[i] != kinds[i - 1] and len(set(kinds[i - kind_run:i])) == 1
                   and len(set(kinds[i:i + kind_run])) == 1 and None not in kinds[i - kind_run:i + kind_run]]
        ok = [(c, i, why) for c, i, why in sorted(gaps) + changes
              if span(cl[:i]) >= part[0] and span(cl[i:]) >= part[0]]
        if not ok:
            return [cl]
        best = next(((c, i, w) for c, i, w in ok if span(cl[:i]) <= part[1] and span(cl[i:]) <= part[1]), None)
        _, i, _ = best or min(ok, key=lambda o: abs(span(cl[:o[1]]) - span(cl[o[1]:])) if o[2] == "place" else o[0])
        return cut(cl[:i]) + cut(cl[i:])

    out = []
    for g in groups:
        out += [{"day": g["day"], "clips": part_} for part_ in cut(g["clips"])]
    return out


def describe(groups, clips, logs):
    out = []
    for n, g in enumerate(groups, 1):
        cl = g["clips"]
        a = ts(clips[cl[0]]["captured_at"])
        b = max(ts(clips[x]["captured_at"]) + dt.timedelta(seconds=clips[x]["duration"]) for x in cl)
        place, shot = collections.Counter(), collections.Counter()
        for x in cl:
            if x in logs:
                place[logs[x]["place"]["name"] or "?"] += clips[x]["duration"]
                shot[logs[x]["shot_type"]] += clips[x]["duration"]
        sizzle = sorted((x for x in cl if x in logs and not flagged(logs[x])),
                        key=lambda x: (logs[x]["shot_type"] != "action",  # action shots rank first
                                       -logs[x]["best_moment"]["sizzle_score"] * logs[x]["energy"]))[:5]
        out.append({"id": f"g{n:02d}", "day": g["day"], "name": g.get("name"), "keep": g.get("keep", True),
                    "label_reason": g.get("label_reason", ""), "clips": cl, "start": a.isoformat(), "end": b.isoformat(),
                    "span_s": round((b - a).total_seconds(), 1),
                    "footage_s": round(sum(clips[x]["duration"] for x in cl), 1),
                    "logged": sum(x in logs for x in cl),
                    "place": place.most_common(1)[0][0] if place else None,
                    "shot_type": shot.most_common(1)[0][0] if shot else None,
                    "sizzle_top5": [{"clip": x, "score": round(logs[x]["best_moment"]["sizzle_score"] * logs[x]["energy"], 3)}
                                    for x in sizzle]})
    return out


def label_input(groups, logs):
    rows = []
    for g in groups:
        lines = []
        for x in g["clips"]:
            lg = logs.get(x)
            if lg:
                sp = f' | says: "{lg["speech"]["summary"][:90]}"' if lg["speech"]["has_speech"] else ""
                lines.append(f'{x} {lg["shot_type"]} @{lg["place"]["name"]}: {lg["summary"][:110]}{sp}')
        rows.append({k: g[k] for k in ("id", "day", "start", "end", "footage_s", "place", "shot_type")} | {"clips": lines})
    return rows


def apply_proposals(groups, out):
    """groups: list of {id, day, clips}. Names/keep land on the group dicts. Chronology is never changed:
    merge only two adjacent same-day groups, split only a contiguous group at one of its clips."""
    ev = {e["id"]: e for e in out["events"]}
    for g in groups:
        e = ev.get(g["id"], {})
        g.update(name=e.get("name"), keep=e.get("keep", True), label_reason=e.get("reason", ""))
    applied, rejected = [], []
    for p in out.get("proposals", []):
        pos = {g["id"]: i for i, g in enumerate(groups)}
        idx = [pos.get(x) for x in p.get("ids", [])]
        ok = False
        if p["op"] == "merge" and len(idx) == 2 and None not in idx and idx[1] == idx[0] + 1 \
                and groups[idx[0]]["day"] == groups[idx[1]]["day"]:
            a, b = groups[idx[0]], groups.pop(idx[1])
            a.update(clips=a["clips"] + b["clips"], name=p.get("name") or a["name"],
                     keep=a["keep"] or b["keep"], label_reason=p["reason"])
            ok = True
        elif p["op"] == "split" and len(idx) == 1 and idx[0] is not None and len(p.get("names") or []) == 2 \
                and p.get("at_clip") in groups[idx[0]]["clips"][1:]:
            g = groups[idx[0]]
            k = g["clips"].index(p["at_clip"])
            groups.insert(idx[0] + 1, {"id": g["id"] + "b", "day": g["day"], "clips": g["clips"][k:],
                                       "name": p["names"][1], "keep": g["keep"], "label_reason": p["reason"]})
            g.update(clips=g["clips"][:k], name=p["names"][0], label_reason=p["reason"])
            ok = True
        (applied if ok else rejected).append(p)
    i = 1
    while i < len(groups):  # the LLM gave two adjacent same-day events one name: that is one event
        a, b = groups[i - 1], groups[i]
        if a["name"] and a["name"] == b["name"] and a["day"] == b["day"]:
            a.update(clips=a["clips"] + b["clips"], keep=a["keep"] or b["keep"])
            applied.append({"op": "merge", "ids": [a["id"], b["id"]], "reason": f"code: same name '{a['name']}'"})
            del groups[i]
        else:
            i += 1
    return applied, rejected


def check_name(name, places):
    w = name.split()
    probs = []
    if not 1 <= len(w) <= 3:
        probs.append("not 1-3 words")
    if any(x[:1].isalpha() and not x[:1].isupper() and x.lower() not in ("of", "the", "a", "da", "do", "dos", "das", "de", "in", "at")
           for x in w) or re.search(r"[^\w\s'-]", name):
        probs.append("not Title Case / has punctuation")
    for p in places:
        for tok in name.split():
            if len(tok) > 3 and tok.lower() != p.lower() and tok.lower() in {q.lower() for q in p.split()} and tok not in p.split():
                probs.append(f"'{tok}' spelled differently from log place '{p}'")
    return probs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True, type=pathlib.Path)
    ap.add_argument("--logs", default="claude_frames", help="log/<backend>/ to read: claude_frames or gemini_video")
    ap.add_argument("--gap-min", type=float, default=40)
    ap.add_argument("--min-group-s", type=float, default=60)
    ap.add_argument("--day-starts-h", type=float, default=5, help="local clips before this hour belong to the previous day")
    ap.add_argument("--local-offset-h", type=float,
                    help="hours to add to camera time to get local time (default: manifest local_tz_offset_h, else 0)")
    ap.add_argument("--split-over-min", type=float, default=60, help="groups longer than this are split in code")
    ap.add_argument("--split-gap-min", type=float, default=15)
    ap.add_argument("--kind-run", type=int, default=3, help="place.kind must hold this many clips on each side")
    ap.add_argument("--part-min", type=float, default=20)
    ap.add_argument("--part-max", type=float, default=90)
    ap.add_argument("--no-llm", action="store_true", help="code split only, events unnamed")
    a = ap.parse_args()
    job = a.job.resolve()
    clips, logs = load_job(job, a.logs)
    off = a.local_offset_h
    if off is None:
        off = json.loads((job / "input/manifest.json").read_text()).get("local_tz_offset_h", 0.0)
    raw = split_long(split_groups(clips, a.gap_min, a.min_group_s, a.day_starts_h, off), clips, logs,
                     a.split_over_min, a.split_gap_min, a.kind_run, (a.part_min, a.part_max))
    groups = describe(raw, clips, logs)
    applied, rejected = [], []
    if not a.no_llm:
        out = call_llm("event-label.v1", {"groups": label_input(groups, logs)}, output_schema("event-label.v1"),
                       job / "edit/llm")
        applied, rejected = apply_proposals(groups, out)
        groups = describe(groups, clips, logs)
    places = {lg["place"]["name"] for lg in logs.values() if lg["place"]["name"]}
    shaky = {lg["place"]["name"] for lg in logs.values() if lg["place"]["name"] and lg["place"]["confidence"] < 0.6}
    for g in groups:
        g["name_problems"] = check_name(g["name"], places) if g["name"] else []
        hit = [pl for pl in shaky if g["name"] and any(t.lower() in g["name"].lower() for t in pl.split() if len(t) > 3)]
        if hit:
            g["name_problems"].append(f"check place: {', '.join(sorted(hit))} logged with confidence < 0.6")
    doc = {"job": job.name, "params": {"gap_min": a.gap_min, "min_group_s": a.min_group_s,
                                       "day_starts_h": a.day_starts_h, "local_offset_h": off, "logs": a.logs,
                                       "split_over_min": a.split_over_min, "split_gap_min": a.split_gap_min,
                                       "kind_run": a.kind_run, "part_min": [a.part_min, a.part_max]},
           "unlogged": sorted(set(clips) - set(logs)), "proposals_applied": applied,
           "proposals_rejected": rejected, "groups": groups}
    (job / "edit").mkdir(exist_ok=True)
    (job / "edit/groups.json").write_text(json.dumps(doc, indent=1))
    print(f"{'id':4} {'day':3} {'start':5}-{'end':5} {'clips':>5} {'foot_s':>6} keep {'name':18} {'place':16} {'shot':12} sizzle")
    for g in groups:
        print(f"{g['id']:4} {g['day']:3} {g['start'][11:16]}-{g['end'][11:16]} {len(g['clips']):5} {g['footage_s']:6.0f} "
              f"{'y' if g['keep'] else 'n':4} {str(g['name'])[:18]:18} {str(g['place'])[:16]:16} {str(g['shot_type'])[:12]:12} "
              f"{','.join(s['clip'] for s in g['sizzle_top5'][:3])}{'  !' + ';'.join(g['name_problems']) if g['name_problems'] else ''}")
    for p in applied:
        print(f"applied {p['op']} {p['ids']}: {p['reason']}")
    for p in rejected:
        print(f"REJECTED {p['op']} {p['ids']} (breaks chronology/adjacency): {p['reason']}")
    if doc["unlogged"]:
        print(f"warning: {len(doc['unlogged'])} clips have no shot log yet")
    print(f"wrote {job / 'edit/groups.json'}: {len(groups)} events over {groups[-1]['day']} days")


if __name__ == "__main__":
    main()
