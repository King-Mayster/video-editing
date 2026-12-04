"""<job>/log/runs/<stage>.<run>.json: what one run is doing, per clip. Written by code only; the portal reads it
(portal/scripts/runs.py, same naming).

  {"stage", "run": <8 hex>, "started", "lease_until", "clips": {"<clip>": "queued|working|second_look|done|failed"}, "ended": null|ts}

One file per run, so each writer owns its file: no lock, no read-modify-write between concurrent runs of a stage. A run is
live while `ended` is null and `lease_until` is in the future. A thread renews the lease every 10 s, so a crash or kill
lets it lapse within LEASE_S and the portal falls back to the clip's true state. In-session runs (shotlog --begin /
--record) have no thread: each call renews a longer lease (SESSION_LEASE_S), because Claude takes minutes per batch.

`stage` is [a-z_]+. A new Run sweeps its stage's files that are not live, keeping the newest one by (`started`, `run`)
(Your stuff reads the last learn run's `started` and `clips`), and always removes a pre-change `<stage>.json`. A swept run
whose holder is still running is recreated, with a fresh lease, by that holder's next write. Temp files end in `.tmp`, so
the `<stage>.*.json` glob never sees them. A file whose inner `run` is missing or differs from its name is ignored.
"""

import json
import re
import secrets
import threading
import time
from pathlib import Path

LEASE_S, RENEW_S, SESSION_LEASE_S = 60, 10, 600
OPEN = ("queued", "working", "second_look")
RUN_ID = re.compile(r"[0-9a-f]{8}")
STAGE = re.compile(r"[a-z_]+")


def _read(p):
    try:
        d = json.loads(p.read_text())
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and isinstance(d.get("clips"), dict) else None


def is_live(d):
    lease = d.get("lease_until")
    return d.get("ended") is None and isinstance(lease, (int, float)) and not isinstance(lease, bool) and lease > time.time()


def _key(d):
    """Newest = largest (started, run); runs.py breaks ties the same way."""
    s = d.get("started")
    return (s if isinstance(s, (int, float)) and not isinstance(s, bool) else 0, str(d.get("run", "")))


def _runs(job, stage):
    """[(path, data)] for <stage>.<run>.json files that parse and whose inner `run` equals the 8 hex in the name; symlinks,
    the legacy <stage>.json and anything else are never included. Sweep, resume and open all go through it."""
    out = []
    for p in (Path(job) / "log/runs").glob(f"{stage}.*.json"):
        rid = p.name[len(stage) + 1:-5]
        if RUN_ID.fullmatch(rid) and not p.is_symlink() and (r := _read(p)) is not None and r.get("run") == rid:
            out.append((p, r))
    return out


class Run:
    def __init__(self, job, stage, clips, lease_s=LEASE_S, renew=True, data=None, write=True, path=None):
        """A new run (data None), or one found by resume/open: then `data` and its `path` come from _runs."""
        assert STAGE.fullmatch(stage), f"progress: stage {stage!r} is not [a-z_]+"
        assert (data is None) == (path is None), "progress: data and path go together"
        self.lease_s, self.lock, self.stop = lease_s, threading.Lock(), threading.Event()
        if data is None:
            self._sweep(job, stage)
            data = {"stage": stage, "run": secrets.token_hex(4), "started": time.time(), "lease_until": 0,
                    "clips": {c: "queued" for c in clips}, "ended": None}
            path = Path(job) / "log/runs" / f"{stage}.{data['run']}.json"
        self.d, self.path = data, path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if write:
            with self.lock:
                self._write()
        if renew:
            threading.Thread(target=self._renew, daemon=True).start()

    @staticmethod
    def _sweep(job, stage):
        (Path(job) / "log/runs" / f"{stage}.json").unlink(missing_ok=True)
        dead = sorted((r for r in _runs(job, stage) if not is_live(r[1])), key=lambda r: _key(r[1]))
        for p, _ in dead[:-1]:
            p.unlink(missing_ok=True)  # two starts can sweep at once

    @classmethod
    def resume(cls, job, stage, clip=None, lease_s=SESSION_LEASE_S):
        """The live run holding `clip` in an OPEN state (newest `started` wins), else the newest live run, else None.
        Renews its lease. Never the legacy <stage>.json."""
        live = sorted((r for r in _runs(job, stage) if is_live(r[1])), key=lambda r: _key(r[1]), reverse=True)
        hit = next((r for r in live if clip is not None and r[1]["clips"].get(clip) in OPEN), live[0] if live else None)
        return cls(job, stage, (), lease_s=lease_s, renew=False, data=hit[1], path=hit[0]) if hit else None

    @classmethod
    def open(cls, job, stage, run_id, lease_s=SESSION_LEASE_S):
        """The run with this id (log/runs/<stage>.<run_id>.json), live or not, or None. Does not write or renew:
        check `live()` before acting on it; `set()` / `end()` write as usual."""
        hit = next(((p, d) for p, d in _runs(job, stage) if d["run"] == run_id), None) if isinstance(run_id, str) else None
        return cls(job, stage, (), lease_s=lease_s, renew=False, data=hit[1], path=hit[0], write=False) if hit else None

    def live(self):
        return is_live(self.d)

    def _write(self):
        self.d["lease_until"] = time.time() + self.lease_s
        tmp = self.path.with_name(f"{self.path.stem}.{secrets.token_hex(3)}.tmp")
        tmp.write_text(json.dumps(self.d))
        tmp.rename(self.path)

    def _renew(self):
        while not self.stop.wait(RENEW_S):
            with self.lock:
                if self.d["ended"] is None:
                    self._write()

    def get(self, clip):
        return self.d["clips"].get(clip)

    def set(self, clip, state):
        with self.lock:
            self.d["clips"][clip] = state
            self._write()

    def left(self):
        return [c for c, s in self.d["clips"].items() if s in OPEN]

    def end(self):
        self.stop.set()
        with self.lock:
            self.d["ended"] = time.time()
            self._write()
