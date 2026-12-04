"""Code facts about one reference video (plan style-and-inspo v1.2 §4.2-4.3) -> LEARN/<id>/measure.json. No model.

  measure.py <video> <learn-dir> [--frames <json list of seconds>] [--budget F]   (learn.py --prep calls measure())

The whole length is measured (ffmpeg passes on the 960 w proxy, seconds per minute of video). Transcription is windowed over
10 min: vo-01 = first 5 min, vo-02..04 = 1-min windows at 25/50/75 % (<= 8 min of audio). Failure modes handled here:
M1  no audio track: speech 0, music false, loudness null, silent 100 % (no transcription).
M2  no cut on a one-shot video: cuts [], one shot of the whole length, first_cut_s null.
M3  a stale transcript after the file changed: the folder is keyed by the file's id, so new bytes = a new folder (FM 13).
M4  HLG/PQ source: the proxy goes through ingest.transcode's colour chain (bt709 SDR), so frames and colour stats are SDR.
M5  a source shorter than a frame step: plan_frames (learn.py) floors at 8 frames; measure never assumes >= 1 cut.
"""

import argparse
import json
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ingest  # noqa: E402

WHOLE_AUDIO_S, HEAD_S, WIN_S, WIN_AT = 600, 300, 60, (0.25, 0.5, 0.75)
SCDET_T = 10
MUSIC_RMS_DB, MUSIC_SHARE = -35.0, 60.0


def windows(duration):
    """[start, len] per vo-NN.mp3: the whole file up to 10 min, else the first 5 min + three 1-min windows."""
    if duration <= WHOLE_AUDIO_S:
        return [[0.0, round(duration, 3)]]
    return [[0.0, float(HEAD_S)]] + [[round(duration * p, 3), float(WIN_S)] for p in WIN_AT]


def proxy_of(d, vid):
    return d / f"{vid}.mp4"


def prepare(src, d, vid):
    """960 w SDR proxy + 48 k wav, once per id (ingest.transcode, the job chain)."""
    p = ingest.probe(src)
    proxy, wav = proxy_of(d, vid), d / "audio/full.wav"
    wav.parent.mkdir(parents=True, exist_ok=True)
    if not (proxy.is_file() and (wav.is_file() or not p["has_audio"])):
        ingest.transcode(Path(src), proxy, wav, p["has_audio"], rot=None)
    return p, proxy, wav if p["has_audio"] else None


def transcribe(d, wav, duration):
    """vo-NN.mp3 per window -> transcribe.sh --vo (its own cache: an mp3 newer than its json re-runs)."""
    vo = d / "audio/vo"
    vo.mkdir(parents=True, exist_ok=True)
    wins = windows(duration)
    for i, (s, n) in enumerate(wins, 1):
        out = vo / f"vo-{i:02d}.mp3"
        if not out.is_file():
            subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-ss", f"{s:.3f}", "-t", f"{n:.3f}", "-i", str(wav),
                            "-ac", "1", "-ar", "48000", "-c:a", "libmp3lame", "-q:a", "4", str(out)], check=True)
    r = subprocess.run(["bash", str(HERE / "transcribe.sh"), str(d), "--vo"], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"measure: transcription failed for {d.name}:\n{(r.stdout + r.stderr)[-1500:]}")
    segs, words = [], []
    for i, (s, _) in enumerate(wins, 1):
        t = json.loads((d / f"transcript/vo-{i:02d}.json").read_text())
        for g in t.get("segments", []):
            segs.append((s + g["start"], s + g["end"]))
            if i == 1:
                words += [w["word"] for w in g.get("words", [])] or g.get("text", "").split()
    return wins, segs, words


def video_pass(proxy, duration):
    """One pass: scdet cuts + signalstats (YAVG, SATAVG, HUEMED) + blackdetect."""
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(proxy), "-vf",
                        f"scdet=threshold={SCDET_T},signalstats,blackdetect=d=0.5:pix_th=0.10,metadata=mode=print:file=-",
                        "-an", "-f", "null", "-"], capture_output=True, text=True)
    cuts, y, s, h, black, t, open_b = [], [], [], [], [], 0.0, None
    for line in r.stdout.splitlines():
        if line.startswith("frame:"):
            m = re.search(r"pts_time:([\d.]+)", line)
            t = float(m.group(1)) if m else t
        elif line.startswith("lavfi.scd.time="):
            cuts.append(round(float(line.split("=", 1)[1]), 3))
        elif line.startswith("lavfi.signalstats.YAVG="):
            y.append(float(line.split("=", 1)[1]))
        elif line.startswith("lavfi.signalstats.SATAVG="):
            s.append(float(line.split("=", 1)[1]))
        elif line.startswith("lavfi.signalstats.HUEMED="):
            h.append(float(line.split("=", 1)[1]))
        elif line.startswith("lavfi.black_start="):
            open_b = float(line.split("=", 1)[1])
        elif line.startswith("lavfi.black_end=") and open_b is not None:
            black.append(float(line.split("=", 1)[1]) - open_b)
            open_b = None
    if open_b is not None:
        black.append(duration - open_b)
    cuts = sorted(c for c in set(cuts) if 0.05 < c < duration - 0.05)
    mean = lambda v: round(sum(v) / len(v), 2) if v else 0.0  # noqa: E731
    return cuts, {"yavg": mean(y), "satavg": mean(s), "huemed": mean(h)}, round(sum(black), 2)


