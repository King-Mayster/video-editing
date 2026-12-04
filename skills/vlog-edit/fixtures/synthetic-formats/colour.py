"""Colour + shape checks for the formats e2e (fixtures/synthetic-formats). Oracle = Apple's own conversion of the same source:
avconvert for HDR, AVFoundation's BT.709 decode for wide-gamut SDR (apple709.swift); the source itself for bt709 SDR. Pure measurement: no pipeline code is imported.

  colour.py oracle  <mx>                       -> <mx>/oracle/<case>.json (bar means of the expected SDR picture)
  colour.py proxies <mx> <job>                 -> PASS/FAIL per case: manifest dims, proxy tags, bar means vs oracle
  colour.py edl     <mx> <job> <format>        -> <job>/edit/edl.json: one 1 s shot per colour case, route short
  colour.py render  <mx> <job> <format> <mp4>  -> PASS/FAIL per shot: canvas, tags, bar means vs oracle
Exit 1 on any FAIL.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

TOL = {"apple": 10, "apple709": 6, "self": 4}
HERE = Path(__file__).resolve().parent
# the Apple decode is a source-repo test oracle and never ships (FAILURE-MODES 97): export/plugin/oracles/apple709.swift,
# or APPLE709=<path>. Without it the two wide-gamut cases report UNVERIFIED.
APPLE709 = Path(os.environ.get("APPLE709") or HERE.parents[4] / "export/plugin/oracles/apple709.swift")
# apple709 runs a Swift script; only with a real toolchain present (never the stub that asks to install developer tools)
SWIFT = next((s for s in ("/Library/Developer/CommandLineTools/usr/bin/swift", "/Applications/Xcode.app/Contents/Developer/Toolchains/"
                                                                                  "XcodeDefault.xctoolchain/usr/bin/swift") if Path(s).is_file()), None)
FRAMES = {"vertical": (1080, 1920), "youtube": (1920, 1080)}
RENDER_CASES = ["hlg", "pq", "p3", "bt2020sdr", "sdr709", "untagged"]
fails = []
unverified = []


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}")
    if not ok:
        fails.append(name)


def probe(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,r_frame_rate,color_transfer,color_primaries,color_space,color_range:stream_side_data=rotation",
                        "-of", "json", str(p)], capture_output=True, text=True)
    return json.loads(r.stdout)["streams"][0]


def bars(p, t=0.5, kind="patch", centre_only=False):
    """Y/U/V means (8-bit, limited) of each bar's centre patch at time t. Works on any size or bit depth; display
    rotation is applied by ffmpeg's autorotate, so a flat clip is read at the frame centre."""
    xs = [0.5] if kind == "flat" or centre_only else [0.1, 0.3, 0.5, 0.7, 0.9]
    out = []
    for x in xs:
        vf = f"format=yuv420p,crop=iw*0.06:ih*0.1:iw*{x}-iw*0.03:ih*0.45,signalstats,metadata=print:file=-"
        r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t}", "-i", str(p), "-vf", vf, "-frames:v", "1", "-f", "null", "-"],
                           capture_output=True, text=True)
        m = {k.split(".")[-1]: float(v) for k, v in (ln.split("=", 1) for ln in r.stdout.splitlines() if "=" in ln)}
        out.append([round(m.get("YAVG", -1), 1), round(m.get("UAVG", -1), 1), round(m.get("VAVG", -1), 1)])
    return out


def ycc709(r, g, b):
    """Full-range BT.709 R'G'B' (0-255) -> 8-bit limited Y'CbCr, the units bars() measures."""
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return [round(16 + 219 * y / 255, 1), round(128 + 224 * (b - y) / 1.8556 / 255, 1), round(128 + 224 * (r - y) / 1.5748 / 255, 1)]


def cases(mx):
    return {k: v for k, v in json.loads((mx / "cases.json").read_text()).items() if "src" in v}


def oracle(mx):
    od = mx / "oracle"
    od.mkdir(exist_ok=True)
    for name, c in cases(mx).items():
        f = od / f"{name}.json"
        if f.is_file():
            continue
        ref = Path(c["src"])
        if c["oracle"] == "apple":
            ref = od / f"{name}.apple.mov"
            subprocess.run(["avconvert", "--preset", "PresetHighestQuality", "--source", c["src"], "--output", str(ref), "--replace"],
                           capture_output=True, check=True)
        elif c["oracle"] == "apple709":
            if not SWIFT or not APPLE709.is_file():
                print(f"UNVERIFIED oracle {name}: Apple's BT.709 decode needs a Swift toolchain and {APPLE709.name} (source repo only)")
                unverified.append(f"oracle {name}")
                continue
            r = subprocess.run([SWIFT, str(APPLE709), c["src"]], capture_output=True, text=True)
            rgb = [[float(v) for v in ln.split()[2:5]] for ln in r.stdout.splitlines() if ln.startswith("x")]
            if r.returncode or len(rgb) != 5:
                check(f"oracle {name}: Apple decode", False, r.stderr[-300:])
                continue
            f.write_text(json.dumps({"oracle": "apple709", "bars": [ycc709(*v) for v in rgb]}))
            print(f"oracle {name}: {json.loads(f.read_text())['bars']}")
            continue
        f.write_text(json.dumps({"oracle": c["oracle"], "bars": bars(ref, kind=c["kind"])}))
        if ref != Path(c["src"]):
            ref.unlink()
        print(f"oracle {name}: {json.loads(f.read_text())['bars']}")


