"""The one writer of code-owned JSON state (edit/brief.json, CONFIG/kit/main/kit.json, learned.json): lock + temp file + rename.
Unknown keys are kept. The portal calls it for the creator's saves; Claude calls `ve brief <job> field=value ...` for interview answers.

  brief.py <job> platform=youtube goal="..." avoid="..." vo_mode=voice format=vertical|youtube|auto

Format follows the platform (youtube -> youtube, anything else -> vertical) unless Claude set it: `format_auto` remembers the
value the platform gave, so a `format` that differs from it was set by hand and a platform change leaves it alone.
`format=auto` hands it back to the platform.
"""
import fcntl
import json
import os
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

PLATFORMS = ("tiktok", "reels", "shorts", "youtube", "other")
VO_MODES = ("voice", "script", "story")
FORMATS = ("vertical", "youtube")
TEXT_MAX = 500
_LOCK = threading.RLock()


def derive(platform):
    return "youtube" if platform == "youtube" else "vertical"


def format_by(d):
    return "claude" if "format" in d and d["format"] != d.get("format_auto") else "platform"


@contextmanager
def locked(path):
    """One writer at a time, across threads (the portal) and processes (`ve brief` while the portal runs)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK, open(path.with_name(f".{path.name}.lock"), "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lk, fcntl.LOCK_UN)


def read(path):
    try:
        d = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def write_bytes(path, data):
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def update(path, fn):
    """fn(current dict) -> new dict, under the lock; written only when it changed. Returns (old, new)."""
    path = Path(path)
    with locked(path):
        old = read(path)
        new = fn(dict(old))
        if new != old:
            write_bytes(path, (json.dumps(new, indent=1, ensure_ascii=False) + "\n").encode())
        return old, new


def check(field, value):
    """The value, or ValueError with a plain reason."""
    if field == "platform" and value not in PLATFORMS:
        raise ValueError(f"platform must be one of {', '.join(PLATFORMS)}")
    if field in ("goal", "avoid") and (not isinstance(value, str) or len(value) > TEXT_MAX):
        raise ValueError(f"{field} must be text of at most {TEXT_MAX} characters")
    if field == "vo_mode" and value not in VO_MODES:
        raise ValueError(f"vo_mode must be one of {', '.join(VO_MODES)}")
    if field == "format" and value not in (*FORMATS, "auto"):
        raise ValueError("format must be vertical, youtube or auto")
    if field not in ("platform", "goal", "avoid", "vo_mode", "format"):
        raise ValueError(f"unknown field {field}")
    return value


def set_fields(job, fields):
    """Validate every field first, then one write. Returns {field: {from, to}} for what changed (format included)."""
    fields = {k: check(k, v) for k, v in fields.items()}

    def apply(d):
        manual = format_by(d) == "claude"
        for k, v in fields.items():
            if k != "format":
                d[k] = v
        if fields.get("format") == "auto":
            manual = False
        elif "format" in fields:
            d["format"], manual = fields["format"], True
        if not manual and "platform" in d:
            d["format"] = d["format_auto"] = derive(d["platform"])
        elif not manual:
            d.pop("format_auto", None)
            if fields.get("format") == "auto":
                d.pop("format", None)
        return d

    old, new = update(Path(job) / "edit/brief.json", apply)
    return {k: {"from": old.get(k), "to": new.get(k)} for k in ("platform", "goal", "avoid", "vo_mode", "format") if old.get(k) != new.get(k)}


if __name__ == "__main__":
    if len(sys.argv) < 3 or not Path(sys.argv[1]).is_dir() or not all("=" in a for a in sys.argv[2:]):
        sys.exit("usage: ve brief <job folder> field=value ... (platform, goal, avoid, vo_mode, format)")
    try:
        ch = set_fields(sys.argv[1], dict(a.split("=", 1) for a in sys.argv[2:]))
    except ValueError as e:
        sys.exit(f"ve brief: {e}")
    print(json.dumps(ch, ensure_ascii=False) if ch else "no change")
