"""Synthetic talk-route job: no real footage, nothing redistributable-in-question. Everything is generated on this Mac.

  make_fixture.py <job-dir>              # media: `say` take over a lavfi 1080x1920 picture, lavfi 16:9 b-roll + hand tags,
                                         # a lavfi still, a lavfi "meme" (provenance: synthetic), a drawn logo PNG
                                         # (provenance: synthetic CC0), synthetic SFX in input/sfx, manifest, audio wavs
  make_fixture.py <job-dir> --resolve    # inserts.template.json -> edit/inserts.json, '@word' / '@word#n' anchors resolved
                                         # against transcript/take.json (run transcribe.sh in between)
  make_fixture.py <job-dir> --no-sfx     # media without input/sfx: the user's own sounds (assets.lock / config dir) are used

Idempotent: existing files are kept. Exit 1 with the anchor's name when a template word is not in the transcript.
"""

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))


def phrase():
    import stylecfg
    import userenv
    return stylecfg.load(userenv.TALK_STYLE)["series_phrase"]
SR = 48000


def ff(*a):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)


def dur(p):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                                capture_output=True, text=True, check=True).stdout)


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def wav(p, x):
    import wave
    y = (np.clip(x, -1, 1) * 32767).astype("<i2")
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(y.tobytes())


def sfx(d):
    """Stand-in sounds with the measured shapes of style audio.event_sfx / sfx_typing / sfx_reactions (not his sounds)."""
    rng = np.random.default_rng(7)
    t = lambda s: np.arange(int(s * SR)) / SR

    def click(n=480):
        return rng.standard_normal(n) * np.exp(-np.arange(n) / 60)

    x = np.zeros(int(0.3 * SR))
    for at in (0.0, 0.119):
        i = int(at * SR)
        x[i:i + 480] += click()
    out = {"pop-click": 0.8 * x}
    n = rng.standard_normal(int(0.7 * SR))
    out["paper-ruffle"] = 0.5 * np.convolve(n, [1, -0.9], "same") * np.minimum(1, t(0.7) / 0.01) * np.exp(-t(0.7) / 0.35) * (0.6 + 0.4 * np.sin(2 * np.pi * 9 * t(0.7)))
    x = np.zeros(int(1.0 * SR))
    for at in np.concatenate([[0.0], np.cumsum(rng.uniform(0.04, 0.09, 13))]):  # first keystroke at 0: files start at their onset
        i = int(at * SR)
        x[i:i + 480] += 0.6 * click()
    out["keyboard-typing"] = x
    out["gasp"] = 0.4 * rng.standard_normal(int(0.5 * SR)) * np.interp(t(0.5), [0, 0.2, 0.5], [0, 1, 0])
    out["ding"] = sum(a * np.sin(2 * np.pi * f * t(0.6)) for f, a in ((2300, 0.4), (4800, 0.2), (6200, 0.1))) * np.exp(-t(0.6) / 0.15)
    d.mkdir(parents=True, exist_ok=True)
    for k, v in out.items():
        if not (d / f"{k}.wav").is_file():
            wav(d / f"{k}.wav", v)


