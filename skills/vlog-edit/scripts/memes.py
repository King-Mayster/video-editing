"""Meme sourcing for the talk route: edit/inserts.json meme queries -> Giphy candidates -> a candidate sheet
for the vision pick (prompts/meme-pick.v1.md) -> the picked clip frozen into the job with provenance.

  memes.py <job-dir> [--inserts edit/inserts.json]

Per meme insert (kind "meme", with "query" and "intent"):
  1. search: Giphy /v1/gifs/search (rating pg-13, limit 50), cached by query in ~/.cache/video-editor/memes/giphy/.
  2. filter: results whose original rendition has a short side < 400 px are dropped (a live test returned a 176x132 rank 1),
     and so are near-static renditions (median frame-to-frame luma change YDIF < 0.5 on download: a still saved as mp4,
     review F2 2026-10-02); the first 8 survivors are the candidates, ranks 0-7 in Giphy's order.
  3. cache each candidate mp4 + a json sidecar (id, page/source url, username, title, size) by Giphy id.
  4. sheet: log/memes/<slug>.jpg, the 8 candidates labelled by rank (the meme-pick prompt reads it).
  5. freeze, only when the insert has "pick": the candidate looped to >= style inserts.run_s max (whole loops, h264, silent)
     -> input/memes/<slug>.mp4, and input/memes/provenance.json[<slug>] (query, intent, rank, ids, urls, sha256, licence).
Inserts without "pick" are listed and the exit code is 3: run the meme-pick prompt over their sheets, write "pick", re-run.
Re-runs are cache hits (the run prints its HTTP call count). The key is GIPHY_API_KEY (env, else
~/.config/video-editor/.env); it is never printed, logged or written to the cache.
"""

import argparse
import datetime
import hashlib
import json
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stylecfg  # noqa: E402
import userenv  # noqa: E402

CACHE = userenv.CACHE / "memes/giphy"
ENV = userenv.ENV_FILE
MIN_SIDE = 400
MIN_YDIF = 0.5  # median signalstats YDIF (0-255 luma); a still-as-mp4 measures ~0, real reaction clips >= 0.95 (2026-10-02 cache)
N_CAND = 8
LICENCE = "client-practice, 2026-10-02 (Giphy content, no clearance)"
HTTP = [0]


def slug(q):
    return re.sub(r"[^a-z0-9]+", "-", q.lower()).strip("-")[:48]


def key():
    return userenv.env("GIPHY_API_KEY")


def get(url):
    HTTP[0] += 1
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "video-editor/memes"}), timeout=30) as r:
        return r.read()


def search(q):
    p = CACHE / f"search-{hashlib.sha1(q.encode()).hexdigest()[:16]}.json"
    if p.is_file():
        return json.loads(p.read_text())
    k = key()
    if not k:
        sys.exit(f"no cached search for {q!r} and no GIPHY_API_KEY (env or {ENV})")
    url = "https://api.giphy.com/v1/gifs/search?" + urllib.parse.urlencode({"api_key": k, "q": q, "limit": 50, "rating": "pg-13", "lang": "en"})
    try:
        d = json.loads(get(url))
    except Exception as e:  # the URL carries the key: never echo it
        sys.exit(f"Giphy search failed for {q!r}: {type(e).__name__}")
    res = [{"id": g["id"], "page_url": g.get("url"), "source_url": g.get("source_post_url") or g.get("source"),
            "username": g.get("username"), "title": g.get("title"), "rating": g.get("rating"),
            "mp4": g["images"]["original"].get("mp4"), "width": int(g["images"]["original"].get("width") or 0),
            "height": int(g["images"]["original"].get("height") or 0)} for g in d.get("data", [])]
    out = {"query": q, "fetched_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), "results": res}
    CACHE.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, indent=1))
    return out


def motion(mp4):
    """Median frame-to-frame luma change (signalstats YDIF), cached in the clip's sidecar. Median, not mean: giphy
    IYjcAIri8C7f8LvLor is one still with a few loop-seam jumps (mean 0.62, median 0.005)."""
    side = mp4.with_suffix(".json")
    meta = json.loads(side.read_text()) if side.is_file() else {}
    if "ydif" not in meta:
        r = subprocess.run(["ffmpeg", "-v", "info", "-nostats", "-i", str(mp4), "-vf", "signalstats,metadata=print:key=lavfi.signalstats.YDIF",
                            "-f", "null", "-"], capture_output=True, text=True)
        v = [float(x) for x in re.findall(r"YDIF=([\d.]+)", r.stdout + r.stderr)[1:]]
        meta["ydif"] = round(sorted(v)[len(v) // 2], 3) if v else 0.0
        side.write_text(json.dumps(meta, indent=1))
    return meta["ydif"]


def candidates(q):
    s = search(q)
    c = []
    for r in s["results"]:
        if len(c) == N_CAND:
            break
        if not r["mp4"] or min(r["width"], r["height"]) < MIN_SIDE:
            continue
        mp4 = CACHE / f"{r['id']}.mp4"
        if not mp4.is_file():
            mp4.write_bytes(get(r["mp4"]))
            (CACHE / f"{r['id']}.json").write_text(json.dumps(r | {"query": q, "fetched_at": s["fetched_at"]}, indent=1))
        if motion(mp4) < MIN_YDIF:
            continue
        c.append(r)
    return c, s


def dur(p):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                                capture_output=True, text=True, check=True).stdout)


