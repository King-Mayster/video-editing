"""Portal core (frozen: screens are added as files under screens/, this file is not edited)."""
import fcntl
import importlib.util
import json
import mimetypes
import os
import re
import secrets
import socket
import stat
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, quote, unquote, urlparse

if __name__ == "__main__":
    sys.modules["portal_server"] = sys.modules[__name__]  # screens `import portal_server` and get this module, not a second copy

JOB = Path(sys.argv[1]).resolve()
URLFILE = Path(sys.argv[2])
PORT = int(os.environ.get("VE_PORT", "0"))
FFMPEG = os.environ.get("VE_FFMPEG", "ffmpeg")
HERE = Path(__file__).resolve().parent
WEB = HERE.parent / "web"
FEEDBACK = JOB / "edit" / "feedback.jsonl"
TOKEN = secrets.token_urlsafe(24)
LOCK = threading.RLock()
UNSAVED = {"n": 0}
STATES = ("waiting_ok", "your_turn", "running", "done")
LEGACY = {"clips": {"/api/clips", "/frame/", "/feedback"}}  # Clips predates /api/<ID>
INLINE = ("image/png", "image/jpeg", "video/", "audio/")  # everything else downloads (plus /web/ assets), never renders in the panel
# userenv.CONFIG's rule; a screen may serve files only from folders under it (FILE_ROOTS), e.g. the brand kit
CONFIG = Path(os.environ.get("VE_CONFIG") or Path.home() / ".config" / (os.environ.get("VE_APP") or "video-editor")).resolve()
ROOTS = []
DATA = []  # userenv.DATA, looked up once on the first SERVE entry
SERVED = []  # SERVE patterns as the resolved folder before the *; the tail is always <job id>/log/portal/home.jpg
SERVE_TAIL = ("log", "portal", "home.jpg")
JOB_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,80}")
GRACE = float(os.environ.get("VE_UPLOAD_GRACE_S", "60"))  # an upload may take GRACE + length / MIN_BPS seconds, then it is 408
MIN_BPS = float(os.environ.get("VE_UPLOAD_MIN_BPS", "1000000"))
CSP = ("default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; "
       "img-src 'self'; media-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'")


def load(p):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def feedback_lines():
    if not FEEDBACK.exists():
        return []
    out = []
    for ln in FEEDBACK.read_text().splitlines():
        try:
            x = json.loads(ln)
        except ValueError:
            continue
        if isinstance(x, dict):
            out.append(x)
    return out


def append(rows, screen=None):
    """Append rows to edit/feedback.jsonl in one write. Every screen but Clips passes its ID (rows gain `screen`)."""
    if screen:
        rows = [{**r, "screen": screen} for r in rows]
    with LOCK:
        FEEDBACK.parent.mkdir(parents=True, exist_ok=True)
        with FEEDBACK.open("a") as fh:
            fh.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def hidden(root, f):
    """A dot-prefixed name between root and f (.env, .name.part, .lock): never served."""
    return any(x.startswith(".") for x in f.relative_to(root).parts)


def inside(root, rel):
    """root/rel as a file, or None when it is not a file under root (.., absolute, symlink out, dot names)."""
    if not rel or rel.endswith("/"):
        return None
    f = (root / rel.lstrip("/")).resolve()
    return f if root in f.parents and f.is_file() and not hidden(root, f) else None


