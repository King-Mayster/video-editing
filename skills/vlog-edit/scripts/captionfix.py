"""Transcript fixes -> caption text (deterministic; plans/portal-screens.v2, Lane D). Fixes change caption text only: never a
timing, never which words are cut. Word index = position in assemble_short.vo_words(transcript/<key>.json), the list both
assemblers caption from.

edit/captions_fix.json: {"<clip|vo>": {"<word idx>": "text"}, "_base": {"<clip|vo>": sha256 of transcript/<clip|vo>.json}}.
"" blanks a word (dropped from the caption text, timing kept). A key whose _base no longer matches its transcript (re-run) is
ignored with a flag.

  apply(words, fixes) -> words   copies; text only (the original text stays in "w0": caption breaks are decided on it)
  load(job, key, n) -> (fixes, flags)
  diff(words, line) -> fixes     the edited line vs the transcript words of that line, relative indices
"""

import difflib
import hashlib
import json
import re
from pathlib import Path

FILE = "edit/captions_fix.json"
MAX_FIX = 200  # characters in one word's fix


def apply(words: list[dict], fixes: dict[int, str]) -> list[dict]:
    out = [dict(w) for w in words]
    for i, text in fixes.items():
        if 0 <= i < len(out):
            out[i].setdefault("w0", out[i]["w"])
            out[i]["w"] = text
    return out


def load(job, key, n):
    """The fixes for one transcript (clip or VO) and plain flags. A missing file or key is a no-op; a broken file, a stale
    _base or a bad entry is ignored with a flag, never an exception."""
    p = Path(job) / FILE
    if not p.is_file():
        return {}, []
    try:
        d = json.loads(p.read_text())
    except (OSError, ValueError):
        return {}, [f"{FILE} is not readable JSON; caption fixes not applied"]
    if not isinstance(d, dict):
        return {}, [f"{FILE} is not an object; caption fixes not applied"]
    raw = d.get(key)
    if raw is None:
        return {}, []
    base = d.get("_base") if isinstance(d.get("_base"), dict) else {}
    tj = Path(job) / "transcript" / f"{key}.json"
    if not tj.is_file() or base.get(key) != hashlib.sha256(tj.read_bytes()).hexdigest():
        return {}, [f"caption fixes for {key} are for an older transcript; not applied (fix the transcript again)"]
    if not isinstance(raw, dict):
        return {}, [f"{FILE} {key}: not an object; caption fixes not applied"]
    fixes, bad = {}, []
    for k, text in raw.items():
        # an index is at most 9 digits (int() refuses 4300+), a fix is one short phrase; control characters go
        text = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", text).split()) if isinstance(text, str) else None
        if re.fullmatch(r"\d{1,9}", str(k)) and int(k) < n and text is not None and len(text) <= MAX_FIX:
            fixes[int(k)] = text
        else:
            bad.append(str(k)[:12])
    return fixes, [f"{FILE} {key}: ignored {len(bad)} bad entr{'y' if len(bad) == 1 else 'ies'} {bad[:5]}"] if bad else []


def diff(words: list[str], line: str) -> dict[int, str]:
    """Edited line -> per-word overrides (plan rules): an equal-length replace is 1:1; an unequal replace puts the new words
    on the first replaced word and blanks the rest; an insert joins the previous word (the first word for an insert at the
    start); a delete blanks those words."""
    new = line.split()
    fixes = {}
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=words, b=new, autojunk=False).get_opcodes():
        if op == "replace" and i2 - i1 == j2 - j1:
            fixes.update({i1 + k: new[j1 + k] for k in range(i2 - i1)})
        elif op == "replace":
            fixes.update({i: "" for i in range(i1, i2)} | {i1: " ".join(new[j1:j2])})
        elif op == "insert" and words:
            at = i1 - 1 if i1 else 0
            cur = fixes.get(at, words[at])
            ins = " ".join(new[j1:j2])
            fixes[at] = " ".join(t for t in ((cur, ins) if i1 else (ins, cur)) if t)
        elif op == "delete":
            fixes.update({i: "" for i in range(i1, i2)})
    return fixes
