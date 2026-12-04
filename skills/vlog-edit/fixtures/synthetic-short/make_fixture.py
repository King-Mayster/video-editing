"""Synthetic short-route job (9:16, voiceover-led): no real footage, nothing downloaded. Everything is generated on this Mac
with `say` and ffmpeg lavfi.

  make_fixture.py <job-dir>              # media: 3 `say` voiceovers (audio/vo/vo-NN.mp3), a 16:9 and a 9:16 lavfi clip
                                         # with tone audio, hand shot logs, a lavfi still, synthetic whoosh/thud, manifest
  make_fixture.py <job-dir> --resolve    # beats.template.json -> edit/beats.json, '@word' / '@word#n' anchors resolved per
                                         # beat against transcript/<vo>.json (run transcribe.sh --vo in between)

Idempotent: existing files are kept. Exit 1 with the anchor's name when a template word is not in its transcript.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SR = 48000


def ff(*a):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)


def dur(p):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                                capture_output=True, text=True, check=True).stdout)


VENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-colorspace", "bt709",
        "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]
AENC = ["-c:a", "aac", "-b:a", "192k", "-ac", "2", "-ar", str(SR)]


def media(job):
    for s in ("input/src", "input/stills", "input/sfx", "audio/vo", "transcript", "edit", "log/claude"):
        (job / s).mkdir(parents=True, exist_ok=True)
    for vo, text in json.loads((HERE / "script.json").read_text()).items():
        mp3 = job / "audio/vo" / f"{vo}.mp3"
        if not mp3.is_file():
            aiff = job / "audio/vo" / f"{vo}.aiff"
            subprocess.run(["say", "-v", "Samantha", "-r", "170", "-o", str(aiff), text], check=True)
            ff("-i", str(aiff), "-af", "apad=pad_dur=0.4", "-ac", "2", "-ar", str(SR), "-c:a", "libmp3lame", "-b:a", "192k", str(mp3))
            aiff.unlink()
    clips = {
        "wide": ("testsrc=size=1920x1080:rate=30:duration=12,hue=h=200", "sine=f=220:d=12,volume=0.5,tremolo=f=6:d=0.7"),
        "tall": ("testsrc2=size=1080x1920:rate=30:duration=10,hue=s=0.5", "sine=f=330:d=10,volume=0.3"),
    }
    for name, (v, a) in clips.items():
        p = job / "input/src" / f"{name}.mp4"
        if not p.is_file():
            ff("-f", "lavfi", "-i", v, "-f", "lavfi", "-i", a, "-shortest", *VENC, *AENC, str(p))
    logs = {"wide": [(0.5, 4.5, "pattern drift"), (5.0, 8.0, "tone with tremolo (raw beat)"), (8.0, 11.5, "fast section")],
            "tall": [(0.5, 4.5, "vertical pattern"), (5.0, 9.5, "vertical pattern, later")]}
    for clip, us in logs.items():
        (job / "log/claude" / f"{clip}.json").write_text(json.dumps({
            "clip": clip, "backend": "claude_frames", "prompt": "fixture:synthetic", "model": "none (fixture: true)",
            "usable": [{"in": a, "out": b, "why": f"synthetic: {w}"} for a, b, w in us]}, indent=1))
    still = job / "input/stills/hill.jpg"
    if not still.is_file():
        ff("-f", "lavfi", "-i", "gradients=size=1920x1080:c0=0x1d4e89:c1=0x7fb069:nb_colors=2:seed=5", "-frames:v", "1", "-q:v", "3", str(still))
    sfx = {"whoosh": "anoisesrc=d=0.6:c=pink:a=0.5,highpass=f=400,afade=t=in:d=0.25,afade=t=out:st=0.3:d=0.3",
           "thud": "sine=f=60:d=0.4,volume=1.5,afade=t=out:st=0.05:d=0.35"}
    for name, a in sfx.items():
        p = job / "input/sfx" / f"{name}.wav"
        if not p.is_file():
            ff("-f", "lavfi", "-i", a, "-ac", "2", "-ar", str(SR), "-c:a", "pcm_s16le", str(p))
    man = []
    for name in clips:
        p = job / "input/src" / f"{name}.mp4"
        man.append({"clip": name, "src": str(p), "duration": round(dur(p), 3)})
        w = job / "audio" / f"{name}.wav"
        if not w.is_file():
            ff("-i", str(p), "-map", "0:a:0", "-vn", "-c:a", "pcm_s16le", "-ar", str(SR), "-ac", "2", str(w))
    (job / "input/manifest.json").write_text(json.dumps({"clips": man}, indent=1))
    print("fixture media:", [(c["clip"], c["duration"]) for c in man])


def resolve(job, template=None, out=None):
    """template (default beats.template.json) with each '@word' resolved in its beat's VO transcript -> out (default
    edit/beats.json). Index space = assemble_short.vo_words (punctuation-only tokens dropped)."""
    b = template or json.loads((HERE / "beats.template.json").read_text())
    vo_of = {x["beat"]: x.get("vo") for x in b["beats"]}
    words = {}

    def at(v, vo):
        if not (isinstance(v, str) and v.startswith("@")):
            return v
        if vo not in words:
            raw = json.loads((job / "transcript" / f"{vo}.json").read_text())["word_segments"]
            words[vo] = [re.sub(r"[^a-z0-9]", "", w["word"].lower()) for w in raw if not re.match(r"^\W+$", w["word"].strip())]
        w, _, n = v[1:].partition("#")
        hits = [i for i, x in enumerate(words[vo]) if x == w]
        if len(hits) < int(n or 1):
            sys.exit(f"anchor {v!r}: '{w}' occurs {len(hits)}x in transcript/{vo}.json ({' '.join(words[vo])})")
        return hits[int(n or 1) - 1]

    for x in b["beats"]:
        for s in x.get("shots", []):
            s["noun_word_idx"] = at(s.get("noun_word_idx"), x.get("vo")) if "noun_word_idx" in s else None
            if s["noun_word_idx"] is None:
                s.pop("noun_word_idx")
    for c in b.get("sfx", []) + b.get("memes", []):
        if isinstance(c.get("anchor"), dict):
            c["anchor"]["word_idx"] = at(c["anchor"]["word_idx"], vo_of[c["anchor"]["beat"]])
    Path(out or job / "edit/beats.json").write_text(json.dumps(b, indent=1))
    print("edit/beats.json resolved")
    return b


if __name__ == "__main__":
    j = Path(sys.argv[1]).resolve()
    resolve(j) if "--resolve" in sys.argv else media(j)
