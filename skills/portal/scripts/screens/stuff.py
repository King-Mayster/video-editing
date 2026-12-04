"""Your stuff (top-bar link): the brand kit in CONFIG/kit/main (uploads, colours), the Inspiration board (My past posts, Creators I
like: kit.json past[] / inspo[] with ids and notes) and What I learned (learned.json rules and notes, per base).
An approved rule's patch lands in the user style layer only when PATCHABLE allows every path and value and stylecfg.load accepts the
result in a child process; approved.json keeps {sha, prev} per rule so Undo restores exactly what was there."""
import fnmatch
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import brief
import portal_server as core
import runs
import upload
from kit import KIT, LEARN, STYLES
from portal_server import LOCK
from upload import MB

ID = "stuff"
TITLE = "Your stuff"
TYPES = ("kit_upload", "kit_colours", "rule_ok", "rule_fix", "rule_undo", "inspo_add", "inspo_note", "inspo_remove")
FILE_ROOTS = (KIT, LEARN, STYLES)
IMAGE, FONT, AUDIO, CLIP = (".png", ".jpg", ".jpeg"), (".ttf", ".otf"), (".mp3", ".m4a", ".wav"), (".mp4", ".mov")
# kind -> (extensions, cap, upload kind, needs the rights box, one file or a list)
KINDS = {
    "logo": (IMAGE, 10 * MB, "image", False, "one"), "fonts": (FONT, 20 * MB, "font", True, "list"),
    "music": (AUDIO, 200 * MB, "audio", True, "list"), "intro": (CLIP, 2000 * MB, "video", False, "one"),
    "outro": (CLIP, 2000 * MB, "video", False, "one"), "overlays": ((".png",), 20 * MB, "image", False, "list"),
    "past": (CLIP, 4000 * MB, "video", False, "list"), "inspo": (CLIP, 4000 * MB, "video", False, "list"),
}
BOARD = ("past", "inspo")  # the two pockets of the Inspiration board
SHOWN = ("logo", "overlays")  # image kinds the page shows as thumbnails; nothing else in the kit is served
NAME = re.compile(r"[A-Za-z0-9_-]+")
HEX = re.compile(r"#[0-9A-Fa-f]{6}")
BID = re.compile(r"[pi]-[0-9a-f]{8}")
DOTTED = re.compile(r"[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)*")
FIX_MAX, NOTE_MAX = 2000, 300
OPEN = ("queued", "working", "second_look")
BASES = {"talking-head": "Talking head", "voiceover-short": "Voiceover short"}
NOTHING = "This rule has nothing I can apply. Use Fix this to tell me what you want."
S = Path(__file__).resolve().parents[3] / "vlog-edit" / "scripts"


def entry(kind, name):
    rel = f"{kind}/{name}"
    if kind == "fonts":
        return {"file": rel, "family": Path(name).stem, "owned": True}
    if kind == "music":
        return {"file": rel, "owned": True}
    return rel


def board_id(kind, f):
    """Pocket letter + 8 hex of sha256(first 1 MB + size): the same bytes give the same id in either pocket (after the letter)."""
    h = hashlib.sha256()
    with open(f, "rb") as fh:
        h.update(fh.read(1 << 20))
    h.update(str(f.stat().st_size).encode())
    return f"{kind[0]}-{h.hexdigest()[:8]}"


def board_file(kind, e):
    """KIT/<kind>/<name> for a board entry, or None (a file outside its pocket, a dot name, a folder)."""
    rel = str(e.get("file", "")) if isinstance(e, dict) else ""
    name = rel[len(kind) + 1:] if rel.startswith(f"{kind}/") else ""
    return KIT / kind / name if name and "/" not in name and not name.startswith(".") else None


def board():
    """kit.json, with an id given (once, written) to any old past/inspo entry that has none."""
    def fill(d):
        for kind in BOARD:
            if isinstance(d.get(kind), list):
                d[kind] = [{**e, "id": board_id(kind, f)} if isinstance(e, dict) and not e.get("id") and (f := board_file(kind, e)) and f.is_file()
                           and not f.is_symlink() else e for e in d[kind]]
        return d

    with LOCK:
        return brief.update(KIT / "kit.json", fill)[1]


def entries(k):
    return [(kind, e) for kind in BOARD if isinstance(k.get(kind), list) for e in k[kind] if isinstance(e, dict) and BID.fullmatch(str(e.get("id", "")))]