def audio_pass(wav, duration):
    """One pass: ebur128 (I / LRA / true peak, render.qc's call), silencedetect (ingest.qc's), RMS per second (astats)."""
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "info", "-nostats", "-i", str(wav), "-af",
                        "ebur128=peak=true,silencedetect=n=-40dB:d=0.5,asetnsamples=n=48000,astats=metadata=1:reset=1,"
                        "ametadata=mode=print:key=lavfi.astats.Overall.RMS_level:file=-", "-f", "null", "-"],
                       capture_output=True, text=True)
    tail = r.stderr[r.stderr.rindex("Summary:"):] if "Summary:" in r.stderr else ""
    num = lambda pat: (lambda m: float(m.group(1)) if m and m.group(1) != "-inf" else None)(re.search(pat, tail))  # noqa: E731
    loud = {"i_lufs": num(r"I:\s+(-?[\d.]+|-inf) LUFS"), "lra": num(r"LRA:\s+(-?[\d.]+|-inf) LU"),
            "tp": num(r"Peak:\s+(-?[\d.]+|-inf) dBFS")}
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    if len(starts) > len(ends):
        ends.append(duration)
    silent = sum(min(e, duration) - max(s, 0) for s, e in zip(starts, ends))
    rms = []
    for line in r.stdout.splitlines():
        if line.startswith("lavfi.astats.Overall.RMS_level="):
            v = line.split("=", 1)[1]
            rms.append(float(v) if v not in ("-inf", "inf", "nan") else -120.0)
    return loud, round(100 * silent / duration, 1), rms


def shots(cuts, duration):
    b = [0.0] + cuts + [duration]
    s = sorted(round(b2 - b1, 3) for b1, b2 in zip(b, b[1:]) if b2 > b1)
    p90 = s[min(len(s) - 1, int(round(0.9 * (len(s) - 1))))]
    return {"avg": round(sum(s) / len(s), 3), "median": round(statistics.median(s), 3), "p90": p90, "max": s[-1], "n": len(s)}


def measure(src, d, vid, frames=(), budget=0):
    """-> the measure.json dict (written to d/measure.json)."""
    d.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    p, proxy, wav = prepare(src, d, vid)
    duration = p["duration"]
    cuts, colour, black_s = video_pass(proxy, duration)
    if wav is not None:
        t1 = time.time()
        wins, segs, words = transcribe(d, wav, duration)
        (d / "timing.json").write_text(json.dumps({"transcribe_s": round(time.time() - t1, 1)}))
        loud, silent_pct, rms = audio_pass(wav, duration)
    else:
        wins, segs, words, loud, silent_pct, rms = [], [], [], {"i_lufs": None, "lra": None, "tp": None}, 100.0, []
    sampled = sum(n for _, n in wins)
    speech_s = sum(e - s for s, e in segs)
    speaking = {int(t) for s, e in segs for t in range(int(s), int(e) + 1)}
    quiet = [v for i, v in enumerate(rms) if i not in speaking]
    music_pct = round(100 * sum(1 for v in quiet if v > MUSIC_RMS_DB) / len(quiet), 1) if quiet else 0.0
    m = {
        "duration_s": duration, "sampled_s": round(sampled, 3), "w": p["width"], "h": p["height"], "fps": p["fps"],
        "orientation": "square" if p["width"] == p["height"] else p["orientation"],
        "color_transfer": p.get("color_transfer") or "unknown",
        "frames": [round(t, 3) for t in frames], "frame_budget": int(budget), "audio_windows": wins,
        "cuts": cuts, "shot_s": shots(cuts, duration),
        "hook": {"first_cut_s": cuts[0] if cuts else None, "first_speech_s": round(segs[0][0], 2) if segs else None,
                 "first_words": " ".join(words[:12])[:120]},
        "loudness": loud,
        "speech_pct": round(min(100.0, 100 * speech_s / sampled), 1) if sampled else 0.0,
        "music_likely": len(quiet) >= 3 and music_pct >= MUSIC_SHARE, "music_pct": music_pct,
        "colour": colour, "black_s": black_s, "silent_pct": min(100.0, silent_pct),
    }
    tm = json.loads((d / "timing.json").read_text()) if (d / "timing.json").is_file() else {"transcribe_s": 0}
    (d / "timing.json").write_text(json.dumps(tm | {"measure_s": round(time.time() - t0, 1)}))
    tmp = d / "measure.json.tmp"
    tmp.write_text(json.dumps(m, indent=1, allow_nan=False))
    tmp.replace(d / "measure.json")
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("dir")
    ap.add_argument("--frames", default="[]")
    ap.add_argument("--budget", type=int, default=0)
    a = ap.parse_args()
    d = Path(a.dir)
    print(json.dumps(measure(Path(a.video), d, d.name, json.loads(a.frames), a.budget), indent=1))


if __name__ == "__main__":
    main()
