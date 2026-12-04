"""Stream one upload into a folder the server chose: name made safe, cap and disk floor checked on the header, first bytes
checked for images, fonts and PDFs, then core.stream_to (hidden `.name.part`, renamed only when every byte arrived)."""
import os
import re
import shutil
import unicodedata
from pathlib import Path

import portal_server as core

CHUNK = 1 << 20
MB = 1_000_000
MAGIC = {
    ".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",),
    ".ttf": (b"\x00\x01\x00\x00", b"true"), ".otf": (b"OTTO",), ".pdf": (b"%PDF-",),
}
WRONG = {"image": "Images must be PNG or JPG.", "font": "Fonts must be TTF or OTF.", "video": "That pocket takes video clips (MOV, MP4, M4V).",
         "audio": "That pocket takes audio (MP3, M4A, WAV).", "doc": "Docs must be PDF, TXT or MD."}


def floor_gb():
    try:
        return float(os.environ.get("VE_MIN_FREE_GB", "15"))  # ingest.py --min-free-gb default
    except ValueError:
        return 15.0


def safe_name(name):
    """A plain file name: no folders, no control characters, no leading dot, at most 120 characters (extension kept)."""
    n = unicodedata.normalize("NFC", str(name or "")).replace("\\", "/").split("/")[-1]
    n = re.sub(r"[\x00-\x1f\x7f:]", "", n).strip().lstrip(".").strip()
    stem, ext = os.path.splitext(n)
    return (stem[: 120 - len(ext)] + ext) if stem else ""


def claim(folder, name):
    """The first free name: 'clip.mov', 'clip (2).mov', ... (neither the file nor its part exists)."""
    stem, ext = os.path.splitext(name)
    for i in range(1, 1000):
        n = name if i == 1 else f"{stem} ({i}){ext}"
        if not (folder / n).exists() and not (folder / f".{n}.part").exists():
            return folder / n
    raise OSError("no free name")


def receive(req, folder, name, cap, kind):
    """(code, obj). folder is decided by the caller from the pocket and the extension, never by the page."""
    name = safe_name(name)
    if not name:
        return 400, {"error": "That file has no name."}
    if req.length == 0:
        return 400, {"error": "That file is empty."}
    if req.length > cap:
        return 413, {"error": f"That file is over {cap // MB} MB."}
    probe = folder
    while not probe.exists():
        probe = probe.parent
    if shutil.disk_usage(probe).free - req.length < floor_gb() * 1e9:
        return 507, {"error": "Your Mac is nearly full. Free some space, then try again."}
    head = req.rfile.read(min(req.length, 16))
    want = MAGIC.get(Path(name).suffix.lower())
    if want and not head.startswith(want):
        return 415, {"error": WRONG[kind]}
    folder.mkdir(parents=True, exist_ok=True)
    try:
        final = core.stream_to(req, claim(folder, name), head)
    except FileExistsError:
        return 409, {"error": "Another file with that name arrived at the same time. Try again."}
    return 200, {"file": final.name, "size": req.length}


def files(folder, exts=None):
    """Finished files and in-flight uploads (hidden `.name.part`) in one folder."""
    if not folder.is_dir():
        return []
    out = []
    for p in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
        try:  # an upload can finish (part renamed) or a file vanish between the listing and the stat: skip it
            if p.name.startswith(".") and p.name.endswith(".part"):
                out.append({"name": p.name[1:-5], "state": "copying", "size": p.stat().st_size})
            elif p.is_file() and not p.name.startswith(".") and (exts is None or p.suffix.lower() in exts):
                out.append({"name": p.name, "state": "ready", "size": p.stat().st_size})
        except FileNotFoundError:
            continue
    return out