def compare(label, got, want, tol):
    worst = max(abs(g - w) for gb, wb in zip(got, want) for g, w in zip(gb, wb))
    check(label, worst <= tol, f"worst {worst:.1f} (tol {tol}) got {got} want {want}")
    return worst


def tags709(label, v):
    tags = (v.get("color_primaries"), v.get("color_transfer"), v.get("color_space"), v.get("color_range"))
    check(f"{label}: tagged bt709 SDR", tags == ("bt709", "bt709", "bt709", "tv"), tags)


def proxies(mx, job):
    man = {c["clip"]: c for c in json.loads((job / "input/manifest.json").read_text())["clips"]}
    table = {}
    for name, c in cases(mx).items():
        e = man.get(name)
        check(f"{name}: in the manifest", e is not None)
        if not e:
            continue
        check(f"{name}: manifest display dims {c['display']}", [e.get("width"), e.get("height")] == c["display"],
              [e.get("width"), e.get("height")])
        px = job / f"proxy/{name}.mp4"
        check(f"{name}: proxy exists", px.is_file())
        if not px.is_file():
            continue
        v = probe(px)
        rot = next((int(d["rotation"]) for d in v.get("side_data_list", []) if "rotation" in d), 0)
        w, h = (v["height"], v["width"]) if rot % 180 else (v["width"], v["height"])
        check(f"{name}: proxy orientation", (h > w) == c["portrait"], f"{w}x{h}")
        tags709(f"{name} proxy", v)
        o = json.loads((mx / "oracle" / f"{name}.json").read_text())
        got = bars(px, kind=c["kind"])
        table[name] = {"proxy": got, "oracle": o["bars"],
                       "worst": compare(f"{name}: proxy colour vs {o['oracle']}", got, o["bars"], TOL[o["oracle"]])}
    (job / "out").mkdir(exist_ok=True)
    (job / "out/colour-proxies.json").write_text(json.dumps(table, indent=1))


def edl(mx, job, fmt):
    W, H = FRAMES[fmt]
    cs = cases(mx)
    segs = []
    for i, name in enumerate(RENDER_CASES):
        segs.append({"id": f"s{i:02d}-{name}", "track": "main", "role": "broll", "clip": name, "src": cs[name]["src"],
                     "start": 0.5, "end": 1.5, "t": float(i), "reframe_x": 0.0, "volume": 0.0})
    (job / "edit").mkdir(parents=True, exist_ok=True)
    e = {"job": job.name, "style": "voiceover-short", "route": "short", "fps": 30, "width": W, "height": H,
         "fixes": {"tighten_takes": False, "audio_norm": False, "font_lock": True, "title_answer_endscreen": False},
         "segments": segs, "text": [], "sfx": [], "voiceover": [], "markers": [],
         "audio_target": {"lufs": -14, "lra_max": 9, "tp": -1}}
    (job / "edit/edl.json").write_text(json.dumps(e, indent=1))
    print(f"edl: {len(segs)} shots at {W}x{H}")


def render(mx, job, fmt, mp4):
    W, H = FRAMES[fmt]
    v = probe(mp4)
    check(f"render {fmt}: canvas {W}x{H}", (v["width"], v["height"]) == (W, H), f"{v['width']}x{v['height']}")
    tags709(f"render {fmt}", v)
    table = {}
    for i, name in enumerate(RENDER_CASES):
        o = json.loads((mx / "oracle" / f"{name}.json").read_text())
        centre = fmt == "vertical"  # a 16:9 source filled into 9:16 keeps only the centre bar (x 0.34-0.66)
        got = bars(mp4, t=i + 0.5, centre_only=centre)
        want = [o["bars"][2]] if centre else o["bars"]
        table[name] = {"render": got, "oracle": want,
                       "worst": compare(f"render {fmt} {name} vs {o['oracle']}", got, want, TOL[o["oracle"]])}
    (job / "out").mkdir(exist_ok=True)
    (job / f"out/colour-render-{fmt}.json").write_text(json.dumps(table, indent=1))


def main():
    cmd, mx = sys.argv[1], Path(sys.argv[2])
    if cmd == "oracle":
        oracle(mx)
    elif cmd == "proxies":
        proxies(mx, Path(sys.argv[3]))
    elif cmd == "edl":
        edl(mx, Path(sys.argv[3]), sys.argv[4])
    elif cmd == "render":
        render(mx, Path(sys.argv[3]), sys.argv[4], Path(sys.argv[5]))
    print(f"{cmd.upper()} {'FAIL (%d)' % len(fails) if fails else 'UNVERIFIED (%d)' % len(unverified) if unverified else 'PASS'}")
    sys.exit(1 if fails else 4 if unverified else 0)


if __name__ == "__main__":
    main()