def learn_run():
    """The style learner's newest run (LEARN/log/runs/learn.<run>.json), live or ended: (clips, started, live)."""
    r = runs.newest(LEARN, "learn") or {}
    clips = r.get("clips", {})
    return clips, r.get("started") if isinstance(r.get("started"), (int, float)) else None, runs.is_live(r)


def thumb(bid):
    d = LEARN / bid / "frames"
    fs = sorted(d.glob(f"{bid}-*.jpg")) if d.is_dir() else []
    return frame_url({"file": f"{bid}/frames/{fs[0].name}"}) if fs else None


def board_view(k):
    clips, started, live = learn_run()
    out = {"past": [], "inspo": []}
    for kind, e in entries(k):
        f = board_file(kind, e)
        if not f or not f.is_file():
            continue
        bid = e["id"]
        if (LEARN / bid / "learn.json").is_file():
            state = "studied"
        elif live and clips.get(bid) in OPEN:
            state = "studying"
        elif clips and bid not in clips and started and f.stat().st_mtime < started:
            state = "skipped"  # on the board when the run started and left out by the frame budget
        else:
            state = "new"
        out[kind].insert(0, {"id": bid, "name": f.name, "note": str(e.get("note", ""))[:NOTE_MAX], "added": str(e.get("added", "")),
                             "state": state, "thumb": thumb(bid) if state == "studied" else None})
    for kind in BOARD:
        out[kind] += [{"name": x["name"], "state": "copying"} for x in upload.files(KIT / kind, CLIP) if x["state"] == "copying"]
    done = sum(1 for s in clips.values() if s == "done")
    out["studying"] = {"done": done, "total": len(clips)} if live else None
    return out


def view():
    k = board()
    items = {}
    for kind, (exts, *_rest) in KINDS.items():
        if kind in BOARD:
            continue
        items[kind] = upload.files(KIT / kind, exts)
        for f in items[kind]:
            if kind in SHOWN and f["state"] == "ready":
                f["url"] = f"/api/stuff/file/{kind}/{f['name']}"
            f["current"] = k.get(kind) == f"{kind}/{f['name']}" if KINDS[kind][4] == "one" else True
    return {"kit": {"colours": [c for c in k.get("colours", []) if isinstance(c, str)], "items": items}, "board": board_view(k),
            "learned": learned_all()}


def learned_file(style):
    return STYLES / style / "learned.json" if isinstance(style, str) and NAME.fullmatch(style) else None


def canon(v):
    if isinstance(v, dict):
        return {k: canon(x) for k, x in v.items()}
    if isinstance(v, list):
        return [canon(x) for x in v]
    return int(v) if isinstance(v, float) and v.is_integer() else v


def rule_sha(r):
    """Hash of what gets applied (key, patch, grade), normalised: grade absent = false, 46.0 == 46, keys sorted. Wording and `seen`
    are left out, so a re-synth that only recounts keeps the approval."""
    d = {"key": r.get("key"), "patch": canon(r.get("patch")), "grade": bool(r.get("grade"))}
    return hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()


def source(r):
    """past | inspo | both from the cited frames' id prefixes (p-/i-), widened by what the file claims: a hand-edited
    from: past with an i- frame is not past."""
    kinds = {str(f.get("file", ""))[:1] for f in r.get("frames", []) if isinstance(f, dict) and BID.match(str(f.get("file", "")))}
    kinds |= {"p", "i"} if r.get("from") == "both" else {r["from"][0]} if r.get("from") in ("past", "inspo") else set()
    return {frozenset("p"): "past", frozenset("i"): "inspo"}.get(frozenset(kinds), "both" if kinds else None)


def approved_sha(a, key):
    """approved.json entry -> the approved rule hash. The older page wrote {key: sha}: a bare string is approved, with no prev."""
    e = a.get(key)
    return e if isinstance(e, str) else e.get("sha") if isinstance(e, dict) else None


def migrate(a):
    return {k: {"sha": v, "prev": {}} if isinstance(v, str) else v for k, v in a.items()}


def learned(style):
    """(file sha, rules, approved, notes, doc) for one style, or None."""
    f = learned_file(style)
    if not f or not f.is_file():
        return None
    raw = f.read_bytes()
    try:
        d = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(d, dict):
        return None
    pick = lambda xs: [r for r in xs if isinstance(r, dict) and isinstance(r.get("key"), str)] if isinstance(xs, list) else []
    return hashlib.sha256(raw).hexdigest(), pick(d.get("rules")), brief.read(f.with_name("approved.json")), pick(d.get("notes")), d