def stream_to(req, final, head=b""):
    """Write a raw upload (req.rfile, req.length; `head` = bytes the handler already read) to a hidden `.name.part` beside
    `final`, rename it to `final` only when every byte arrived, and delete the part on any failure (a dropped connection
    included). `final` must resolve inside the job or a FILE_ROOTS folder and must not be a symlink (ValueError -> 400).
    Refuses to replace an existing file. A part no live upload holds (flock) is a crash leftover and is replaced.
    Past GRACE + length / MIN_BPS seconds (VE_UPLOAD_GRACE_S, VE_UPLOAD_MIN_BPS) it raises TimeoutError: do_POST answers 408."""
    final = Path(final)
    parent = final.parent.resolve()
    if final.is_symlink() or final.name.startswith(".") or not any(r == parent or r in parent.parents for r in (JOB, *ROOTS)):
        raise ValueError("upload target is outside the job and the declared folders")
    final = parent / final.name
    part = parent / f".{final.name}.part"
    try:
        fh = part.open("xb")
    except FileExistsError:  # left by a crash, unless a live upload still holds its lock
        with part.open("rb") as old:
            try:
                fcntl.flock(old, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise FileExistsError(part.name) from None
        part.unlink()
        fh = part.open("xb")
    try:
        with fh:
            fcntl.flock(fh, fcntl.LOCK_EX)  # inside the try: a folder without lock support cleans up instead of leaving the part
            fh.write(head)
            left = req.length - len(head)
            deadline = time.monotonic() + GRACE + req.length / MIN_BPS
            while left > 0:
                b = req.rfile.read1(min(1 << 20, left))  # what has arrived, so a trickle is seen and timed
                if not b:
                    raise ConnectionError("upload ended early")
                fh.write(b)
                left -= len(b)
                if left and time.monotonic() > deadline:
                    raise TimeoutError("upload too slow")
        if final.exists():
            raise FileExistsError(final.name)
        part.rename(final)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return final


def data_root():
    """userenv.DATA (vlog-edit), imported only when a screen declares SERVE; None when vlog-edit is not beside the portal."""
    vlog = str(HERE.parents[1] / "vlog-edit" / "scripts")
    if vlog not in sys.path:
        sys.path.insert(0, vlog)
    try:
        return Path(importlib.import_module("userenv").DATA).resolve()
    except Exception:
        return None


def serve_pattern(pat, data):
    """The resolved folder of `<absolute folder strictly under DATA>/*/log/portal/home.jpg`, else None."""
    if not isinstance(pat, (str, Path)) or data is None:
        return None
    parts = Path(pat).parts
    if not Path(pat).is_absolute() or parts.count("*") != 1 or tuple(parts[parts.index("*") + 1:]) != SERVE_TAIL:
        return None
    folder = Path(*parts[:parts.index("*")])
    if any(x == ".." or x.startswith(".") or "*" in x for x in folder.parts[1:]):
        return None
    folder = folder.resolve()
    return folder if data in folder.parents and not hidden(data, folder) else None


def served(out):
    """out (a returned Path, unresolved) as the file to serve when it is <SERVE folder>/<job id>/log/portal/home.jpg: none of the
    last four names a symlink or `..`, the folder above them resolves to the pattern's, a regular file starting with JPEG magic."""
    parts = out.parts
    if not out.is_absolute() or ".." in parts or len(parts) < 5 or tuple(parts[-3:]) != SERVE_TAIL or not JOB_ID.fullmatch(parts[-4]):
        return None
    try:
        if any(stat.S_ISLNK(os.lstat(p).st_mode) for p in (out, out.parent, out.parents[1], out.parents[2])):
            return None
        if out.parents[3].resolve() not in SERVED:
            return None
        f = out.resolve()
        fd = os.open(f, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)  # a FIFO opens at once and fails S_ISREG
        try:
            ok = stat.S_ISREG(os.fstat(fd).st_mode) and os.read(fd, 3) == b"\xff\xd8\xff"
        finally:
            os.close(fd)
    except OSError:
        return None
    return f if ok else None


def register(folder):
    """Import every screens/*.py; merge ROUTES; refuse duplicate ids, routes and edit types, naming both files."""
    screens, routes, types, bad = [], {}, {}, []
    for p in sorted(folder.glob("*.py")):
        if p.name.startswith("_"):
            continue
        try:
            spec = importlib.util.spec_from_file_location(f"screens.{p.stem}", p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        except Exception as e:
            bad.append(f"{p.name}: does not load ({type(e).__name__}: {e})")
            continue
        sid = getattr(mod, "ID", None)
        if not isinstance(sid, str) or not re.fullmatch(r"[a-z]+", sid):
            bad.append(f"{p.name}: ID must be lowercase letters")
            continue
        for other in screens:
            if other.ID == sid:
                bad.append(f"screen id {sid!r} in both {other.__name__[8:]}.py and {p.name}")
        for key in getattr(mod, "ROUTES", {}):
            own = key[1] == f"/api/{sid}" or key[1].startswith(f"/api/{sid}/") or key[1] in LEGACY.get(sid, ())
            if not own:
                bad.append(f"route {key[0]} {key[1]} in {p.name} is not under /api/{sid}")
            if key in routes:
                bad.append(f"route {key[0]} {key[1]} in both {routes[key][0]} and {p.name}")
            routes[key] = (p.name, mod.ROUTES[key])
            if getattr(mod.ROUTES[key], "raw", False):
                mb = getattr(mod.ROUTES[key], "max_bytes", None)
                if key[0] != "POST" or not isinstance(mb, int) or isinstance(mb, bool) or mb <= 0:
                    bad.append(f"route {key[0]} {key[1]} in {p.name}: a raw route is a POST with an int max_bytes")
        for r in getattr(mod, "FILE_ROOTS", ()):
            rp = Path(r)
            rr = rp.resolve()
            if not rp.is_absolute() or CONFIG not in rr.parents or hidden(CONFIG, rr):
                bad.append(f"FILE_ROOTS {r} in {p.name} must be an absolute folder strictly under {CONFIG}, with no dot-named folder")
            else:
                ROOTS.append(rr)
        pats = getattr(mod, "SERVE", ())
        if not isinstance(pats, (tuple, list)):
            bad.append(f"SERVE in {p.name} must be a tuple of patterns")
            pats = ()
        for pat in pats:
            if not DATA:
                DATA.append(data_root())
            data = DATA[0]
            sp = serve_pattern(pat, data)
            if sp is None:
                why = "DATA is unknown (vlog-edit's userenv.py is not beside the portal)" if data is None else \
                    f"must be <an absolute folder strictly under {data}, no dot-named or .. folder>/*/log/portal/home.jpg"
                bad.append(f"SERVE {pat} in {p.name}: {why}")
            else:
                SERVED.append(sp)
        for t in getattr(mod, "TYPES", ()):
            if t in types:
                bad.append(f"edit type {t!r} in both {types[t]} and {p.name}")
            types[t] = p.name
        screens.append(mod)
    if bad:
        sys.exit("portal: screens refused\n  " + "\n  ".join(bad))
    return screens, {k: fn for k, (_, fn) in routes.items()}


def screen_list():
    out = []
    for m in SCREENS:
        try:
            st = m.state() if hasattr(m, "state") else None
        except Exception:
            st = None
        out.append({"id": m.ID, "title": getattr(m, "TITLE", m.ID), "state": st if st in STATES else None})
    return out


def route(method, path):
    if (method, path) in ROUTES:
        return ROUTES[(method, path)], ""
    best = max((p for m, p in ROUTES if m == method and p.endswith("/") and path.startswith(p)), key=len, default=None)
    return (ROUTES[(method, best)], path[len(best):]) if best else (None, "")


class H(BaseHTTPRequestHandler):
    timeout = float(os.environ.get("VE_SOCKET_TIMEOUT_S", "120"))  # per socket read/write: a stalled upload or reader times out
    headers_sent = False
    def log_message(self, *a):
        pass

    def authed(self):
        q = parse_qs(urlparse(self.path).query)
        return secrets.compare_digest(q.get("t", [""])[0].encode(), TOKEN.encode())

    def end_headers(self):
        super().end_headers()
        self.headers_sent = True

    def send(self, code, body=b"", ctype="text/plain; charset=utf-8", extra=None):
        self.head(code, len(body), ctype, extra)
        if self.command != "HEAD":
            self.wfile.write(body)

    def head(self, code, length, ctype="text/plain; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        extra = {"Cache-Control": "no-store", **(extra or {})}
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", CSP)
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()

    def json(self, code, obj):
        self.send(code, json.dumps(obj).encode(), "application/json")

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        self.headers_sent = False
        try:
            self.get()
        except Exception:
            self.fail()

    def do_POST(self):
        self.headers_sent = self.raw = False
        try:
            self.post()
        except (TimeoutError, socket.timeout):  # on a raw route: the upload deadline, or H.timeout of silence
            self.fail(408, {"error": "That upload took too long. Try again."}) if self.raw else self.fail()
        except Exception:
            self.fail()

    def fail(self, code=400, obj=None):
        """An error answer, never written once headers went out (the stream is the body then): the connection just closes."""
        self.close_connection = True
        if self.headers_sent:
            return
        try:
            self.json(code, obj) if obj else self.send(code, b"bad request")
        except Exception:
            pass

    def answer(self, out):
        """A screen handler returns (code, obj) for JSON, a Path to serve (inside the job, a FILE_ROOTS folder, or a SERVE
        pattern), or None for 404."""
        if isinstance(out, Path):
            f = out.resolve()
            root = next((r for r in (JOB, *ROOTS) if r in f.parents), None)
            ok = root is not None and f.is_file() and not hidden(root, f)
            f = f if ok else served(out) if SERVED else None
            return self.file(f) if f else self.send(404, b"not found")
        if out is None:
            return self.send(404, b"not found")
        return self.json(*out)

    def req(self, path, rest, body=None, **raw):
        return SimpleNamespace(path=path, rest=rest, query=parse_qs(urlparse(self.path).query), body=body, headers=self.headers, **raw)

    def get(self):
        if not self.authed():
            return self.send(403, b"Forbidden: open the link Claude gave you.")
        path = unquote(urlparse(self.path).path)
        if path == "/":
            page = (WEB / "index.html").read_text().replace("__T__", TOKEN)
            return self.send(200, page.encode(), "text/html; charset=utf-8")
        if path == "/api/status":
            return self.json(200, {"unsaved": UNSAVED["n"]})
        if path == "/api/screens":
            return self.json(200, {"screens": screen_list()})
        if path.startswith("/web/"):
            f = inside(WEB, path[5:])
            return self.file(f, inline=True) if f else self.send(404, b"not found")
        if path.startswith("/job/"):
            f = inside(JOB, path[5:])
            return self.file(f) if f else self.send(404, b"not found")
        fn, rest = route("GET", path)
        return self.answer(fn(self.req(path, rest))) if fn else self.send(404, b"not found")

    def file(self, f, inline=False):
        size = f.stat().st_size
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if f.suffix == ".js":
            ctype = "text/javascript; charset=utf-8"
        rng = self.headers.get("Range")
        start, end, code = 0, size - 1, 200
        if rng:
            m = re.fullmatch(r"bytes=(\d{0,18})-(\d{0,18})", rng.split(",")[0].strip())
            if not m or not (m[1] or m[2]):
                return self.send(416, extra={"Content-Range": f"bytes */{size}"})
            if m[1]:
                start, end = int(m[1]), min(int(m[2]), size - 1) if m[2] else size - 1
            else:
                start = max(0, size - int(m[2]))
            if start >= size or start > end:
                return self.send(416, extra={"Content-Range": f"bytes */{size}"})
            code = 206
        extra = {"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=600"}
        if not inline and not ctype.startswith(INLINE):
            extra["Content-Disposition"] = "attachment; filename*=UTF-8''" + quote(f.name)
        if code == 206:
            extra["Content-Range"] = f"bytes {start}-{end}/{size}"
        with f.open("rb") as fh:
            fh.seek(start)
            left = end - start + 1
            self.head(code, left, ctype, extra)
            if self.command == "HEAD":
                return
            try:
                while left > 0 and (b := fh.read(min(1 << 20, left))):  # 1 MB at a time, never the whole file in RAM
                    self.wfile.write(b)
                    left -= len(b)
            except OSError:  # the reader left (BrokenPipe, ConnectionReset) or stopped reading (TimeoutError after H.timeout)
                left = -1
            if left:  # also a file that shrank under us: the body is short, so the socket is not reused
                self.close_connection = True

    def post(self):
        if not self.authed():
            return self.send(403, b"Forbidden")
        path = unquote(urlparse(self.path).path)
        fn, rest = route("POST", path)
        if path != "/unsaved" and not fn:
            return self.send(404, b"not found")
        self.raw = getattr(fn, "raw", False)
        if self.raw:  # an upload: no JSON, no 1 MB cap; the route's own max_bytes, checked before any byte is read
            n = self.headers.get("Content-Length")
            if n is None:
                return self.json(411, {"error": "length required"})
            if not re.fullmatch(r"[0-9]{1,15}", n.strip()):
                return self.json(400, {"error": "bad length"})
            if int(n) > fn.max_bytes:
                return self.json(413, {"error": "too large"})
            return self.answer(fn(self.req(path, rest, rfile=self.rfile, length=int(n))))
        try:
            n = int(self.headers.get("Content-Length", 0))
            if n > 1_000_000:
                return self.json(400, {"error": "too large"})
            body = json.loads(self.rfile.read(n))
        except ValueError:
            return self.json(400, {"error": "bad json"})
        if path == "/unsaved":
            n = body.get("unsaved") if isinstance(body, dict) else None
            if not isinstance(n, int) or isinstance(n, bool) or not 0 <= n <= 100000:
                return self.json(400, {"error": "bad count"})
            UNSAVED["n"] = n
            return self.json(200, {"unsaved": n})
        self.answer(fn(self.req(path, rest, body)))


if __name__ == "__main__":
    SCREENS, ROUTES = register(HERE / "screens")
    ThreadingHTTPServer.request_queue_size = 64  # a page of 40 cards asks for 80 frames at once
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    URLFILE.write_text(f"http://127.0.0.1:{srv.server_address[1]}/?t={TOKEN}\n")
    srv.serve_forever()
