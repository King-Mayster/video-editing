"""Progress runs, read side: <job>/log/runs/<stage>.<run>.json, written by vlog-edit's progress.py (one file per run, `run`
is 8 hex). Files only, no vlog-edit import. A pre-change <stage>.json is read too until the next run of that stage sweeps it.
Junk, dot-named, symlinked and non-regular files (a FIFO) are skipped, never an error; a symlinked log/ or log/runs reads as empty."""

import json
import os
import re
import stat
import time
from pathlib import Path

OPEN = ("queued", "working", "second_look")
NAME = re.compile(r"([a-z_]+)(?:\.([0-9a-f]{8}))?\.json")


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def is_live(d, now=None):
    lease = _num(d.get("lease_until"))
    return d.get("ended") is None and lease is not None and lease > (time.time() if now is None else now)


def _regular(p):
    """A regular file (lstat): never a symlink, a FIFO (its read would hang) or a folder."""
    try:
        return stat.S_ISREG(os.lstat(p).st_mode)
    except OSError:
        return False


def _key(d):
    """Newest = largest (started, run), as progress.py."""
    return (_num(d.get("started")) or 0, str(d.get("run", "")))


def files(job, stage=None):
    """Every readable run file of `stage` (all stages when None), oldest (`started`, `run`) first. Each is a copy with `stage`
    set from the file name and `clips` a dict. A <stage>.<run>.json whose inner `run` differs from its name is skipped."""
    out = []
    rs = Path(job) / "log/runs"
    if rs.is_symlink() or rs.parent.is_symlink():
        return out
    for p in rs.glob(f"{stage}.*json" if stage else "*.json"):
        m = NAME.fullmatch(p.name)
        if not m or (stage and m[1] != stage) or not _regular(p):
            continue
        try:
            d = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and isinstance(d.get("clips"), dict) and (m[2] is None or d.get("run") == m[2]):
            out.append({**d, "stage": m[1]})
    return sorted(out, key=_key)


def _merge(fs):
    out = {}
    for d in fs:
        out.setdefault(d["stage"], {}).update(d["clips"])
    return out


def live(job, stage=None):
    """{stage: {clip: state}} over live runs; a clip in two live runs takes the newest run's state. A live run with no
    clips still counts: its stage maps to {}. Test `stage in live(...)`, never the truthiness of the clip map."""
    return _merge(d for d in files(job, stage) if is_live(d))


def newest(job, stage):
    """The run of `stage` with the newest `started`, live or not, or None."""
    fs = files(job, stage)
    return fs[-1] if fs else None


def progress(job):
    """{stage, done, total} for the stage of the newest live run that lists clips (that stage's live clips merged as in
    live()), or None. One read of the folder, one clock reading."""
    now = time.time()
    lv = [d for d in files(job) if is_live(d, now)]
    with_clips = [d for d in lv if d["clips"]]
    if not with_clips:
        return None
    stage = with_clips[-1]["stage"]
    clips = _merge(d for d in lv if d["stage"] == stage)[stage]
    return {"stage": stage, "done": sum(1 for s in clips.values() if s not in OPEN), "total": len(clips)}