def frame_url(fr):
    rel = str(fr.get("file", "")) if isinstance(fr, dict) else ""
    p = (LEARN / rel).resolve()
    ok = rel and LEARN.resolve() in p.parents and p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png")
    return f"/api/stuff/frame/{p.relative_to(LEARN.resolve())}" if ok else None


def previews(style):
    d = STYLES / style / "preview"
    fs = sorted(p for p in d.glob("*.png") if not p.is_symlink() and NAME.fullmatch(p.stem)) if d.is_dir() else []
    return [{"kind": p.stem, "url": f"/api/stuff/preview/{style}/{p.name}", "v": int(p.stat().st_mtime)} for p in fs]


def learned_all():
    out = []
    clips, _s, live = learn_run()
    pending = sum(1 for s in clips.values() if s in OPEN) if live else 0
    for f in sorted(STYLES.glob("*/learned.json")) if STYLES.is_dir() else []:
        got = learned(f.parent.name)
        if not got:
            continue
        sha, rules, ok, notes, d = got
        src = d.get("sources") if isinstance(d.get("sources"), list) else []
        out.append({"style": f.parent.name, "title": BASES.get(f.parent.name, f.parent.name.replace("-", " ").capitalize()), "sha": sha,
                    "partial": d.get("partial") is True, "sources": len(src), "pending": pending, "preview": previews(f.parent.name),
                    "rules": [{
                        "key": r["key"], "name": str(r.get("name") or r["key"].title()), "seen": str(r.get("seen", "")), "rule": str(r.get("rule", "")),
                        "from": source(r), "grade": bool(r.get("grade")), "approved": approved_sha(ok, r["key"]) == rule_sha(r),
                        "frames": [{"url": u, "src": str(fr.get("src", "")), "t": fr.get("t")} for fr in r.get("frames", []) if (u := frame_url(fr))],
                    } for r in rules],
                    "notes": [{"key": n["key"], "text": str(n.get("text", "")), "seen": str(n.get("seen", "")), "from": source(n)} for n in notes]})
    return out


def take(req):
    q = lambda k: req.query.get(k, [""])[0]
    kind, name = q("kind"), upload.safe_name(q("name"))
    if kind not in KINDS:
        return 400, {"error": "unknown kind"}
    exts, cap, ukind, own, count = KINDS[kind]
    if Path(name).suffix.lower() not in exts:
        return 415, {"error": upload.WRONG[ukind] if kind != "overlays" else "Overlays must be PNG images."}
    if own and q("own") != "1":
        return 400, {"error": "Tick the box to say you own it or have the rights first."}
    code, out = upload.receive(req, KIT / kind, name, cap, ukind)
    if code != 200:
        return code, out
    if kind in BOARD:  # the id needs the landed bytes, so the duplicate check runs after the upload and removes the copy
        f = KIT / kind / out["file"]
        bid = board_id(kind, f)
        with LOCK:
            if any(x["id"][2:] == bid[2:] and (g := board_file(k, x)) and g != f and g.is_file() for k, x in entries(board())):
                f.unlink(missing_ok=True)
                return 409, {"error": "That video is already on the board."}
            e = {"id": bid, "file": f"{kind}/{out['file']}", "added": time.strftime("%Y-%m-%d")}

            def add(d):  # an entry with the same bytes whose file was deleted outside the portal is dropped, not kept as a ghost
                for b in BOARD:
                    d[b] = [x for x in d.get(b, []) if not (isinstance(x, dict) and str(x.get("id", ""))[2:] == bid[2:])] if isinstance(d.get(b), list) else []
                d[kind] = d[kind] + [e]
                return d

            brief.update(KIT / "kit.json", add)
            core.append([{"ts": time.time(), "type": "inspo_add", "kind": kind, "id": bid, "file": e["file"], "note": ""}], screen=ID)
        return 200, {**out, "id": bid}
    e = entry(kind, out["file"])

    def add(d):
        d[kind] = e if count == "one" else (d[kind] if isinstance(d.get(kind), list) else []) + [e]
        return d

    with LOCK:
        brief.update(KIT / "kit.json", add)
        core.append([{"ts": time.time(), "type": "kit_upload", "kind": kind, "file": out["file"], "size": out["size"],
                      **({"own": True} if own else {})}], screen=ID)
    return code, out


