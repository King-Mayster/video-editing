"""Checks for e2e_captionfix.sh (transcript fixes -> captions; plans/portal-screens.v2 FM 40-46).

  check.py snap    <job> [name]                           edit/edl.json -> out/cf-<name or base>-edl.json (base = no fixes)
  check.py respell <job> "<word>" "<text>"                add a respell (inserts.json) for that transcript word
  check.py fix     <job> <key> "<old words>" "<new>" [--stale]   add the edit to edit/captions_fix.json (via captionfix.diff)
  check.py compare <job> <label> "<old words>=><new>"...  EDL vs baseline: caption text edited as asked, nothing else moved
  check.py same    <job> <label> [name]                   EDL byte-identical to the baseline (or to snapshot <name>)
  check.py flagged <job> <label> "<substring>"            pacing.json flags carry the substring
  check.py raw     <job> <key> '<json of {idx: text}>'    write that key's fixes as given (indices may be words: '@hill')
  check.py contains <job> <label> "<text>"                some caption's text contains it (case-insensitive, punctuation kept)

The expected caption text is computed here from the baseline captions with plain string replacement, not by the code under
test. The word index space is the one both assemblers caption from: assemble_short.vo_words(transcript/<key>.json).
"""

import hashlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
fails = []


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}")
    if not ok:
        fails.append(name)


def norm(s):
    return " ".join(re.sub(r"[^a-z0-9' ]", " ", s.lower()).split())


def stream(edl):
    return norm(" ".join(x["content"] for x in edl["text"] if x["kind"] == "caption"))


def main():
    cmd, job = sys.argv[1], Path(sys.argv[2])
    edl_p, base_p = job / "edit/edl.json", job / "out/cf-base-edl.json"
    if cmd == "snap":
        base_p = job / f"out/cf-{sys.argv[3] if len(sys.argv) > 3 else 'base'}-edl.json"
        base_p.parent.mkdir(exist_ok=True)
        base_p.write_bytes(edl_p.read_bytes())
        print(f"baseline: {len(json.loads(base_p.read_text())['text'])} text items")
        return
    if cmd == "fix":
        import captionfix
        from assemble_short import vo_words

        key, old, new = sys.argv[3], sys.argv[4], sys.argv[5]
        tj = job / "transcript" / f"{key}.json"
        words = [w["w"] for w in vo_words(tj)]
        o = norm(old).split()
        at = next((i for i in range(len(words) - len(o) + 1) if [norm(w) for w in words[i:i + len(o)]] == o), None)
        if at is None:
            sys.exit(f"'{old}' not in transcript/{key}.json")
        rel = captionfix.diff(words[at:at + len(o)], new)
        fp = job / "edit/captions_fix.json"
        d = json.loads(fp.read_text()) if fp.is_file() else {}
        d.setdefault(key, {}).update({str(at + int(i)): t for i, t in rel.items()})
        d.setdefault("_base", {})[key] = "0" * 64 if "--stale" in sys.argv else hashlib.sha256(tj.read_bytes()).hexdigest()
        fp.write_text(json.dumps(d, indent=1))
        print(f"fix {key} @{at}: {rel}")
        return
    if cmd == "respell":
        from assemble_short import vo_words

        ip = job / "edit/inserts.json"
        plan = json.loads(ip.read_text())
        words = [norm(w["w"]) for w in vo_words(job / "transcript" / f"{plan['take']}.json")]
        plan.setdefault("respell", []).append({"word": words.index(norm(sys.argv[3])), "text": sys.argv[4]})
        ip.write_text(json.dumps(plan, indent=1))
        print(f"respell {plan['respell'][-1]}")
        return
    if cmd == "raw":
        from assemble_short import vo_words

        key, tj = sys.argv[3], job / "transcript" / f"{sys.argv[3]}.json"
        words = [norm(w["w"]) for w in vo_words(tj)]
        raw = {(str(words.index(k[1:])) if k.startswith("@") else k): v for k, v in json.loads(sys.argv[4]).items()}
        fp = job / "edit/captions_fix.json"
        fp.write_text(json.dumps({key: raw, "_base": {key: hashlib.sha256(tj.read_bytes()).hexdigest()}}))
        print(f"raw {key}: {len(raw)} entries")
        return
    label = sys.argv[3]
    edl, base = json.loads(edl_p.read_text()), json.loads(base_p.read_text())
    if cmd == "same":
        ref = job / f"out/cf-{sys.argv[4]}-edl.json" if len(sys.argv) > 4 else base_p
        check(f"{label}: EDL byte-identical to {ref.name}", edl_p.read_bytes() == ref.read_bytes())
    elif cmd == "contains":
        caps = [x["content"].replace("\n", " ") for x in edl["text"] if x["kind"] == "caption"]
        check(f"{label}: a caption reads '{sys.argv[4]}'", any(sys.argv[4].lower() in c.lower() for c in caps),
              [c for c in caps if sys.argv[4].split()[0].strip(",").lower() in c.lower()][:2])
    elif cmd == "flagged":
        flags = json.loads((job / "edit/pacing.json").read_text()).get("flags", [])
        check(f"{label}: flagged '{sys.argv[4]}'", any(sys.argv[4] in f for f in flags), flags[-3:])
    elif cmd == "compare":
        bc = [x for x in base["text"] if x["kind"] == "caption"]
        ec = [x for x in edl["text"] if x["kind"] == "caption"]
        check(f"{label}: same number of captions", len(bc) == len(ec), f"{len(ec)} vs {len(bc)}")
        moved = [x["id"] for x, y in zip(ec, bc) if (x["t"], x["dur"], x["x"], x["y"]) != (y["t"], y["dur"], y["x"], y["y"])]
        check(f"{label}: every caption keeps its timing and place (FM 40)", not moved, moved[:4])
        check(f"{label}: clip segments identical, so the cut is unchanged (FM 41)", edl["segments"] == base["segments"])
        rest = lambda e: [x for x in e["text"] if x["kind"] != "caption"]  # noqa: E731
        check(f"{label}: non-caption text, SFX, voiceover identical", (rest(edl), edl.get("sfx"), edl.get("voiceover"))
              == (rest(base), base.get("sfx"), base.get("voiceover")))
        want = stream(base)
        for pair in sys.argv[4:]:
            old, new = pair.split("=>")
            check(f"{label}: baseline captions contain '{old}' once", want.count(norm(old)) == 1, want.count(norm(old)))
            want = want.replace(norm(old), norm(new)).replace("  ", " ").strip()
        got = stream(edl)
        check(f"{label}: caption text edited as asked, no word lost or doubled (FM 43)", got == want,
              f"\n      got:  {got}\n      want: {want}" if got != want else "")
    print(f"{cmd.upper()} {label}: {'PASS' if not fails else f'FAIL ({len(fails)})'}")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
