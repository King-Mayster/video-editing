"""Index CapCut's cached library audio (music + sound effects) -> ~/.cache/vlog-edit/capcut-library.json.
READ-ONLY on everything CapCut owns: names and ids come from the creator's plain drafts (materials.audios of type
music/sound), files from the cache folder, matched by basename. Cached files no draft references are listed
with name null (CapCut keeps no other metadata). Encrypted drafts are skipped. Re-run before each assemble.

  capcut_library.py [--drafts <dir-of-draft-json> ...]
"""
import argparse
import json
import pathlib
import subprocess

CAPCUT = pathlib.Path.home() / "Movies/CapCut/User Data"
CACHE = CAPCUT / "Cache/music"
STORE = CAPCUT / "Projects/com.lveditor.draft"
OUT = pathlib.Path.home() / ".cache/vlog-edit/capcut-library.json"


def draft_files(extra):
    for d in sorted(STORE.glob("*/")):
        for n in ("draft_info.json", "draft_content.json"):
            if (d / n).exists():
                yield d.name, d / n
                break
    for x in extra:
        for f in sorted(pathlib.Path(x).glob("*.json")):
            yield f.stem, f


def probe(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                       capture_output=True, text=True)
    try:
        return round(float(r.stdout.strip()), 3)
    except ValueError:
        return None


def build(extra_drafts=()):
    cached = {p.name: p for p in CACHE.glob("*.mp3")}
    items, skipped = {}, []
    for draft, f in draft_files(extra_drafts):
        try:
            d = json.loads(f.read_text())
        except (json.JSONDecodeError, UnicodeDecodeError):
            skipped.append(draft)
            continue
        for m in d.get("materials", {}).get("audios", []):
            if m.get("type") not in ("music", "sound"):
                continue
            base = pathlib.Path(m.get("path", "")).name
            key = m.get("music_id") or m.get("effect_id") or base
            it = items.setdefault(key, {
                "name": m.get("name"), "type": m["type"], "music_id": m.get("music_id") or None,
                "effect_id": m.get("effect_id") or None, "resource_id": m.get("resource_id") or None,
                "category": m.get("category_name") or None,
                "cache_path": str(cached[base]) if base in cached else None,
                "duration_s": round(m.get("duration", 0) / 1e6, 3) or None, "used_in": []})
            if draft not in it["used_in"]:
                it["used_in"].append(draft)
    referenced = {pathlib.Path(i["cache_path"]).name for i in items.values() if i["cache_path"]}
    for name, p in sorted(cached.items()):
        if name not in referenced:
            items[name] = {"name": None, "type": "unknown", "music_id": None, "effect_id": None, "resource_id": None,
                           "category": None, "cache_path": str(p), "duration_s": None, "used_in": []}
    for it in items.values():
        if it["cache_path"]:
            it["duration_s"] = probe(it["cache_path"]) or it["duration_s"]
    lib = sorted(items.values(), key=lambda i: (i["type"], -len(i["used_in"]), i["name"] or ""))
    doc = {"cache_dir": str(CACHE), "skipped_encrypted": skipped, "items": lib}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, indent=1))
    n = lambda t, c=False: sum(1 for i in lib if i["type"] == t and (not c or i["cache_path"]))
    print(f"capcut-library: music {n('music')} ({n('music', True)} cached), sound {n('sound')} "
          f"({n('sound', True)} cached), unnamed cached {n('unknown')}, encrypted drafts skipped {len(skipped)} -> {OUT}")
    return doc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--drafts", nargs="*", default=[], help="extra folders of draft JSON copies")
    build(ap.parse_args().drafts)


if __name__ == "__main__":
    main()
