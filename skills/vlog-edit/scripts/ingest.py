"""Ingest a folder of camera clips into a job (every route: talk, short, vlog).

One read of each source: proxy (960w, 24 fps, h264, SDR bt709: HLG / PQ / wide-gamut sources go through render's own
colour chain, so the portal shows the colour the render will), 48 kHz stereo wav.
QC runs on the local proxy + wav. Writes input/manifest.json and log/qc.json.
Idempotent: clips whose outputs are newer than the source are skipped.
"""

import argparse
import atexit
import json
import re
import shutil
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path

import progress

DATALESS = 0x40000000  # macOS SF_DATALESS
NS = {"n": "urn:schemas-professionalDisc:nonRealTimeMeta:ver.2.20"}


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def free_gb(path):
    return shutil.disk_usage(path).free / 1e9


def parse_sidecar(xml_path):
    if not xml_path.exists() or xml_path.stat().st_size == 0:
        return {}
    try:
        root = ET.parse(xml_path).getroot()
    except ET.ParseError:
        return {}

    def attr(tag, name):
        el = root.find(f".//n:{tag}", NS)
        return el.get(name) if el is not None else None

    ltc = root.find(".//n:LtcChange", NS)
    gamma = root.find(".//n:Item[@name='CaptureGammaEquation']", NS)
    return {
        "creation_date": attr("CreationDate", "value"),
        "ltc_start": ltc.get("value") if ltc is not None else None,
        "capture_fps": attr("VideoFrame", "captureFps"),
        "video_codec": attr("VideoFrame", "videoCodec"),
        "model": attr("Device", "modelName"),
        "gamma": gamma.get("value") if gamma is not None else None,
    }


def probe(src):
    r = run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(src)])
    d = json.loads(r.stdout)
    v = next(s for s in d["streams"] if s["codec_type"] == "video")
    has_audio = any(s["codec_type"] == "audio" for s in d["streams"])
    num, den = v["r_frame_rate"].split("/")
    rot = 0
    for sd in v.get("side_data_list", []):
        if "rotation" in sd:
            rot = int(sd["rotation"])
    w, h = v["width"], v["height"]
    if abs(rot) % 180 == 90:
        w, h = h, w
    return {
        "duration": round(float(d["format"]["duration"]), 3),
        "fps": round(int(num) / int(den), 3),
        "codec": v["codec_name"],
        "pix_fmt": v.get("pix_fmt"),
        "color_transfer": v.get("color_transfer"),
        "color_primaries": v.get("color_primaries"),
        "width": w,
        "height": h,
        "rotation": rot,
        "orientation": "portrait" if h > w else "landscape",
        "has_audio": has_audio,
        "creation_time": d["format"].get("tags", {}).get("creation_time"),
    }