take.raw = True
take.max_bytes = 4000 * MB  # the largest pocket; each kind's own cap is checked in upload.receive


def colours(req):
    c = req.body.get("colours") if isinstance(req.body, dict) else None
    if not isinstance(c, list) or len(c) > 12 or not all(isinstance(x, str) and HEX.fullmatch(x) for x in c):
        return 400, {"error": "Colours are up to 12 hex values like #E9C46A."}
    c = [x.upper() for x in c]
    with LOCK:
        old, _ = brief.update(KIT / "kit.json", lambda d: {**d, "colours": c})
        if old.get("colours") != c:
            core.append([{"ts": time.time(), "type": "kit_colours", "from": old.get("colours"), "to": c}], screen=ID)
    return 200, {"colours": c}


def board_hit(body):
    bid = body.get("id") if isinstance(body, dict) else None
    return next(((kind, e) for kind, e in entries(board()) if e["id"] == bid), None) if isinstance(bid, str) else None


def note(req):
    text = req.body.get("note") if isinstance(req.body, dict) else None
    if not isinstance(text, str) or len(text) > NOTE_MAX:
        return 400, {"error": f"Notes are up to {NOTE_MAX} characters."}
    with LOCK:
        hit = board_hit(req.body)
        if not hit:
            return 400, {"error": "That video isn't on the board any more. Reload to see the board."}
        kind, e = hit
        brief.update(KIT / "kit.json", lambda d: {**d, kind: [{**x, "note": text} if isinstance(x, dict) and x.get("id") == e["id"] else x
                                                              for x in d.get(kind, [])]})
        if e.get("note", "") != text:
            core.append([{"ts": time.time(), "type": "inspo_note", "id": e["id"], "from": e.get("note", ""), "to": text}], screen=ID)
    return 200, {"saved": 1}


def remove(req):
    """Off the board: the file moves to KIT/<kind>/.trash/ (never served, never deleted), the entry leaves kit.json."""
    with LOCK:
        hit = board_hit(req.body)
        if not hit:
            return 400, {"error": "That video isn't on the board any more. Reload to see the board."}
        kind, e = hit
        f = board_file(kind, e)
        if f and (f.is_file() or f.is_symlink()):
            if (KIT / kind / ".trash").is_symlink():
                return 400, {"error": "I couldn't put that video aside safely, so I left it on the board."}
            (KIT / kind / ".trash").mkdir(exist_ok=True)
            os.rename(f, upload.claim(KIT / kind / ".trash", f.name))
        brief.update(KIT / "kit.json", lambda d: {**d, kind: [x for x in d.get(kind, []) if not (isinstance(x, dict) and x.get("id") == e["id"])]})
        core.append([{"ts": time.time(), "type": "inspo_remove", "id": e["id"]}], screen=ID)
    return 200, {"removed": 1}


def getpath(d, dotted):
    for k in dotted.split("."):
        if not isinstance(d, dict) or k not in d:
            return None
        d = d[k]
    return d


def setpath(d, dotted, value):
    *path, last = dotted.split(".")
    for k in path:
        if not isinstance(d.get(k), dict):
            d[k] = {}
        d = d[k]
    d[last] = value


def delpath(d, dotted):
    """Remove the key, then any parent the removal left empty (so an undo leaves the layer as it was)."""
    keys = dotted.split(".")
    chain = [d]
    for k in keys[:-1]:
        if not isinstance(chain[-1].get(k), dict):
            return
        chain.append(chain[-1][k])
    chain[-1].pop(keys[-1], None)
    for i in range(len(keys) - 1, 0, -1):
        if chain[i]:
            break
        chain[i - 1].pop(keys[i - 1], None)


def validate(style, layer):
    """stylecfg.load(style) with this user layer, in a child process (it exits on a bad style). None, or a plain reason.
    The child's CONFIG is a temp folder; <tmp>/kit/main links to the real KIT so a kit: font resolves (stylecfg checks it stays inside)."""
    tmp = Path(tempfile.mkdtemp(prefix="ve-style-"))
    try:
        (tmp / "styles").mkdir()
        (tmp / "kit").mkdir()
        (tmp / "kit" / "main").symlink_to(KIT, target_is_directory=True)
        (tmp / "styles" / f"{style}.json").write_text(json.dumps(layer))
        code = "import sys; sys.path.insert(0, sys.argv[1]); import stylecfg; stylecfg.load(sys.argv[2])"
        r = subprocess.run([sys.executable, "-B", "-c", code, str(S), style], env={**os.environ, "VE_CONFIG": str(tmp)},
                           capture_output=True, text=True, timeout=60)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)  # removes the link, never what it points at
    if r.returncode == 0:
        return None
    msg = r.stderr.lower()
    if "font" in msg:
        return "That change needs a font that isn't installed, so I kept your style as it was."
    if "not installed" in msg:
        return "That style isn't installed here, so I kept everything as it was."
    return "That change doesn't fit your style, so I kept it as it was."