def media(job, with_sfx):
    for s in ("input/src", "input/stills", "input/memes", "input/logos", "audio", "transcript", "edit", "log/beats"):
        (job / s).mkdir(parents=True, exist_ok=True)
    take = job / "input/src/take.mov"
    if not take.is_file():
        aiff = job / "audio/take-say.aiff"
        txt = job / "audio/take-say.txt"
        txt.write_text((HERE / "script.txt").read_text().replace("{{series_phrase}}", phrase()[:1].upper() + phrase()[1:]))
        subprocess.run(["say", "-v", "Samantha", "-r", "175", "-f", str(txt), "-o", str(aiff)], check=True)
        txt.unlink()
        T = dur(aiff) + 1.5  # the sign-off's tag holds into the take's own silence
        ff("-f", "lavfi", "-i", "testsrc2=size=1080x1920:rate=30,hue=s=0.35,eq=brightness=-0.05,format=yuv420p",
           "-i", str(aiff), "-t", f"{T:.3f}", "-af", "apad", "-ac", "2", "-ar", str(SR),
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-colorspace", "bt709", "-color_primaries", "bt709",
           "-color_trc", "bt709", "-color_range", "tv", "-c:a", "aac", "-b:a", "192k", str(take))
        aiff.unlink()
    broll = job / "input/src/broll.mp4"
    if not broll.is_file():
        ff("-f", "lavfi", "-i", "testsrc=size=1920x1080:rate=30:duration=8,hue=h=120", "-f", "lavfi", "-i", "sine=f=330:d=8",
           "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709",
           "-color_trc", "bt709", "-c:a", "aac", "-ac", "2", "-ar", str(SR), str(broll))
    (job / "log/beats/broll.json").write_text(json.dumps({"_note": "synthetic fixture hand tags", "clips": {"broll": {"tags": [
        {"in": 0.5, "out": 4.0, "tag": "pattern_a", "why": "synthetic", "crop": "centre"},
        {"in": 4.0, "out": 7.5, "tag": "pattern_b", "why": "synthetic", "crop": "centre"}]}}}, indent=1))
    still = job / "input/stills/synthetic-hill.jpg"
    if not still.is_file():
        ff("-f", "lavfi", "-i", "gradients=size=1920x1080:c0=0x1d4e89:c1=0x7fb069:nb_colors=2:seed=3", "-frames:v", "1", "-q:v", "3", str(still))
    meme = job / "input/memes/synthetic-reaction.mp4"
    if not meme.is_file():
        ff("-f", "lavfi", "-i", "testsrc2=size=480x480:rate=30:duration=4", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
           "-fflags", "+bitexact", "-map_metadata", "-1", str(meme))
    (job / "input/memes/provenance.json").write_text(json.dumps({"synthetic-reaction": {
        "slug": "synthetic-reaction", "provider": "synthetic", "giphy_id": "synthetic", "page_url": "synthetic:lavfi-testsrc2",
        "query": "synthetic reaction", "intent": "overwhelmed", "rank": 1, "pick_by": "fixture", "width": 480, "height": 480,
        "sha256": sha(meme), "file": "input/memes/synthetic-reaction.mp4", "licence": "synthetic test pattern (lavfi)"}}, indent=1))
    logo = job / "input/logos/capcut.png"
    if not logo.is_file():
        im = Image.new("RGBA", (800, 800), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im)
        dr.rounded_rectangle((40, 40, 760, 760), 160, fill=(20, 20, 20, 255))
        dr.polygon([(250, 250), (550, 400), (250, 550)], fill=(255, 255, 255, 255))
        im.save(logo)
    (job / "input/logos/provenance.json").write_text(json.dumps({"capcut": {
        "brand": "CapCut", "provider": "synthetic", "file": "synthetic:drawn", "page_url": "synthetic:drawn", "licence": "CC0",
        "artist": "make_fixture.py", "restrictions": "", "sha256": sha(logo), "file_in_job": "input/logos/capcut.png",
        "contrast_vs_wall": 3.0, "low_contrast": False}}, indent=1))
    if with_sfx:
        sfx(job / "input/sfx")
    clips = []
    for p in (broll, take):
        clips.append({"clip": p.stem, "src": str(p), "duration": round(dur(p), 3)})
        w = job / "audio" / f"{p.stem}.wav"
        if not w.is_file():
            ff("-i", str(p), "-map", "0:a:0", "-vn", "-c:a", "pcm_s16le", "-ar", str(SR), "-ac", "2", str(w))
    (job / "input/manifest.json").write_text(json.dumps({"clips": clips}, indent=1))
    print("fixture media:", [(c["clip"], c["duration"]) for c in clips])


def resolve(job, template=None, out=None):
    """template (default inserts.template.json) with its anchors resolved -> out (default edit/inserts.json)."""
    ws = [w for w in json.loads((job / "transcript/take.json").read_text())["word_segments"]
          if re.sub(r"[^A-Za-z0-9]", "", w.get("word", ""))]  # same index space as assemble_short.vo_words
    norm = [re.sub(r"[^a-z0-9]", "", w["word"].lower()) for w in ws]

    def at(v):
        if not (isinstance(v, str) and v.startswith("@")):
            return v
        w, _, n = v[1:].partition("#")
        hits = [i for i, x in enumerate(norm) if x == w]
        if len(hits) < int(n or 1):
            sys.exit(f"anchor {v!r}: '{w}' occurs {len(hits)}x in transcript/take.json ({' '.join(norm)})")
        return hits[int(n or 1) - 1]

    def walk(o):
        if isinstance(o, dict):
            return {k: walk(v) for k, v in o.items()}
        if isinstance(o, list):
            return [walk(v) for v in o]
        return at(o)

    plan = walk(template or json.loads((HERE / "inserts.template.json").read_text()))
    if out:
        Path(out).write_text(json.dumps(plan, indent=1))
        return plan
    (job / "edit/inserts.json").write_text(json.dumps(plan, indent=1))
    print("edit/inserts.json resolved:", json.dumps({"hook": plan["hook"]["end_word"], "kills": plan["kills"]}))
    return plan


if __name__ == "__main__":
    j = Path(sys.argv[1]).resolve()
    if "--resolve" in sys.argv:
        resolve(j)
    else:
        media(j, "--no-sfx" not in sys.argv)