def sheet(c, out, q):
    tiles = []
    for k, r in enumerate(c):
        mp4 = CACHE / f"{r['id']}.mp4"
        b = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{dur(mp4) / 2:.2f}", "-i", str(mp4), "-frames:v", "1", "-vf",
                            "scale=360:360:force_original_aspect_ratio=decrease,pad=360:360:(ow-iw)/2:(oh-ih)/2",
                            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
        im = Image.frombytes("RGB", (360, 360), b).resize((360, 360))
        d = ImageDraw.Draw(im)
        d.rectangle((0, 0, 360, 34), fill=(0, 0, 0))
        d.text((6, 3), f"rank {k}  {r['width']}x{r['height']}", fill="white")
        d.text((6, 18), (r.get("title") or "")[:52], fill="white")
        tiles.append(im)
    sh = Image.new("RGB", (360 * 4, 360 * ((len(tiles) + 3) // 4) + 30), (20, 20, 20))
    ImageDraw.Draw(sh).text((6, 8), f"query: {q}", fill="white")
    for k, im in enumerate(tiles):
        sh.paste(im, ((k % 4) * 360, 30 + (k // 4) * 360))
    out.parent.mkdir(parents=True, exist_ok=True)
    sh.save(out, quality=85)


def freeze(r, out, min_s):
    src = CACHE / f"{r['id']}.mp4"
    loops = max(1, -(-min_s // dur(src)))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-stream_loop", str(int(loops) - 1), "-i", str(src), "-an", "-c:v", "libx264",
                    "-crf", "16", "-preset", "medium", "-pix_fmt", "yuv420p", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
                    "-r", "30", "-map_metadata", "-1", "-fflags", "+bitexact", str(out)], check=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("job", type=Path)
    ap.add_argument("--inserts", type=Path)
    a = ap.parse_args()
    job = a.job.resolve()
    ins = json.loads((a.inserts or job / "edit/inserts.json").read_text())
    style = stylecfg.load(userenv.TALK_STYLE)
    min_s = style["inserts"]["run_s"][1]
    md = job / "input/memes"
    md.mkdir(parents=True, exist_ok=True)
    prov_p = md / "provenance.json"
    prov = json.loads(prov_p.read_text()) if prov_p.is_file() else {}
    need = []
    for i, x in enumerate(ins.get("inserts", [])):
        if x.get("kind") != "meme":
            continue
        q = x.get("query")
        if not q:
            sys.exit(f"insert {i} (meme): no query")
        sg = slug(q)
        c, s = candidates(q)
        if not c:
            sys.exit(f"insert {i}: no Giphy result for {q!r} with a short side >= {MIN_SIDE}px; rewrite the query")
        sp = job / "log/memes" / f"{sg}.jpg"
        sheet(c, sp, q)
        pick = x.get("pick")
        if pick is None:
            need.append(f"insert {i} word {x.get('word')}: '{q}' ({x.get('intent', '')}) -> sheet {sp}")
            continue
        if not isinstance(pick, int) or not 0 <= pick < len(c):
            sys.exit(f"insert {i}: pick {pick!r} not a rank on the sheet (0..{len(c) - 1})")
        r = c[pick]
        out = md / f"{sg}.mp4"
        old = prov.get(sg, {})
        if not (out.is_file() and old.get("giphy_id") == r["id"] and old.get("sha256") == hashlib.sha256(out.read_bytes()).hexdigest()):
            freeze(r, out, min_s)
        prov[sg] = {"slug": sg, "provider": "giphy", "giphy_id": r["id"], "page_url": r["page_url"], "source_url": r["source_url"],
                    "username": r["username"], "title": r["title"], "query": q, "intent": x.get("intent"), "rank": pick,
                    "pick_by": x.get("pick_by", "inserts.json"), "width": r["width"], "height": r["height"],
                    "fetched_at": s["fetched_at"], "sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
                    "file": str(out.relative_to(job)), "sheet": str(sp.relative_to(job)), "licence": LICENCE}
        print(f"frozen {sg}: rank {pick} giphy {r['id']} {r['width']}x{r['height']} ({dur(out):.1f}s)")
    prov_p.write_text(json.dumps(dict(sorted(prov.items())), indent=1, ensure_ascii=False))
    print(f"http calls: {HTTP[0]}")
    if need:
        print("NEEDS MEME-PICK (prompts/meme-pick.v1.md over each sheet, then write \"pick\" into inserts.json):")
        print("\n".join(need))
        sys.exit(3)


if __name__ == "__main__":
    main()
