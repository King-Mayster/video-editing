"""assemble_talk must refuse (exit 1, its own message, no Traceback, edl.json untouched) every bad plan below, on the synthetic
job. Cases are written against inserts.template.json with word-text anchors ('@word' / '@word#n'), so they hold for any
transcript of script.txt. Same failure modes as the source repo's talk fixture refusals (offline: no logos.py network case).
  refusals.py <job-dir>        # the e2e job (e2e_talk.sh step 3b); exit 0 = every case refused
"""
import copy
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_fixture  # noqa: E402

SIGN = [f"@{w}" for w in make_fixture.phrase().lower().split()]

JOB = Path(sys.argv[1]).resolve()
ASM = HERE.parents[1] / "scripts/assemble_talk.py"
base = json.loads((HERE / "inserts.template.json").read_text())
ins = lambda b, k: b["inserts"][k]  # noqa: E731  0 card, 1 still, 2 logo, 3 footage mountain, 4 footage found, 5 meme
FOOT = {"kind": "footage", "clip": "broll", "tag_idx": 0}
CASES = {  # name: (mutation, substring the refusal must contain)
    "unknown clip": (lambda b: ins(b, 3).update(clip="NOPE"), "clip NOPE not in input/manifest.json"),
    "tag_idx out of range": (lambda b: ins(b, 3).update(tag_idx=9), "tag_idx 9 out of range"),
    "unknown subject": (lambda b: ins(b, 3).update(subject="upper-left"), "subject 'upper-left' is not one of"),
    "unknown still": (lambda b: ins(b, 1).update(still_id="no-such-still"), "not in input/stills"),
    "anchor word inside a kill": (lambda b: ins(b, 1).update(word="@rules", until_word="@rules"), "is inside a kill"),
    "until_word inside a kill": (lambda b: ins(b, 3).update(until_word="@honestly"), "is inside a kill"),
    "until_word < word": (lambda b: ins(b, 3).update(until_word="@tried"), "< word"),
    "word out of range": (lambda b: ins(b, 3).update(word=999), "word 999 out of range"),
    "unbuilt kind meme_grid": (lambda b: b["inserts"].append({"word": "@clip", "kind": "meme_grid"}), "is not built yet (P1)"),
    "paper card unknown colour": (lambda b: ins(b, 0).update(paper="purple"), "paper 'purple' is not one of"),
    "paper card items out of order": (lambda b: ins(b, 0)["items"].reverse(), "items out of order"),
    "paper card item outside its window": (lambda b: ins(b, 0)["items"][2].update(word="@builds"), "outside the card window"),
    "paper card item word inside a kill": (lambda b: ins(b, 0)["items"][0].update(word="@rules"), "is inside a kill"),
    "paper card media (not built)": (lambda b: ins(b, 0).update(media={"still_id": "synthetic-hill"}), "media inside a paper card is not built yet"),
    "unknown kind": (lambda b: ins(b, 3).update(kind="hologram"), "unknown kind 'hologram'"),
    "meme not frozen (new query)": (lambda b: ins(b, 5).update(query="never fetched query"), "is not frozen in input/memes"),
    "meme pick changed, not re-frozen": (lambda b: ins(b, 5).update(pick=2), "pick 2 is not frozen in input/memes"),
    "unknown sfx name": (lambda b: b["sfx"][0].update(name="airhorn"), "reaction sfx 'airhorn' is not in the style's library"),
    "more reaction sfx than the style allows": (lambda b: b["sfx"].extend([{"name": "gasp", "word": "@clean"}, {"name": "gasp", "word": "@action"}]),
                                                "reaction SFX; the style allows 2"),
    "sfx word inside a kill": (lambda b: b["sfx"][0].update(word="@here"), "reaction sfx 0: word"),
    "hook end word inside a kill": (lambda b: b["hook"].update(end_word="@rules"), "hook end_word: word"),
    "hook headline missing": (lambda b: b["hook"].pop("headline"), "hook: headline missing"),
    "sound on a meme": (lambda b: ins(b, 5).update(sound=True, until_word="@footage"), "sound needs a footage insert with until_word"),
    "sound as seconds (sound_s) from the plan": (lambda b: ins(b, 3).update(sound_s=1.0), "sound_s is seconds from the plan"),
    "sound not a boolean": (lambda b: ins(b, 3).update(sound=2), "sound must be true or absent"),
    "video would end on a sound piece": (lambda b: (b["kills"].append({"from": SIGN[0], "to": SIGN[-1], "why": "t"}),
                                                    b["inserts"].append(FOOT | {"word": "@drop", "until_word": "@works", "sound": True})),
                                         "an insert's sound piece"),
    "logo not frozen (brand never resolved)": (lambda b: b["inserts"].append({"word": "@clip", "until_word": "@action", "kind": "logo",
                                                                              "brand": "Zzqx Nonbrand"}), "logo for brand 'Zzqx Nonbrand' is not frozen"),
    "logo pinned to another Commons file, not re-frozen": (lambda b: ins(b, 2).update(commons_file="File:CapCut logo.svg"),
                                                           "logo for brand 'CapCut' is not frozen"),
    "logo inside the hook headline": (lambda b: b["inserts"].append({"word": "@robot", "until_word": "@edit", "kind": "logo", "brand": "CapCut"}),
                                      "inside the hook headline"),
    "logo over the series tag": (lambda b: b["inserts"].append({"word": SIGN[min(2, len(SIGN) - 1)], "until_word": SIGN[-1], "kind": "logo", "brand": "CapCut"}),
                                 "over the series tag"),
    "full-frame insert over the series tag": (lambda b: b["inserts"].append(FOOT | {"word": "@works", "until_word": SIGN[-1]}), "over the series tag"),
    "respell word inside a kill": (lambda b: b.setdefault("respell", []).append({"word": "@rules", "text": "x"}), "respell: word"),
}
edl = JOB / "edit/edl.json"
before = hashlib.sha256(edl.read_bytes()).hexdigest() if edl.exists() else None
bad = []
for name, (mutate, want) in CASES.items():
    b = copy.deepcopy(base)
    mutate(b)
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        make_fixture.resolve(JOB, b, f.name)
    r = subprocess.run([sys.executable, str(ASM), str(JOB), "--inserts", f.name], capture_output=True, text=True)
    msg = (r.stderr.strip().splitlines() or ["(no message)"])[-1]
    ok = r.returncode == 1 and want in r.stderr and "Traceback" not in r.stderr
    print(f"{'REFUSED' if ok else 'NOT REFUSED'}  {name}: exit {r.returncode}: {msg[:150]}" + ("" if ok else f"  [expected: {want!r}]"))
    bad += [] if ok else [name]
after = hashlib.sha256(edl.read_bytes()).hexdigest() if edl.exists() else None
print(f"refusals {len(CASES) - len(bad)}/{len(CASES)}; " + ("job edl.json untouched" if before == after else "JOB edl.json WAS REWRITTEN"))
sys.exit(1 if bad or before != after else 0)