def iso(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def resolve_captured_at(entries):
    """sidecar -> ffprobe creation_time -> linear interpolation between neighbours by clip number."""
    offsets = [iso(e["sidecar"]["creation_date"]).utcoffset() for e in entries if e["sidecar"].get("creation_date")]
    tz_off = max(set(offsets), key=offsets.count) if offsets else timedelta(0)
    for e in entries:
        if e["sidecar"].get("creation_date"):
            e["captured_at"], e["captured_at_source"] = e["sidecar"]["creation_date"], "sidecar"
        elif e["probe"].get("creation_time"):
            e["captured_at"] = iso(e["probe"]["creation_time"]).astimezone(timezone(tz_off)).isoformat()
            e["captured_at_source"] = "ffprobe"
        else:
            e["captured_at"], e["captured_at_source"] = None, None
    known = [(i, iso(e["captured_at"])) for i, e in enumerate(entries) if e["captured_at"]]
    for i, e in enumerate(entries):
        if e["captured_at"]:
            continue
        prev = [(j, t) for j, t in known if j < i]
        nxt = [(j, t) for j, t in known if j > i]
        if prev and nxt:
            (j0, t0), (j1, t1) = prev[-1], nxt[0]
            t = t0 + (t1 - t0) * ((i - j0) / (j1 - j0))
        elif prev:
            j0, t0 = prev[-1]
            t = t0 + timedelta(seconds=entries[j0]["probe"]["duration"])
        elif nxt:
            j1, t1 = nxt[0]
            t = t1 - timedelta(seconds=e["probe"]["duration"])
        else:
            continue
        e["captured_at"], e["captured_at_source"] = t.isoformat(timespec="seconds"), "interpolated"


def fresh(out, src):
    return out.exists() and out.stat().st_size > 0 and out.stat().st_mtime > src.stat().st_mtime


LUT_LOCK = threading.Lock()
ROTATE_VF = {0: "", 90: "transpose=clock,", 180: "hflip,vflip,", 270: "transpose=cclock,"}


def with_rotation(p, rot):
    """Probe facts with rotation `rot` (ffprobe side-data convention) in place of the file's flag."""
    w, h = (p["height"], p["width"]) if abs(p["rotation"]) % 180 == 90 else (p["width"], p["height"])
    if abs(rot) % 180 == 90:
        w, h = h, w
    return {**p, "rotation": rot, "width": w, "height": h, "orientation": "portrait" if h > w else "landscape"}


def transcode(src, proxy, wav, has_audio, hw=True, rot=None):
    """Single read of the 4K source -> proxy + wav. Writes to .part files, renames on success.
    VideoToolbox rejects some Sony H.264 streams mid-file; those retry once in software.
    rot (override): ignore the file's rotation flag and rotate by this instead."""
    import render  # the render's own source-colour chain (HLG / PQ LUT, P3 / bt2020 SDR), so preview = deliverable colour

    lut_dir = proxy.parent.parent / "work"
    lut_dir.mkdir(exist_ok=True)
    with LUT_LOCK:  # two workers must not write the same .cube at once
        tone, _ = render.source_colour({"clip": Path(src).stem, "src": str(src)}, Path(src), lut_dir)
    pre = ("" if rot is None else ROTATE_VF[-rot % 360]) + "".join(f + "," for f in tone)
    proxy_tmp = proxy.with_suffix(".part.mp4")
    wav_tmp = wav.with_suffix(".part.wav")
    cmd = ["ffmpeg", "-nostdin", "-y", "-v", "error", *(["-hwaccel", "videotoolbox"] if hw else []),
           *(["-noautorotate"] if rot is not None else []), "-i", str(src),
           "-map", "0:v:0", "-vf", f"{pre}scale=960:-2:out_range=tv:out_color_matrix=bt709,fps=24,"
           "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709,format=yuv420p",
           "-c:v", "h264_videotoolbox", "-b:v", "1.5M", "-movflags", "+faststart",
           "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
    if has_audio:
        cmd += ["-map", "0:a:0", "-c:a", "aac", "-b:a", "128k"]
    cmd += [str(proxy_tmp)]
    if has_audio:
        cmd += ["-map", "0:a:0", "-vn", "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", str(wav_tmp)]
    r = run(cmd)
    if r.returncode != 0:
        proxy_tmp.unlink(missing_ok=True)
        wav_tmp.unlink(missing_ok=True)
        if hw:
            return transcode(src, proxy, wav, has_audio, hw=False, rot=rot)
        raise RuntimeError(r.stderr[-800:])
    proxy_tmp.rename(proxy)
    if has_audio:
        wav_tmp.rename(wav)


def qc(proxy, wav, duration):
    """Video QC from the proxy, audio QC from the wav. Cheap: both are local."""
    import render  # ffpath: the proxy name may hold a ' or , (a creator's own file names)

    r = run(["ffprobe", "-v", "error", "-f", "lavfi",
             "-i", f"movie={render.ffpath(proxy)},blackdetect=d=0.5:pix_th=0.10,signalstats",
             "-show_entries", "frame_tags=lavfi.signalstats.YAVG,lavfi.signalstats.YMAX,lavfi.signalstats.YHIGH,"
             "lavfi.black_start,lavfi.black_end", "-of", "json"], cwd=proxy.parent)
    frames = json.loads(r.stdout or "{}").get("frames", [])
    yavg, ymax, yhigh, black = [], [], [], []
    open_black = None
    for f in frames:
        t = f.get("tags", {})
        if "lavfi.signalstats.YAVG" in t:
            yavg.append(float(t["lavfi.signalstats.YAVG"]))
            ymax.append(float(t["lavfi.signalstats.YMAX"]))
            yhigh.append(float(t["lavfi.signalstats.YHIGH"]))
        if "lavfi.black_start" in t:
            open_black = float(t["lavfi.black_start"])
        if "lavfi.black_end" in t and open_black is not None:
            black.append([round(open_black, 2), round(float(t["lavfi.black_end"]), 2)])
            open_black = None
    if open_black is not None:
        black.append([round(open_black, 2), round(duration, 2)])
    n = max(len(yavg), 1)
    out = {
        "frames": len(yavg),
        "yavg_mean": round(sum(yavg) / n, 1),
        "ymax_max": max(ymax) if ymax else None,
        # % of frames whose top 10% of pixels sit at hard clip (>=250; Sony records superwhites 235-255)
        "clip_pct": round(100 * sum(1 for y in yhigh if y >= 250) / n, 1),
        "black": black,
        "black_s": round(sum(b - a for a, b in black), 2),
    }
    if wav is None or not wav.exists():
        out.update(silence=[[0, duration]], silence_s=duration, silent_pct=100.0, audio_peak_db=None)
        return out
    r = run(["ffmpeg", "-nostdin", "-v", "info", "-i", str(wav),
             "-af", "silencedetect=n=-40dB:d=0.5,astats=measure_perchannel=none", "-f", "null", "-"])
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    sil = [[round(max(s, 0), 2), round(e, 2)] for s, e in zip(starts, ends)]
    if len(starts) > len(ends):
        sil.append([round(max(starts[-1], 0), 2), round(duration, 2)])
    peak = re.findall(r"Peak level dB: (-?[\d.inf]+)", r.stderr)
    sil_s = round(sum(e - s for s, e in sil), 2)
    out.update(
        silence=sil,
        silence_s=sil_s,
        silent_pct=round(100 * sil_s / duration, 1) if duration else 100.0,
        audio_peak_db=float(peak[-1]) if peak and peak[-1] != "-inf" else None,
    )
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--job", required=True)
    ap.add_argument("--clips", default="")
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--min-free-gb", type=float, default=15, help="stop transcoding below this much free disk")
    ap.add_argument("--local-offset-h", type=float, default=None,
                    help="hours to add to camera-clock captured_at to get local time at the shoot (kept across runs)")
    a = ap.parse_args()

    src_dir, job = Path(a.src), Path(a.job).resolve()
    if not src_dir.is_dir():
        sys.exit(f"ingest: source folder not found: {src_dir}\n  Is the external drive mounted? (ls /Volumes)")
    for d in ("proxy", "audio", "input", "log"):
        (job / d).mkdir(parents=True, exist_ok=True)

    t0 = time.time()
    all_clips = sorted(p for p in src_dir.iterdir() if p.suffix.upper() in (".MP4", ".MOV", ".M4V", ".WEBM", ".MKV") and not p.name.startswith("."))
    wanted = {c.strip() for c in a.clips.split(",") if c.strip()}

    manifest_path, qc_path = job / "input/manifest.json", job / "log/qc.json"
    old_manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    old = {c["clip"]: c for c in old_manifest.get("clips", [])}
    offset_h = a.local_offset_h if a.local_offset_h is not None else old_manifest.get("local_tz_offset_h", 0)
    qc_all = json.loads(qc_path.read_text()) if qc_path.exists() else {}

    # Facts for every clip (cached by src size+mtime) so captured_at interpolation sees the whole card.
    entries, excluded = [], []
    for src in all_clips:
        clip = src.stem
        st = src.stat()
        if st.st_flags & DATALESS:  # iCloud-evicted placeholder: reading it triggers a download that can hang
            excluded.append({"clip": clip, "src": str(src.resolve()), "excluded": "icloud_evicted"})
            continue
        o = old.get(clip)
        if o and o.get("src_size") == st.st_size and o.get("src_mtime") == st.st_mtime:
            entries.append({"clip": clip, "src": src, "st": st, "sidecar": o["_sidecar"], "probe": o["_probe"]})
            continue
        entries.append({"clip": clip, "src": src, "st": st,
                        "sidecar": parse_sidecar(src.with_name(f"{clip}M01.XML")), "probe": probe(src)})
    resolve_captured_at(entries)

    # Human-verified rotation fixes: {"Cxxxx": deg} replaces the file's flag; "rotation_changes": [...] flags
    # clips whose rotation changes mid-clip (not fixable per clip).
    ov_path = job / "input/rotation_overrides.json"
    ov = json.loads(ov_path.read_text()) if ov_path.exists() else {}
    rot_changes = set(ov.get("rotation_changes", []))
    for e in entries:
        r = ov.get(e["clip"])
        e["rot_override"] = r if isinstance(r, int) else None
        e["eff"] = e["probe"] if r is None else with_rotation(e["probe"], r)

    todo = [e for e in entries if (not wanted or e["clip"] in wanted)
            and (old.get(e["clip"], {}).get("rotation", e["probe"]["rotation"]) != e["eff"]["rotation"]
                 or not fresh(job / f"proxy/{e['clip']}.mp4", e["src"])
                 or (e["probe"]["has_audio"] and not fresh(job / f"audio/{e['clip']}.wav", e["src"])))]
    print(f"ingest: {len(all_clips)} clips on source, {len(todo)} to transcode", flush=True)
    if todo:  # log/runs/ingest.<run>.json for the portal; ended on any exit, a kill lets the lease lapse
        run = progress.Run(job, "ingest", [e["clip"] for e in todo])
        atexit.register(run.end)

    def work(e):
        if free_gb(job) < a.min_free_gb:
            raise SystemExit(f"ingest: free disk below {a.min_free_gb} GB, stopping")
        ts = time.time()
        run.set(e["clip"], "working")
        transcode(e["src"], job / f"proxy/{e['clip']}.mp4", job / f"audio/{e['clip']}.wav", e["probe"]["has_audio"],
                  rot=e["rot_override"])
        return e["clip"], time.time() - ts

    failed = {}
    with ThreadPoolExecutor(max_workers=a.jobs) as ex:
        futs = {ex.submit(work, e): e["clip"] for e in todo}
        for i, f in enumerate(as_completed(futs), 1):
            clip = futs[f]
            try:
                _, dt = f.result()
                run.set(clip, "done")
                qc_all.pop(clip, None)
                print(f"  [{i}/{len(todo)}] {clip} {dt:.1f}s  free={free_gb(job):.1f}GB", flush=True)
            except SystemExit:
                ex.shutdown(cancel_futures=True)
                raise
            except Exception as err:
                run.set(clip, "failed")
                failed[clip] = str(err)
                print(f"  [{i}/{len(todo)}] {clip} FAILED: {err}", flush=True)

    for e in entries:
        proxy, wav = job / f"proxy/{e['clip']}.mp4", job / f"audio/{e['clip']}.wav"
        if e["clip"] not in qc_all and proxy.exists():
            qc_all[e["clip"]] = qc(proxy, wav if e["probe"]["has_audio"] else None, e["probe"]["duration"])

    clips = []
    for e in entries:
        p, s = e["probe"], e["sidecar"]
        gamma = s.get("gamma")
        clips.append({
            "clip": e["clip"],
            "src": str(e["src"].resolve()),
            "captured_at": e["captured_at"],
            "captured_at_source": e["captured_at_source"],
            "duration": p["duration"],
            "fps": p["fps"],
            "codec": p["codec"],
            "pix_fmt": p["pix_fmt"],
            "color_transfer": p.get("color_transfer"),  # HLG arib-std-b67 / PQ smpte2084 / SDR; the proxy is always SDR bt709
            "color_primaries": p.get("color_primaries"),
            "width": e["eff"]["width"],
            "height": e["eff"]["height"],
            "orientation": e["eff"]["orientation"],
            # a failed re-transcode keeps the old value so the next run retries it
            "rotation": (old[e["clip"]].get("rotation", p["rotation"]) if e["clip"] in failed and e["clip"] in old
                         else e["eff"]["rotation"]),
            "rotation_source": "override" if e["rot_override"] is not None else "file",
            "rotation_changes": e["clip"] in rot_changes,
            "gamma": gamma,
            "slog3": bool(gamma and "s-log3" in gamma.lower()),
            "ltc_start": s.get("ltc_start"),
            "model": s.get("model"),
            "has_audio": p["has_audio"],
            "proxy": f"proxy/{e['clip']}.mp4" if (job / f"proxy/{e['clip']}.mp4").exists() else None,
            "audio": f"audio/{e['clip']}.wav" if (job / f"audio/{e['clip']}.wav").exists() else None,
            "src_size": e["st"].st_size,
            "src_mtime": e["st"].st_mtime,
            "_sidecar": s,
            "_probe": p,
        })
    manifest_path.write_text(json.dumps({"source_dir": str(src_dir.resolve()), "local_tz_offset_h": offset_h, "clips": clips,
                                         "excluded": excluded}, indent=1))
    qc_path.write_text(json.dumps(dict(sorted(qc_all.items())), indent=1))
    print(f"ingest: done in {time.time() - t0:.1f}s; failed={len(failed)}", flush=True)
    for c, err in failed.items():
        print(f"  {c}: {err}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
