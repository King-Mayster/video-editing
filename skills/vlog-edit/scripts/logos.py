"""Logo sourcing for the talk route: edit/inserts.json logo inserts ({"kind": "logo", "brand": "CapCut", "word", ...}) ->
a transparent PNG frozen into the job with provenance. Deterministic; the plan only names the brand.

  logos.py <job-dir> [--inserts edit/inserts.json]

Source: Wikimedia Commons (full-colour SVGs rendered server-side to PNG, no key; licence + trademark flags in its
metadata). Evaluated 2026-10-02: Simple Icons is CC0 and offline but monochrome and has no CapCut (removed); the creator's stickers are
full colour (LinkedIn app icon, Claude wordmark, Nocturne badge). Brandfetch / logo.dev need a key; favicons are <= 180 px.
Per brand:
  1. search Commons files (namespace 6) for '<brand> logo' and '<brand> icon' (cached by query in ~/.cache/video-editor/logos/);
     candidates = .svg titles whose name contains the brand (letters/digits only, case-insensitive) and logo|icon|symbol|wordmark;
     icon/symbol before logo, then Commons' order. The plan may pin one with "commons_file": "File:...svg".
  2. each candidate rendered at 1024 px wide (PNG, alpha), cached by title; its licence must be free (public domain / CC* /
     GFDL), else skipped.
  3. contrast pick: the first candidate whose opaque pixels reach WCAG >= 1.5:1 against the take's frame at the sticker box
     (style inserts.logo) at the anchor word; else the best one, flagged. (Commons' CapCut icon is a white tile: it vanishes
     on a white wall, the dark wordmark does not.)
  4. trim to the opaque bbox -> input/logos/<slug>.png; provenance.json[slug] = brand, file, page url, licence, artist,
     restrictions (trademark), fetched_at, sha256, contrast, candidates tried.
No candidate -> exit 1 with the search hits listed (never invents a logo). Re-runs are cache hits (prints its HTTP count).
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

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render
import stylecfg
import userenv

CACHE = userenv.CACHE / "logos"
UA = {"User-Agent": userenv.env("VIDEO_EDITOR_UA") or f"{userenv.APP}-logos/1.0"}
# Wikimedia asks for a descriptive UA with a contact; set VIDEO_EDITOR_UA (env or <config>/.env) to add one.
# The default carries no personal data.
API = "https://commons.wikimedia.org/w/api.php?"
FREE = re.compile(r"public domain|^pd|cc[- ]?by|cc0|cc-zero|gfdl|copyrighted free use", re.I)
HTTP = [0]


def slug(b):
    return re.sub(r"[^a-z0-9]+", "-", b.lower()).strip("-")


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def get(url):
    HTTP[0] += 1
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        return r.read()


def cached_json(name, url):
    p = CACHE / f"{name}.json"
    if p.is_file():
        return json.loads(p.read_text())
    d = json.loads(get(url))
    CACHE.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, indent=1))
    return d


def search(brand):
    hits = []
    for q in (f"{brand} logo", f"{brand} icon"):
        d = cached_json(f"search-{hashlib.sha1(q.encode()).hexdigest()[:16]}", API + urllib.parse.urlencode(
            {"action": "query", "list": "search", "srnamespace": 6, "srlimit": 20, "format": "json", "srsearch": q}))
        hits += [x["title"] for x in d.get("query", {}).get("search", []) if x["title"] not in hits]
    nb = norm(brand)
    c = [t for t in hits if t.lower().endswith(".svg") and nb in norm(t) and re.search(r"logo|icon|symbol|wordmark", t, re.I)]
    return sorted(c, key=lambda t: 0 if re.search(r"icon|symbol", t, re.I) else 1), hits


def info(title):
    d = cached_json(f"info-{hashlib.sha1(title.encode()).hexdigest()[:16]}", API + urllib.parse.urlencode(
        {"action": "query", "format": "json", "prop": "imageinfo", "iiprop": "url|extmetadata|size", "iiurlwidth": 1024, "titles": title}))
    page = next(iter(d["query"]["pages"].values()))
    if "imageinfo" not in page:
        return None
    ii, m = page["imageinfo"][0], page["imageinfo"][0].get("extmetadata", {})
    strip = lambda v: re.sub(r"<[^>]+>", "", v or "").strip()  # noqa: E731
    return {"file": title, "page_url": ii.get("descriptionurl"), "png_url": ii.get("thumburl"),
            "licence": strip(m.get("LicenseShortName", {}).get("value")), "artist": strip(m.get("Artist", {}).get("value"))[:200],
            "restrictions": strip(m.get("Restrictions", {}).get("value"))}


def png(meta):
    p = CACHE / f"png-{hashlib.sha1(meta['file'].encode()).hexdigest()[:16]}.png"
    if not p.is_file():
        p.write_bytes(get(meta["png_url"].split("?")[0]))
    im = Image.open(p).convert("RGBA")
    bb = im.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
    return im.crop(bb) if bb else im


def lum(rgb):
    c = rgb / 255
    c = np.where(c <= 0.03928, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * c[..., 0] + 0.7152 * c[..., 1] + 0.0722 * c[..., 2]


def box(L, im):
    """Sticker placement (style inserts.logo): fit inside box_px, centred at centre_px. Returns (left, top, w, h)."""
    bw, bh = L["box_px"]
    k = min(bw / im.width, bh / im.height)
    w, h = round(im.width * k), round(im.height * k)
    return round(L["centre_px"][0] - w / 2), round(L["centre_px"][1] - h / 2), w, h


def wall(job, take_src, t, lut_dir):
    """The take's frame at source time t, through render's source-colour chain (HLG LUT etc.), as canvas-size RGB."""
    W, H = render.W, render.H
    chain, _ = render.source_colour({"clip": Path(take_src).stem, "src": take_src}, Path(take_src), lut_dir)
    vf = ",".join(chain + [f"scale={W}:{H}:force_original_aspect_ratio=increase:out_range=tv:out_color_matrix=bt709", f"crop={W}:{H}",
                           "format=rgb24"])
    b = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", take_src, "-frames:v", "1", "-vf", vf, "-f", "rawvideo", "-"],
                       capture_output=True).stdout
    return np.frombuffer(b, np.uint8).reshape(H, W, 3).astype(float)


def contrast(im, bg, L):
    x, y, w, h = box(L, im)
    a = np.asarray(im.resize((w, h), Image.LANCZOS), float)
    op = a[..., 3] > 200
    region = bg[max(0, y):y + h, max(0, x):x + w]
    lb = np.median(lum(region.reshape(-1, 3)))
    lf = np.median(lum(a[..., :3][op]))
    return max((lf + 0.05) / (lb + 0.05), (lb + 0.05) / (lf + 0.05))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("job", type=Path)
    ap.add_argument("--inserts", type=Path)
    a = ap.parse_args()
    job = a.job.resolve()
    plan = json.loads((a.inserts or job / "edit/inserts.json").read_text())
    style = stylecfg.load(userenv.TALK_STYLE, job, fmt=stylecfg.format_of(job))  # base (+ layout) + user layer + per-job placement
    L = style["inserts"]["logo"]
    render.W, render.H = style["canvas"]["frame"]
    manifest = {c["clip"]: c for c in json.loads((job / "input/manifest.json").read_text())["clips"]}
    take = plan.get("take") or next(iter(manifest))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from assemble_short import vo_words
    ws = vo_words(job / "transcript" / f"{take}.json")
    ld = job / "input/logos"
    ld.mkdir(parents=True, exist_ok=True)
    pp = ld / "provenance.json"
    prov = json.loads(pp.read_text()) if pp.is_file() else {}
    lut = job / "work"
    lut.mkdir(exist_ok=True)
    if style.get("colour", {}).get("hlg_fit"):
        render.load_hlg_fits(job)
    done = set()
    for n, x in enumerate(plan.get("inserts", [])):
        if x.get("kind") != "logo":
            continue
        brand = str(x.get("brand", "")).strip()
        if not brand:
            sys.exit(f"insert {n} (logo): brand missing")
        w = x.get("word")
        if not isinstance(w, int) or not 0 <= w < len(ws):
            sys.exit(f"insert {n} (logo): word {w!r} out of range")
        sg = slug(brand)
        key = (sg, x.get("commons_file"))
        if key in done:
            continue
        done.add(key)
        if x.get("commons_file"):
            cands, hits = [x["commons_file"]], [x["commons_file"]]
        else:
            cands, hits = search(brand)
        bg = wall(job, manifest[take]["src"], ws[w]["start"], lut)
        tried, best = [], None
        for t in cands[:6]:
            m = info(t)
            if m is None or not m["png_url"]:
                tried.append({"file": t, "skipped": "no such file / no render"})
                continue
            if not FREE.search(m["licence"] or ""):
                tried.append({"file": t, "skipped": f"licence '{m['licence']}' not free"})
                continue
            im = png(m)
            c = contrast(im, bg, L)
            tried.append({"file": t, "contrast_vs_wall": round(float(c), 2)})
            if best is None or c > best[2]:
                best = (m, im, c)
            if c >= L["min_contrast"]:
                best = (m, im, c)
                break
        if best is None:
            sys.exit(f"insert {n} (logo): no free Commons logo resolves for brand {brand!r}. Search hits: {hits[:10]}. "
                     f"Pin one with \"commons_file\", or put a PNG with provenance in input/logos/ by hand; never invented")
        m, im, c = best
        out = ld / f"{sg}.png"
        im.save(out)
        prov[sg] = {"brand": brand, "provider": "wikimedia-commons", **{k: m[k] for k in ("file", "page_url", "licence", "artist", "restrictions")},
                    "png_source": m["png_url"].split("?")[0], "size": [im.width, im.height], "contrast_vs_wall": round(float(c), 2),
                    "low_contrast": bool(c < L["min_contrast"]), "candidates_tried": tried,
                    "fetched_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                    "sha256": hashlib.sha256(out.read_bytes()).hexdigest(), "file_in_job": str(out.relative_to(job)),
                    "note": "trademark of its owner; used as an editorial reference sticker (client practice, 2026-10-02)"}
        print(f"logo {sg}: {m['file']} ({m['licence']}; {m['restrictions'] or 'no restrictions listed'}) contrast {c:.2f}:1"
              + ("  LOW CONTRAST (best available)" if c < L["min_contrast"] else ""))
    pp.write_text(json.dumps(dict(sorted(prov.items())), indent=1, ensure_ascii=False))
    print(f"http calls: {HTTP[0]}")


if __name__ == "__main__":
    main()