def patchable():
    spec = importlib.util.spec_from_file_location("patchable", S / "patchable.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def allowed(style, rule):
    """Every patch path listed under the rule's key for this base, every value valid for its spec, no inspo ban. Fails closed."""
    patch = rule.get("patch")
    if not isinstance(patch, dict) or not patch or not all(isinstance(k, str) and DOTTED.fullmatch(k) for k in patch):
        return False
    try:
        P = patchable()
        from jsonschema import Draft202012Validator
    except (ImportError, OSError, SyntaxError):
        return False
    spec = P.PATCHABLE.get(rule["key"])
    frm = source(rule)
    if not spec or style not in spec["bases"] or (spec.get("past_only") and frm != "past"):
        return False
    for path, v in patch.items():
        ps = spec["paths"].get(path)
        if ps is None or style not in spec.get("path_bases", {}).get(path, spec["bases"]) or not Draft202012Validator(ps).is_valid(v):
            return False
        if frm != "past" and any(fnmatch.fnmatchcase(path, b) for b in P.INSPO_BANNED):
            return False
    return True


def needs_yes(rule):
    try:
        return bool(rule.get("grade") or patchable().PATCHABLE.get(rule["key"], {}).get("grade"))
    except (OSError, SyntaxError):
        return True


def find(body, notes=False):
    style = body.get("style") if isinstance(body, dict) else None
    got = learned(style)
    if not got:
        return None
    rule = next((r for r in got[1] + (got[3] if notes else []) if r["key"] == body.get("key")), None)
    return (style, got, rule) if rule else None


def own_frame():
    """A frame from the creator's own past post for the preview stills, else '-' (the preview maker picks its fallback)."""
    for kind, e in entries(brief.read(KIT / "kit.json")):
        d = LEARN / e["id"] / "frames"
        fs = sorted(d.glob(f"{e['id']}-*.jpg")) if kind == "past" and d.is_dir() else []
        if fs:
            return str(fs[0])
    return "-"


def stills(style):
    """Re-make CONFIG/styles/<style>/preview/*.png with the style as it is now (S/preview_still.py, when installed)."""
    script = S / "preview_still.py"
    if script.is_file():
        try:
            subprocess.run([sys.executable, "-B", str(script), style, own_frame(), str(STYLES / style / "preview")], capture_output=True, timeout=120)
        except subprocess.TimeoutExpired:
            pass


def write_layer(layer, d):
    if d:
        brief.write_bytes(layer, (json.dumps(d, indent=1, ensure_ascii=False) + "\n").encode())
    else:
        layer.unlink(missing_ok=True)


def rule_ok(req):
    hit = find(req.body)
    if not hit:
        return 400, {"error": "unknown rule"}
    style, (sha, _rules, approved, _n, _d), rule = hit
    if req.body.get("sha") != sha:
        return 409, {"error": "Your style notes changed. Reload to see the new ones."}
    if not allowed(style, rule):
        return 400, {"error": NOTHING}
    if needs_yes(rule) and req.body.get("grade_yes") is not True:
        return 400, {"error": "This one changes the colour of your footage. Tick yes first."}
    if approved_sha(approved, rule["key"]) == rule_sha(rule):
        return 200, {"saved": 0}
    patch = rule["patch"]
    layer = STYLES / f"{style}.json"
    with LOCK:
        with brief.locked(layer):  # read, validate and write under one lock: no write in between is lost
            if layer.exists() and not isinstance(core.load(layer), dict):
                return 400, {"error": "Your saved style can't be read, so I left it alone."}
            new = brief.read(layer)
            prev = {k: getpath(new, k) for k in patch}
            old = approved.get(rule["key"])
            if isinstance(old, dict) and isinstance(old.get("prev"), dict):  # a revised rule: undo still goes back to before the first one
                prev.update({k: v for k, v in old["prev"].items() if k in patch})
            for k, v in patch.items():
                setpath(new, k, v)
            why = validate(style, new)
            if why:
                return 400, {"error": why}
            write_layer(layer, new)
        brief.update(learned_file(style).with_name("approved.json"), lambda d: {**migrate(d), rule["key"]: {"sha": rule_sha(rule), "prev": prev}})
        core.append([{"ts": time.time(), "type": "rule_ok", "style": style, "key": rule["key"], "learned_sha": sha,
                      **({"grade": True} if rule.get("grade") else {})}], screen=ID)
    stills(style)
    return 200, {"saved": 1}


def rule_undo(req):
    """Put back what each patched path held before the approval (last in, first out: a path changed since is left alone)."""
    hit = find(req.body)
    if not hit:
        return 400, {"error": "unknown rule"}
    style, (sha, _rules, approved, _n, _d), rule = hit
    if approved_sha(approved, rule["key"]) != rule_sha(rule):
        return 400, {"error": "That rule isn't in your style, so there's nothing to undo."}
    prev = approved[rule["key"]].get("prev") if isinstance(approved[rule["key"]], dict) else None
    patch = rule.get("patch") if isinstance(rule.get("patch"), dict) else {}
    if not prev or not isinstance(prev, dict):
        return 409, {"error": "There's no earlier value saved for this one, so I left your style as it is."}
    layer = STYLES / f"{style}.json"
    left = []
    with LOCK:
        with brief.locked(layer):
            if layer.exists() and not isinstance(core.load(layer), dict):
                return 400, {"error": "Your saved style can't be read, so I left it alone."}
            new = brief.read(layer)
            for k, v in prev.items():
                if not isinstance(k, str) or not DOTTED.fullmatch(k) or getpath(new, k) != patch.get(k):
                    left.append(k)
                elif v is None:
                    delpath(new, k)
                else:
                    setpath(new, k, v)
            why = validate(style, new)
            if why:
                return 400, {"error": why.replace("That change", "Undoing that")}
            write_layer(layer, new)
        brief.update(learned_file(style).with_name("approved.json"), lambda d: {k: v for k, v in migrate(d).items() if k != rule["key"]})
        core.append([{"ts": time.time(), "type": "rule_undo", "style": style, "key": rule["key"], "learned_sha": sha}], screen=ID)
    stills(style)
    return 200, {"undone": 1, **({"note": "Part of this changed since you approved it, so I left that part as is."} if left else {})}


def rule_fix(req):
    hit = find(req.body, notes=True)
    text = req.body.get("text") if isinstance(req.body, dict) else None
    if not hit or not isinstance(text, str) or not text.strip() or len(text) > FIX_MAX:
        return 400, {"error": f"Write what should change, up to {FIX_MAX} characters."}
    style, (sha, *_r), rule = hit
    core.append([{"ts": time.time(), "type": "rule_fix", "style": style, "key": rule["key"], "text": text.strip(), "learned_sha": sha}], screen=ID)
    return 200, {"saved": 1}


def kit_file(req):
    kind, _, name = req.rest.partition("/")
    return core.inside(KIT / kind, name) if kind in SHOWN else None


def frame(req):
    f = core.inside(LEARN, req.rest)
    return f if f and f.suffix.lower() in (".jpg", ".jpeg", ".png") else None


def preview(req):
    """Only CONFIG/styles/<base>/preview/<name>.png: the user layer, approved.json and learned.json sit one folder up and stay 404."""
    style, _, name = req.rest.partition("/")
    if not NAME.fullmatch(style) or not re.fullmatch(r"[A-Za-z0-9_-]+\.png", name):
        return None
    return core.inside(STYLES / style / "preview", name)


ROUTES = {
    ("GET", "/api/stuff"): lambda req: (200, view()),
    ("GET", "/api/stuff/file/"): kit_file,
    ("GET", "/api/stuff/frame/"): frame,
    ("GET", "/api/stuff/preview/"): preview,
    ("POST", "/api/stuff/upload"): take,
    ("POST", "/api/stuff/colours"): colours,
    ("POST", "/api/stuff/note"): note,
    ("POST", "/api/stuff/remove"): remove,
    ("POST", "/api/stuff/rule_ok"): rule_ok,
    ("POST", "/api/stuff/rule_undo"): rule_undo,
    ("POST", "/api/stuff/rule_fix"): rule_fix,
}
