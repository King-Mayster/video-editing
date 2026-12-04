"""EDL -> new CapCut 9.x (macOS) draft. Deterministic template writer; no LLM ever touches draft JSON.

Failure modes, enumerated before the code. [G] = guarded here, [V] = checked by verify_draft.py,
[M] = only the creator opening the draft can prove it.

F1  Encrypted or foreign target/seed: a seed whose draft_info.json is opaque bytes (crypto) or not
    CapCut's schema. [G] seed must parse as JSON with new_version + platform.app_source == "cc".
F2  Missing per-segment aux refs: every video segment needs speeds, canvases, sound_channel_mappings,
    vocal_separations, material_animations in extra_material_refs; text needs material_animations.
    [G] template segment must carry them. [V] every ref resolves, required categories present.
F3  Microsecond rounding drift: per-segment rounding accumulates gaps/overlaps on the main track.
    [G] timeline positions are snapped to the 30 fps frame grid from one running frame counter, rounding
    half-frames up (Python round() is half-to-even and turned a 1.5 s shot at t=79.65 into 44 frames).
    [V] main track is gap-free and each segment is within 1 frame of the EDL.
F4  Paths with spaces / non-ASCII: [G] written as-is (JSON, ensure_ascii=False), never URL-encoded.
    [V] every material path exists on disk byte-for-byte.
F5  CapCut running during write: it rewrites drafts from memory. [G] refuse if `pgrep -x CapCut` finds a
    live process (exiting/zombie entries ignored), checked before and after the write.
F6  Draft not listed (registry): root_meta_info.json is CapCut's index and we never write it.
    [M] CapCut must pick the folder up on launch; if it does not, stop and ask the creator.
F7  Name collision: [G] refuse if the target folder exists; name must start with "AI – ".
F33 Clip gain above CapCut's ceiling: CapCut's clip volume tops out at 10.0 linear (+20 dB); 259 of the creator's own
    segments sit exactly at 10.0, none above. volume > 1 is written as they do it (segment volume = gain,
    last_nonzero_volume = gain). [G] clamp to 10.0 with a warning. [V] every talk segment's volume == EDL (clamped).
F8c Font re-downloaded into a new hash folder (CapCut cache cleared, font re-picked): [G] the path falls
    back to effect/<resource_id>/*/<same file name>, newest first.
F8b Per-job label font (style_overrides fonts.label.capcut, e.g. a heavy display face): same rules as F8 —
    copied verbatim from their own draft, cache file must exist [G], checked per text kind [V].
F8  Font not resolvable (text falls back to the system font): CapCut is app-sandboxed and only
    renders a library font from its own cache; a repo TTF, a TTF copied into the draft folder and an
    uncached library id (Anton 6807743423336944142) all fell back in spikes 1-3. [G] the font reference
    is copied from style.json `fonts.capcut`, itself mirrored from an app-authored draft (Oswald-Bold,
    preset 7182504807289065985); refuse if that cached file is missing. [V] path == style + exists.
F9  new_version too old/new: stale schema markers get "project is from an unusual path".
    [G] markers are copied from the plain app-authored draft with the highest new_version. [V] recorded.
F10 Mixed fps sources (23.976 / 59.94) on a 30 fps timeline: [G] source ranges stay in source
    seconds -> µs, timeline is frame-snapped; source in/out must lie inside the probed duration.
F11 Clips with 0-byte media or 0-byte sidecars (M01.XML): [G] refuse 0-byte media, warn on
    0-byte sidecars.
F12 Existing drafts modified: [G] sha256 every existing draft_info.json / draft_content.json and
    root_meta_info.json before and after, assert byte-identical. [V] re-checks against the snapshot.
F13 Media shown as "file inaccessible" (9.1+ reads draft_meta_info.draft_materials, 9.3 resolves
    local_material_id): [G] every file registered in draft_materials type 0 and linked by id.
F14 Timeline file ignored: 9.2.8+ reads Timelines/<main_timeline_id>/draft_info.json, root is a
    mirror. [G] both written, byte-identical, plus Timelines/project.json.
F15 EDL feature the writer cannot resolve: [G] refuse loudly rather than silently drop it.
F16 Library audio (music/sfx) not cached locally: CapCut resolves library audio by its cached mp3.
    [G] refuse if the path is missing or 0 bytes. [V] every audio path exists.
F17 Duck keyframes wrong: common_keyframes time_offset is on the SOURCE clock (source start +
    offset into the segment), not the timeline. [G] generated from one piecewise function, sorted,
    strictly increasing, inside the source range. [V] monotonic + inside range.
F18 Invented resource ids (transitions, text animations, LUT, music/sound templates): CapCut renders
    an unknown id as a no-op. [G] every id is harvested read-only from the creator's plain drafts; a name
    not found there is refused, never guessed.
F19 Transition on the last main segment, or longer than either neighbour: [G] refuse.
F20 LUT file missing (user-imported .cube under Resources/Lut): [G] refuse. [V] file exists.
F21 Overlay outside the main-track span: [G] refuse. (Two overlays overlapping used to be refused here; since M1 they are
    packed onto as many overlay tracks as they need.)
F22 Text animation longer than the text: [G] in/out durations clamped to 40% of the text each.
F23 Harvested exemplar carrying another song's state (beat grid, request ids): [G] blanked.
F24 SFX overlapping each other on one track: [G] greedy lane assignment across audio tracks.
F25 VO slot invisible in CapCut: an empty track may be dropped on load/save and has no position.
    [G] a timeline marker (top-level time_marks, the shape CapCut itself writes) at each slot start,
    titled with the label + length, plus an empty audio track named after the label. [V] markers
    present. [M] whether the named empty track survives the creator's save.
F26 VO slot not ducked: [G] VO spans join the duck spans, at the slot's own duck_music_db. [V] music
    gain inside every VO span equals base * duck_music_db.
F27 Recorded VO (vo_pending false): [G] written as local-file audio (the extract_music shape CapCut gives an
    imported mp3 in the creator's drafts, registered in draft_materials as metetype music) on an audio track named "VO";
    file must exist and src_in + dur fit inside it. [V] VO track segments == voiceover[] ±1 frame.
F28 VO slot outside the main track: [G] refuse.
F29 Rotated sources (phone/Sony vertical: coded 1920x1080 + rotation ±90): CapCut applies the file's
    rotation itself and stores DISPLAY dimensions (2160x3840) with segment rotation 0 (checked on
    8 rotated clips in the creator's drafts). [G] material width/height are display dims; segment rotation
    stays 0. [V] material dims == display dims of every file.
F30 Wrong or mid-clip rotation flag (job input/rotation_overrides.json: per-clip overrides and
    rotation_changes): CapCut applies the file flag and cannot be told otherwise. [G] refuse any segment
    using such a clip; the EDL must leave it out.
F32 Media that is an iCloud-evicted placeholder (Desktop "Media " folders): probing it starts a
    multi-GB download and hangs. [G] such files are refused here (media must be local); verify and
    clone never read them (flag check only).
A1  Append mode (EDL `append`: continue an existing AI – draft from `at`). `at` not on a main-track cut
    of the base: [G] refuse (a base main segment may not straddle `at` by more than 1 frame).
A2  Base content straddling `at` on other tracks: video/text [G] refuse; audio kept whole (its tail
    overlaps the continuation; reported); adjust/effect/filter [G] end moved to the new timeline end.
A3  Base or the creator's original modified: [G] output is always a NEW folder cloned from the base (fresh ids,
    clone_draft.clone_into); base tree + whole store hashed before/after. Output name != base name.
A4  The creator's part altered: [G] kept segments are copied unchanged, the creator's materials untouched (materials of
    dropped segments are left in place, unused). [V] --append: every kept segment and every material it
    references is byte-identical (canonical JSON) to the base; only straddling grade layers differ.
A5  Media registration: [G] new files appended to the creator's draft_materials type 0; the creator's entries kept; a clip they
    already registered (the creator's raw selects) is linked to THEIR entry, not registered twice. [V] linked.
A6  Schema markers: [G] the base's own (app-authored) markers kept; nothing re-seeded.
F31 Type-on SFX running long past the reveal (a 3.4 s typing loop under a 0.5 s Typewriter): the EDL
    has no SFX length. [G] an SFX a text card lists that starts with the card (same frame) is trimmed
    to the card's in-animation + tail (style text.type_sfx; a job's style_overrides may fix the length), with a 0.1 s fade-out; other SFX (e.g. an offset
    whoosh) play in full. [V] trimmed lengths match.

Short form (9:16 EDL, vlog-edit short mode):
F34 Canvas/scale mismatch: a 16:9 source on a 9:16 canvas at scale 1.0 is FIT (bars). [G] canvas_config from the EDL
    (ratio "9:16"); clip.scale = reframe.frame() fill × EDL scale. [V] canvas == EDL, every scale == helper ±1e-3.
F35 transform.x unit: half-canvas widths, positive = right (Tems Clip: 3.159 fill at -0.636; a 4.06 layer at 2.875 is
    only on-canvas in that unit). [G] from reframe.frame(). [V] == helper ±1e-3. [M] the spike's -1/0/+1 shots show the
    source's left edge / centre / right edge; the spike was opened 2026-10-01: lands correctly, no black bars.
F36 Emoji in a text (🌍 in the lockup) dropped or tofu: no text in any of the creator's drafts carries an emoji. [G] written
    as-is (UTF-16 range length counts the surrogate pair). [M] spike 2026-10-01: CapCut renders it in colour.
F37 Font not cached (CapCut 9.5 wiped its font cache 2026-10-01): same as F8, per kind, from the EDL's style. A bundled
    CapCut font (resource_id "") is written in the shape CapCut uses for SystemFont/en.ttf (fonts [], platform 0).
F39 HLG source on the timeline: [G] segment hdr_settings.mode 4 as CapCut writes on import (mode 1 = SDR; 12/12 HLG .mov in
    the creator's drafts). Talk route only for now: applying it to VO-led short mode would change the VO-short fixture draft. [V] checked.
F38 Photo material schema: [G] stills are `photo` materials copied from the video template with the fields the creator's
    an app-authored photo material carries (duration 10800 s, has_audio false) and registered as metetype photo.
    [V] photo materials exist on disk. [M] CapCut shows the still. Inset placement (segment rect) [G] refused (F15).
F40 Seed's vocal separation copied onto our clips: the audio template came from a segment of the creator's with Remove vocals on
    (choice 1, instruments_splitter); CapCut re-ran it on every clip of a VO-short test draft and played the VO with the voice removed.
    [G] every vocal_separations material is written neutral (choice 0, no production_path). [V] checked.
F41 Draft quieter than the render (VO-led short): render lifts the mix to audio_target, a draft has no master stage
    (VO-short test draft: -16.3 vs -13.9 LUFS). [G] bounce() the written draft, one gain (target - I) on every audible clip and
    volume keyframe. [V] verify_draft --render: bounce I within 1 dB of the render, each raw-over-VO within 1 dB.
F40b Seed's "Normalize loudness" (loudnesses.enable, target_loudness) or "Reduce noise" (realtime_denoises.is_denoise)
    copied onto our clips: CapCut would re-level or denoise every clip and silently undo F41's single gain. [G] every
    loudnesses material is written at the app default (enable false, target 0, no file/param/range), every
    realtime_denoises with is_denoise false. [V] checked per clip, like vocal separation.
F41b The master gain is silent about two things it cannot fix: a clip whose volume hits CapCut's 10.0 ceiling (the
    balance shifts) and a peak above audio_target.tp (CapCut has no limiter; gate-1 draft bounced +0.4 dBTP). [G] both
    are counted and printed as warnings and recorded in the snapshot (master.clamped, master.peak_over_tp).

Media staging (CapCut is app-sandboxed: it only opens media it holds a macOS security-scoped bookmark for, which its own
Import dialog creates per file/folder; the layers draft 2026-10-12 asked to relink 120/126 files although every path was
right, and a spike whose only clip was a hardlink under the drafts root opened with no prompt):
S1  Draft points at files outside CapCut's bookmarks: [G] every referenced file (segment src / capcut_src, stills, music,
    sfx, recorded VO) is staged under <drafts>/_media/<job>/<basename> as an APFS copy-on-write CLONE (clonefile(2): its
    own inode, no extra disk until a side changes) and the draft references the STAGED path. [V] sha256(staged) ==
    sha256(source), named per file, and the two never share an inode. [M] CapCut's standing bookmark for its drafts
    root covers _media (spike + layers v2, 2026-10-12: no relink prompt).
S2  Cross-volume or non-APFS source (external drive, other volume): clonefile fails EXDEV/ENOTSUP. [G] plain copy
    (bytes reported); a copy that fails (space, permissions) refuses.
S3  Spaces / em dash / non-ASCII in the basename: [G] kept verbatim (F4), never encoded.
S4  Same basename, different folders (pop.mp3 in two jobs), a foreign file, or an older twin under that name:
    [G] nothing under _media is ever unlinked or overwritten (only a half-written copy of our own on a failed copy).
    The sidecar _media/<job>/.staging.json records, per staged name, the source path and its size + mtime + sha256 at
    staging time. A plain name is reused only when the sidecar says it holds THIS source at its current size + mtime;
    any other occupant (another source, a foreign file, a hardlink made by hand) sends the file to a content name
    <stem>-<sha256 of the source, 8 hex><ext>; a content twin is shared only when the sidecar's sha256 matches the
    source's bytes; a content name holding anything else refuses.
S5  Source changed after staging (size or mtime differ from the sidecar): [G] the changed source is staged again under
    its content name; the older twin stays in place, because older drafts reference it by name (restaging in place would
    rewrite their media exactly like S11). stdout: "restaged N changed sources". Re-running is idempotent. [G] the
    pre-write store hash is taken BEFORE staging and a manifest of _media/<job> (name, inode, size, mode) before/after
    goes into the snapshot; a twin that vanished or changed inode counts as a store change (exit 3).
S6  Missing / 0-byte / iCloud-evicted source: F11 / F32 run on the ORIGINAL paths before anything is staged.
S7  <drafts>/_media unwritable or a plain file: [G] refuse. A symlink (an e2e / identity temp store mirrors the real
    store entry by entry, so writing through it would land in the real store): [G] media NOT staged, warned, the draft
    keeps the original paths (the pre-staging behaviour) — such a store is never opened by CapCut.
S8  Append mode: a clip the creator imported themselves already has a bookmark and A5 links our segment to THEIR registration.
    [G] files already in the base draft's draft_materials are not staged.
S9  --no-stage-media: the original paths, for spikes that test the bookmarks themselves.
S10 Mapping recorded: snapshot "staging" {dir, map, cloned, copied, restaged, bytes_copied, skipped} and one stdout line.
Overlapping overlays (M-series, 2026-10-13: the collage takeover sits UNDER part P6 while both run; per-graphic clips will overlap
all the time):
M1  Two overlays at the same time on one track: CapCut holds one segment per track per instant. [G] pack_overlays(): every
    overlay goes to a lane, one CapCut video track per lane; no overlaps -> one lane, the draft of before, byte-identical
    (identity fixtures). [V] per track: count, start frames, files, no overlap; every EDL overlay placed exactly once.
M2  Stacking drift between the two deliverables: render.py composites overlays in (z, t, EDL order), later on top; CapCut
    draws the higher track on top. [G] a segment's lane is strictly above the lane of every earlier-ordered overlay it
    overlaps in time, lowest such free lane otherwise; the EDL's optional `z` (default 0) lets a later-starting overlay sit
    underneath (styleA under P6). [V] verify recomputes the packing from the EDL and compares track membership exactly.
M3  Ties (same z, same start): EDL order, not id, because that is the render's stable sort; documented, deterministic.
M4  Overlap decided on the 30 fps frame grid (fr), the grid segments are placed on: abutting segments (a ends where b
    starts) share a lane; a sub-frame overlap counts as overlap only if it survives rounding. An overlay that rounds to
    0 frames is refused (render.plan would drop it while the draft carried an empty segment).
M6b verify in append mode: the base may already have overlay tracks of the creator's own; ours are the LAST n_lanes video
    tracks, never vtracks[1:]; the rect/alpha pairings take `mine` too.
M5  Lane count: unbounded by construction; reported per write (segments line). [M] CapCut's practical track limit untested
    beyond what the fixtures and the teaching job need.
M6  Append mode: new overlay tracks are appended after the base's tracks; A2 (base content straddling `at`) unchanged.
M7  verify's rect / alpha / volume checks assumed the single overlay track (vt[1]): [G] they pair draft segments with EDL
    overlays through the same packing (overlay_pairs), per lane.
S11 Source rewritten IN PLACE after staging (ffmpeg -y over input/<src>/b7-02.mp4, 2026-10-12 20:46): a hardlinked
    twin shares the inode and silently became the new file under the old draft (layers v2, 1.3 s overrun). [G] clones
    and copies have their own inode: the staged file cannot change when its source does. [V] verify compares sha256 of
    staged vs source and FAILS by name when they differ — until the draft is re-written from the new source (S5).
"""

import argparse
import copy
import errno
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import jsonschema
from reframe import fit_frame
from reframe import frame as reframe_frame
from reframe import rect_frame
import stylecfg
import userenv

SKILL = Path(__file__).resolve().parent.parent
REPO = userenv.REPO
DRAFTS = userenv.DRAFTS
CACHE = userenv.DRAFT_CACHE
PREFIX = "AI – "
FPS = 30
REQUIRED_VIDEO_REFS = ("speeds", "canvases", "sound_channel_mappings", "vocal_separations", "material_animations")
SPEECH_ROLES = {"talk", "hang", "reflection"}
DUCK_RAMP_S = 0.3
VO_LABEL = "VO – record here"
TYPE_SFX = {"fixed_s": None, "tail_s": 0.2}
MAX_CLIP_GAIN = 10.0
LIB_PER_USE = {"id", "name", "path", "duration", "request_id", "local_material_id", "wave_points", "type"}  # set per use by the writer
VOCAL_SEP_OFF = {"choice": 0, "enter_from": "", "final_algorithm": "", "production_path": "", "removed_sounds": [], "time_range": None}
LOUDNESS_OFF = {"enable": False, "file_id": "", "loudness_param": None, "target_loudness": 0.0, "time_range": None}  # F40b: app default (2209 of 2214 in the creator's drafts)
DENOISE_OFF = {"is_denoise": False}  # F40b: keep the model fields, switch the effect off
SEED_NEUTRAL = {"vocal_separations": VOCAL_SEP_OFF, "loudnesses": LOUDNESS_OFF, "realtime_denoises": DENOISE_OFF}
MASTER = {}  # F41: master gain written into a VO-led short draft (dB), for the snapshot


def bounce(j, out_wav):
    """What CapCut plays: every audible audio/video segment of draft j at its written volume, summed (no limiter).
    Returns (integrated LUFS, true peak dBTP). ponytail: volume keyframes, fades and speed are ignored (VO-led short
    drafts have none on audible audio); model them when a draft with ducked music needs this."""
    I = index(j)
    ins, graph, labs = [], [], []
    for t in j["tracks"]:
        for s in t["segments"] if t["type"] in ("audio", "video") else ():
            c, m = I.get(s["material_id"], (None, {}))
            if s.get("volume", 1.0) <= 0 or not m.get("path") or m.get("type") == "photo" or c not in ("audios", "videos"):
                continue
            src, k = s["source_timerange"], len(labs)
            ins += ["-ss", f"{src['start'] / 1e6:.6f}", "-t", f"{src['duration'] / 1e6:.6f}", "-i", m["path"]]
            graph.append(f"[{k}:a]aformat=sample_rates=48000:channel_layouts=stereo,volume={s['volume']},"
                         f"adelay={round(s['target_timerange']['start'] * 48000 / 1e6)}S:all=1[b{k}]")
            labs.append(f"[b{k}]")
    if not labs:
        return float("-inf"), float("-inf")
    graph.append(f"{''.join(labs)}amix=inputs={len(labs)}:normalize=0[o]")
    subprocess.run(["ffmpeg", "-v", "error", "-y", *ins, "-filter_complex", ";".join(graph), "-map", "[o]",
                    "-c:a", "pcm_s24le", str(out_wav)], check=True)
    r = subprocess.run(["ffmpeg", "-nostats", "-i", str(out_wav), "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True).stderr
    summ = r[r.rindex("Summary:"):]
    return (float(summ.split("I:")[1].split()[0]), float(summ.split("Peak:")[1].split()[0]))


def type_sfx_rule(edl_path):
    """F31 length rule: style.json text.type_sfx, overridden by the job's input/style_overrides.json
    (text.section_label.sfx_dur_s = fixed length, e.g. a 1.0 s habit)."""
    vs = REPO / "styles/vlog/style.json"  # absent in a talk-only install (H2): the writer's default rule
    rule = dict(json.loads(vs.read_text())["text"].get("type_sfx", TYPE_SFX) if vs.is_file() else TYPE_SFX)
    ov = Path(edl_path).resolve().parent.parent / "input/style_overrides.json"
    if ov.is_file():
        fixed = json.loads(ov.read_text()).get("text", {}).get("section_label", {}).get("sfx_dur_s")
        if fixed:
            rule["fixed_s"] = float(fixed)
    return {"fixed_s": rule.get("fixed_s"), "tail_s": rule.get("tail_s", 0.2)}


def die(msg, code=2):
    print(f"REFUSED: {msg}", file=sys.stderr)
    sys.exit(code)


def capcut_running():
    pids = subprocess.run(["pgrep", "-x", "CapCut"], capture_output=True, text=True, check=False).stdout.split()
    stats = [subprocess.run(["ps", "-o", "stat=", "-p", p], capture_output=True, text=True, check=False).stdout.strip() for p in pids]
    return any(st and not set(st) & {"E", "Z"} for st in stats)


def uid():
    return str(uuid.uuid4()).upper()


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def store_files(drafts, exclude=None):
    out = [drafts / "root_meta_info.json"]
    for d in sorted(drafts.iterdir()):
        if not d.is_dir() or d.name.startswith(".") or d == exclude:
            continue
        out += sorted(p for n in ("draft_info.json", "draft_content.json") for p in d.glob(f"**/{n}"))
    return [p for p in out if p.is_file()]


def hash_store(drafts, exclude=None):
    return {str(p): sha256(p) for p in store_files(drafts, exclude)}


def timeline_file(d):
    proj = d / "Timelines/project.json"
    if proj.is_file():
        nested = d / "Timelines" / json.loads(proj.read_text())["main_timeline_id"] / "draft_info.json"
        if nested.is_file():
            return nested
    return d / "draft_info.json"


def load_plain(p):
    try:
        raw = p.read_bytes()
        return json.loads(raw) if raw[:1] == b"{" else None
    except (OSError, ValueError):
        return None


def index(j):
    return {m["id"]: (c, m) for c, arr in j["materials"].items() if isinstance(arr, list) for m in arr if isinstance(m, dict) and "id" in m}


LABEL_FONT = {}
STYLE = {"name": "vlog", "short": False, "overrides": None}


merge_style = stylecfg.merge


def style_json():
    """The EDL style's style.json, with a short-form job's input/style_overrides.json merged over it (per-job text
    position / shadow, e.g. a talk style on a white wall). Long-form jobs keep reading the base file only."""
    # base (+ its layout for this canvas, routed EDLs only) + this machine's user layer (CapCut font blocks from its drafts)
    base = stylecfg.load(STYLE["name"], frame=STYLE.get("frame"))
    return merge_style(base, STYLE["overrides"]) if STYLE["short"] and STYLE["overrides"] else base


def route_style(edl):
    """The one rule for which writer a draft gets, shared by verify_draft: route (talk / short, any canvas) picks the short
    writer and loads that canvas's layout; an EDL without a route: by aspect, as before. talk: F39 gated to the talk route."""
    return {"name": Path(edl.get("style", "vlog")).name, "short": edl.get("route") in ("talk", "short") or edl["height"] > edl["width"],
            "frame": (edl["width"], edl["height"]) if edl.get("route") else None,
            "talk": any(x.get("role") == "talk" for x in edl["segments"])}


def text_shadow(kind):
    """CapCut text shadow. A short-form style text spec with shadow_alpha decides it (0 = none, the creator's no-shadow look);
    the values follow the creator's own soft-shadow drafts (measured: alpha 0.379, diffuse 0.0155, distance 5,
    smoothing = diffuse x 18). shadow_px 0 = no shadow, as the render draws it. Otherwise without shadow_alpha: the writer's
    long-standing default (alpha 0.9, diffuse 0.025)."""
    spec = style_json()["text"].get(kind, {}) if STYLE["short"] else {}
    if spec.get("shadow_px") == 0 and "shadow_alpha" not in spec:
        spec = spec | {"shadow_alpha": 0.0}
    if "shadow_alpha" not in spec:
        return None
    c = spec.get("capcut_shadow", {})
    return {"alpha": float(spec["shadow_alpha"]), "diffuse": c.get("diffuse", 0.0155), "distance": c.get("distance", 5.0),
            "angle": c.get("angle", -45.0)}


HEAVY = ("bold", "black", "heavy")


def text_bold(kind, font_title):
    """CapCut's bold toggle (synthetic emboldening) per text. A short-route kind whose style names a weight (variation) gets it
    only for Bold/ExtraBold/Black, and not when the CapCut font is already a heavy cut (CapCutSansText-Bold): Medium /
    SemiBold stay regular. No variation (vlog kinds, older styles): every title kind is bold, as before."""
    v = (style_json()["text"].get(kind, {}) if STYLE["short"] else {}).get("variation")
    if v is None:
        return kind != "context-line"
    return v.lower() in ("bold", "extrabold", "black") and not any(h in (font_title or "").lower() for h in HEAVY)


def capcut_font(kind=None):
    """Font lock from the EDL style's style.json (vlog: Oswald-Bold), or its fonts.capcut_kinds[kind]; a job's
    style_overrides fonts.label.capcut replaces it for the kinds it lists."""
    f = LABEL_FONT.get("capcut") if kind in LABEL_FONT.get("applies_to", []) else None
    # per-kind lock (e.g. Rubik Bold for the headline kinds), copied verbatim from a draft of the creator's (F8b rules)
    f = f or style_json()["fonts"].get("capcut_kinds", {}).get(kind) or style_json()["fonts"]["capcut"]
    p = Path(f["path"]).expanduser()
    if not p.is_file():
        found = sorted(p.parent.parent.glob(f"*/{p.name}"), key=lambda q: q.stat().st_mtime)
        if found:
            p = found[-1]
    return f | {"path": str(p)}


def label_font_rule(edl_path):
    ov = Path(edl_path).resolve().parent.parent / "input/style_overrides.json"
    return json.loads(ov.read_text()).get("fonts", {}).get("label", {}) if ov.is_file() else {}


def plain_drafts(drafts, name=None):
    cands = [drafts / name] if name else [d for d in drafts.iterdir() if d.is_dir() and not d.name.startswith((".", PREFIX))]
    plain = []
    for d in cands:
        j = load_plain(timeline_file(d))
        if j and j.get("new_version") and j.get("platform", {}).get("app_source") == "cc":
            plain.append((tuple(int(x) for x in j["new_version"].split(".")), timeline_file(d).stat().st_mtime, d, j))
    return [(d, j) for *_, d, j in sorted(plain, key=lambda x: x[:2], reverse=True)]


def find_seed(drafts, name=None):
    for d, j in plain_drafts(drafts, name):
        I = index(j)
        vseg = tseg = None
        for t in j["tracks"]:
            for s in t["segments"]:
                c, m = I.get(s["material_id"], (None, None))
                refs = {I[r][0] for r in s.get("extra_material_refs", []) if r in I}
                if (
                    t["type"] == "video"
                    and c == "videos"
                    and m["type"] == "video"
                    and not vseg
                    and s["speed"] == 1.0
                    and not s.get("common_keyframes")
                    and set(REQUIRED_VIDEO_REFS) <= refs
                    and not refs & {"transitions", "effects", "audio_fades"}
                ):
                    vseg = (t, s, m)
                if t["type"] == "text" and c == "texts" and not tseg and "material_animations" in refs:
                    tseg = (t, s, m)
        meta = d / "draft_meta_info.json"
        if vseg and tseg and meta.is_file():
            return d, j, I, vseg, tseg, json.loads(meta.read_text())
    die("no plain app-authored CapCut draft with a usable video + text segment to seed from (F1/F9)")


def cc_anim(x, k):
    """CapCut animation name for a text's anim_in/anim_out. Short-form EDLs carry the style's semantic names
    (typewriter), mapped through style.json capcut.anim; null there = no CapCut anim (F18)."""
    a = x.get(f"anim_{k}")
    return style_json()["capcut"]["anim"].get(a) if STYLE["short"] and a else a


def local_sfx(x):
    """Short form: an SFX file from the job (input/sfx) with no CapCut library id is imported audio, like the creator's
    Mario Kart mp3 (extract_music), not a library sound."""
    return STYLE["short"] and not x.get("capcut_resource_id")


def lut_file(m):
    return Path(m.get("path", "").split(";")[0])


def harvest(drafts, edl):
    """Read-only: exemplar materials/segments for every resource the EDL names (F18)."""
    want_tr = {x["name"] for x in edl.get("transitions", [])}
    want_an = {(k, cc_anim(x, k)) for x in edl.get("text", []) for k in ("in", "out") if cc_anim(x, k)}
    grade = edl.get("grade") or {}
    want = {"music": bool(edl.get("music")), "sound": any(not local_sfx(x) for x in edl.get("sfx", [])), "adjust": bool(grade)}
    want["extract_music"] = any(not v["vo_pending"] for v in edl.get("voiceover", [])) or any(map(local_sfx, edl.get("sfx", [])))
    tr, an, audio, adjust, lut = {}, {}, {}, None, None
    for _, j in plain_drafts(drafts):
        I = index(j)
        for m in j["materials"].get("transitions", []):
            if m.get("name") in want_tr and (m["name"] not in tr or (m["effect_id"] == m["resource_id"] != tr[m["name"]]["effect_id"])):
                tr[m["name"]] = m
        for m in j["materials"].get("material_animations", []):
            for a in m.get("animations", []):
                k = (a.get("type"), a.get("name"))
                if k in want_an and (k not in an or (a["id"] == a["resource_id"] != an[k]["id"])):
                    an[k] = a
        for m in j["materials"].get("effects", []):
            if (
                grade
                and not lut
                and m.get("type") == "lut"
                and lut_file(m).name == grade.get("lut_name")
                and lut_file(m).is_file()
                and m.get("resource_id") == (grade.get("capcut_lut_effect_id") or m.get("resource_id"))
            ):
                lut = m
        for t in j["tracks"]:
            for s in t["segments"]:
                c, m = I.get(s["material_id"], (None, None))
                if not all(r in I for r in s.get("extra_material_refs", [])):
                    continue
                refs = [I[r] for r in s["extra_material_refs"]]
                if (
                    t["type"] == "audio"
                    and c == "audios"
                    and m["type"] in ("music", "sound", "extract_music")
                    and m["type"] not in audio
                    and not s.get("common_keyframes")
                    and {"speeds", "sound_channel_mappings", "vocal_separations"} <= {x[0] for x in refs}
                ):
                    audio[m["type"]] = (t, s, m, refs)
                if t["type"] == "adjust" and c == "placeholders" and not adjust:
                    adjust = (t, s, m)
        audio_ok = all(audio.get(k) for k in ("music", "sound", "extract_music") if want[k])
        if want_tr <= tr.keys() and want_an <= an.keys() and audio_ok and (not want["adjust"] or (adjust and lut)):
            break
    missing = sorted(want_tr - tr.keys()) + [f"{k} anim {n}" for k, n in sorted(want_an - an.keys())]
    missing += [f"{k} template" for k in ("music", "sound", "extract_music") if want[k] and k not in audio]
    if want["adjust"] and not adjust:
        missing.append("adjustment-layer template")
    if want["adjust"] and not lut:
        missing.append(f"LUT {grade.get('lut_name')} ({grade.get('capcut_lut_effect_id')}) with its .cube on disk (F20)")
    if missing:
        die(f"not found in your CapCut drafts, refusing to invent ids: {', '.join(missing)} (F18)")
    return {"transitions": tr, "anims": an, "audio": audio, "adjust": adjust, "lut": lut}


def probe(p):
    r = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,width,height,avg_frame_rate,color_transfer:stream_side_data=rotation",
            "-of",
            "json",
            str(p),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    j = json.loads(r.stdout)
    v = next((s for s in j["streams"] if s["codec_type"] == "video"), None)
    out = {"duration": float(j["format"].get("duration") or 0), "has_audio": any(s["codec_type"] == "audio" for s in j["streams"])}
    if v:
        n, d = v["avg_frame_rate"].split("/")
        rot = next((int(x["rotation"]) for x in v.get("side_data_list", []) if "rotation" in x), 0)
        w, h = (v["height"], v["width"]) if rot % 180 else (v["width"], v["height"])
        out |= {"width": w, "height": h, "rotation": rot, "fps": float(n) / float(d) if float(d or 0) else 0.0}
        if v.get("color_transfer") == "arib-std-b67":
            out["hlg"] = True
    return out


def dataless(p):
    """iCloud-evicted placeholder (Desktop/Documents sync): reading it triggers a download."""
    try:
        return bool(os.stat(p).st_flags & 0x40000000)
    except OSError:
        return False


def us(sec):
    return round(sec * 1_000_000)


def frame_us(f):
    return round(f * 1_000_000 / FPS)


def fr(sec):
    return math.floor(sec * FPS + 0.5 + 1e-9)


def db(x):
    return 10 ** (x / 20)


def hex_rgb(h):
    return [int(h[i : i + 2], 16) / 255 for i in (1, 3, 5)]


def seg_len(s):
    return (s["end"] - s["start"]) / s.get("speed", 1.0)


def check_edl(edl):
    jsonschema.validate(edl, json.loads((SKILL / "schemas/edl.schema.json").read_text()))
    main = sorted([s for s in edl["segments"] if s["track"] == "main"], key=lambda s: s["t"])
    over = sorted([s for s in edl["segments"] if s["track"] == "overlay"], key=lambda s: s["t"])
    if not main:
        die("EDL has no main-track segments")
    pos = 0.0
    for s in main + over:
        if s["end"] <= s["start"]:
            die(f"segment {s['id']} has end <= start")
    for s in main:
        if abs(s["t"] - pos) > 0.001:
            die(f"main track not gap-free at segment {s['id']}: t={s['t']} expected {pos:.3f} (F3)")
        pos += seg_len(s)
    over = sorted(over, key=lambda s: (s.get("z", 0), s["t"]))  # composite order (M2/M3); overlaps are packed, not refused (M1)
    for s in over:
        if s["t"] + seg_len(s) > pos + 0.001:
            die(f"overlay {s['id']} runs past the main track end {pos:.3f}s (F21)")
        if fr(s["t"] + seg_len(s)) <= fr(s["t"]):
            die(f"overlay {s['id']} is shorter than one frame on the 30 fps grid: the render would drop it, the draft would carry a 0 µs segment (M4)")
    ids = [s["id"] for s in main]
    for x in edl.get("transitions", []):
        if x["after"] not in ids[:-1]:
            die(f"transition after {x['after']}: not a main segment with a successor (F19)")
        i = ids.index(x["after"])
        if x["dur"] > min(seg_len(main[i]), seg_len(main[i + 1])):
            die(f"transition after {x['after']} ({x['dur']}s) is longer than a neighbour (F19)")
    for s in main + over:
        if s.get("rect") and not (STYLE["short"] and s.get("still")):
            die(f"segment {s['id']}: inset placement (rect) is built for short-form stills only (F38/F15)")
    for v in edl.get("voiceover", []):
        if not v["vo_pending"] and not (v.get("path") and Path(v["path"]).is_file() and Path(v["path"]).stat().st_size):
            die(f"voiceover {v['id']}: recorded VO file missing or empty: {v.get('path')} (F27)")
        if v["t"] + v["dur"] > pos + 0.001:
            die(f"voiceover {v['id']} runs past the main track end {pos:.3f}s (F28)")
    sfx_ids = {x["id"] for x in edl.get("sfx", [])}
    for x in edl.get("text", []):
        if set(x.get("sfx", [])) - sfx_ids:
            die(f"text {x['id']} references unknown sfx {sorted(set(x['sfx']) - sfx_ids)}")
    return main, over


def pack_overlays(over):
    """M1-M4: lane per overlay (0-based), `over` in composite order (z, t, EDL order). A segment takes the lowest lane that
    holds nothing overlapping it in time AND lies above every earlier-ordered overlay it overlaps, so CapCut (higher track =
    on top) stacks exactly as the render. No overlaps -> every segment in lane 0."""
    lanes, out = [], []
    for s in over:
        f0, f1 = fr(s["t"]), fr(s["t"] + seg_len(s))
        hit = lambda segs: any(a < f1 and f0 < b for a, b in segs)
        floor = max((L for L, segs in enumerate(lanes) if hit(segs)), default=-1) + 1
        L = next((L for L in range(floor, len(lanes)) if not hit(lanes[L])), None)
        if L is None:
            lanes.append([])
            L = len(lanes) - 1
        lanes[L].append((f0, f1))
        out.append(L)
    return out


def check_rotation(edl_path, segs):
    p = Path(edl_path).resolve().parent.parent / "input/rotation_overrides.json"
    if not p.is_file():
        return
    o = json.loads(p.read_text())
    bad_clips = {k for k in o if not k.startswith("_") and k != "rotation_changes"} | set(o.get("rotation_changes", []))
    hits = sorted(
        {
            f"{s['id']}:{Path(s['src']).stem}"
            for s in segs
            if (s.get("clip") or Path(s["src"]).stem) in bad_clips or Path(s["src"]).stem in bad_clips
        }
    )
    if hits:
        die(
            f"segments use clips whose rotation flag is wrong or changes mid-clip ({p}); CapCut applies the file flag "
            f"and would show them sideways — drop them from the EDL: {', '.join(hits)} (F30)"
        )


def check_media(segs):
    info, warns = {}, []
    for s in segs:
        p = Path(s["src"])
        if p in info:
            continue
        if not p.is_file() or p.stat().st_size == 0:
            die(f"media missing or 0 bytes: {p} (F11)")
        if dataless(p):
            die(f"media is an iCloud placeholder, not local: {p} — download it first (F32)")
        for x in p.parent.glob(p.stem + "M01.XML"):
            if x.stat().st_size == 0:
                warns.append(f"0-byte sidecar {x}")
        info[p] = probe(p) | {"size": p.stat().st_size, "still": bool(s.get("still"))}
    for s in segs:
        m = info[Path(s["src"])]
        if m["still"]:
            continue
        if s["end"] > m["duration"] + 0.001:
            die(f"segment {s['id']} ends at {s['end']} but {s['src']} is {m['duration']:.3f}s (F10)")
        if s.get("volume", 1.0) > MAX_CLIP_GAIN:
            warns.append(f"segment {s['id']} volume {s['volume']:.2f} clamped to CapCut max {MAX_CLIP_GAIN} (+20 dB) (F33)")
        if abs(m["fps"] - FPS) > 0.01:
            warns.append(f"{Path(s['src']).name} is {m['fps']:.3f} fps on a {FPS} fps timeline (F10)")
    return info, sorted(set(warns))


def check_audio(edl):
    info = {}
    for x in edl.get("music", []) + edl.get("sfx", []):
        p = Path(x.get("path") or "")
        if not p.is_file() or p.stat().st_size == 0:
            die(f"{x['id']}: library audio not cached at {p} — open it once in CapCut to download (F16)")
        info[x["id"]] = probe(p)["duration"]
    for v in edl.get("voiceover", []):
        if not v["vo_pending"]:
            info[v["id"]] = probe(v["path"])["duration"]
            if v.get("src_in", 0.0) + v["dur"] > info[v["id"]] + 0.05:
                die(
                    f"voiceover {v['id']}: src_in+dur {v.get('src_in', 0.0) + v['dur']:.2f}s exceeds {v['path']} ({info[v['id']]:.2f}s) (F27)"
                )
    for x in edl.get("music", []):
        if x["src_in"] + x["dur"] > info[x["id"]] + 0.05:
            die(f"music {x['id']}: src_in+dur {x['src_in'] + x['dur']:.2f}s exceeds the track ({info[x['id']]:.2f}s)")
    return info


def duck_curve(spans, base, t0, t1):
    """Piecewise-linear gain on the timeline: base, ramping over DUCK_RAMP_S to each span's ducked gain."""

    def v(T):
        g = base
        for a, b, duck in spans:
            if a <= T <= b:
                g = min(g, duck)
            elif a - DUCK_RAMP_S < T < a:
                g = min(g, base + (duck - base) * (T - (a - DUCK_RAMP_S)) / DUCK_RAMP_S)
            elif b < T < b + DUCK_RAMP_S:
                g = min(g, duck + (base - duck) * (T - b) / DUCK_RAMP_S)
        return g

    inner = {round(x, 6) for a, b, _ in spans for x in (a - DUCK_RAMP_S, a, b, b + DUCK_RAMP_S)}
    pts = sorted({round(t0, 6), round(t1, 6)} | {x for x in inner if t0 < x < t1 and fr(x) < fr(t1)})
    return [(T, v(T)) for T in pts]


def build_content(j, mats, tracks, edl, main, over, media, audio_dur, seed, ex, at):
    """Add the EDL's segments/text/audio/grade/VO to j (times already absolute). Returns (j, draft_materials entries)."""
    _, _, SI, (vt, vs, vm), (tt, ts, tm), _ = seed
    total = 0

    def add(cat, m, **over_):
        if cat in SEED_NEUTRAL:  # F40/F40b: never inherit a seed's Remove-vocals / Normalize-loudness / Reduce-noise state
            over_ = SEED_NEUTRAL[cat] | over_
        m = copy.deepcopy(m) | {"id": uid()} | over_
        mats.setdefault(cat, []).append(m)
        return m["id"]

    def track(tmpl, segs, **over_):
        t = copy.deepcopy({k: v for k, v in tmpl.items() if k != "segments"}) | {"id": uid(), "segments": segs} | over_
        for s in segs:
            s["track_render_index"] = len(tracks)
        tracks.append(t)

    reg, local = [], {}
    for p, m in media.items():
        rid = uid()
        local[p] = rid
        reg.append(
            {
                "ai_group_type": "",
                "create_time": -1,
                "duration": us(m["duration"]),
                "enter_from": 0,
                "extra_info": p.name,
                "file_Path": str(p),
                "height": m["height"],
                "id": rid,
                "import_time": -1,
                "import_time_ms": -1,
                "item_source": 1,
                "material_color_tag": "",
                "md5": "",
                "metetype": "video",
                "roughcut_time_range": {"duration": us(m["duration"]), "start": 0},
                "sub_time_range": {"duration": -1, "start": -1},
                "type": 0,
                "width": m["width"],
            }
        )
        if m.get("still"):
            reg[-1].update(duration=5_000_000, metetype="photo", roughcut_time_range={"duration": -1, "start": -1})

    vids = {}
    for p, m in media.items():
        vids[p] = add(
            "videos",
            vm,
            unique_id="",
            path=str(p),
            media_path="",
            duration=us(m["duration"]),
            width=m["width"],
            height=m["height"],
            has_audio=m["has_audio"],
            material_name=p.name,
            local_material_id=local[p],
            origin_material_id="",
            request_id="",
            local_id="",
            crop_ratio="free",
            crop_scale=1.0,
            crop={
                "upper_left_x": 0.0,
                "upper_left_y": 0.0,
                "upper_right_x": 1.0,
                "upper_right_y": 0.0,
                "lower_left_x": 0.0,
                "lower_left_y": 1.0,
                "lower_right_x": 1.0,
                "lower_right_y": 1.0,
            },
        )
        if m.get("still"):
            next(x for x in mats["videos"] if x["id"] == vids[p]).update(type="photo", duration=10_800_000_000, has_audio=False)

    trans = {x["after"]: x for x in edl.get("transitions", [])}

    def video_seg(s, f0, f1, render_index):
        speed = s.get("speed", 1.0)
        dur = frame_us(f1) - frame_us(f0)
        refs = []
        for r in vs["extra_material_refs"]:
            c, m = SI[r]
            ov = {"speed": speed, "curve_speed": None} if c == "speeds" else {"animations": []} if c == "material_animations" else {}
            if c == "canvases" and s.get("fit"):  # shape of the canvas_blur in an app-authored draft
                ov = {"type": "canvas_blur", "blur": 0.0625, "color": "", "image": ""}
            refs.append(add(c, m, **ov))
        if s["id"] in trans:
            x = trans[s["id"]]
            refs.insert(2, add("transitions", ex["transitions"][x["name"]], duration=us(x["dur"])))
        g = copy.deepcopy(vs)
        scale, vol = s.get("scale", 1.0), min(s.get("volume", 1.0), MAX_CLIP_GAIN)
        g.update(
            id=uid(),
            material_id=vids[Path(s["src"])],
            extra_material_refs=refs,
            speed=speed,
            volume=vol,
            last_nonzero_volume=vol or 1.0,
            source_timerange={"start": us(s["start"]), "duration": round(dur * speed)},
            target_timerange={"start": frame_us(f0), "duration": dur},
            render_index=render_index,
            common_keyframes=[],
            keyframe_refs=[],
            visible=True,
            group_id="",
            raw_segment_id="",
            uniform_scale={"on": True, "value": scale},
        )
        if STYLE["short"] and STYLE.get("talk") and media[Path(s["src"])].get("hlg") and isinstance(g.get("hdr_settings"), dict):
            # F39 HLG source (iPhone HDR): CapCut itself tags its segments hdr_settings mode 4 on import (12/12 HLG .mov in
            # the creator's drafts; SDR clips mode 1). The template's mode 1 made CapCut read the HLG take as SDR. Source untouched.
            g["hdr_settings"] = dict(g["hdr_settings"], mode=4)
        tx = ty = 0.0
        if STYLE["short"] and s.get("rect"):  # logo sticker: photo at its rect (reframe.rect_frame, same numbers as render)
            m = media[Path(s["src"])]
            fr_ = rect_frame(m["width"], m["height"], edl["width"], edl["height"], s["rect"])
            scale, tx, ty = fr_["capcut_scale"], fr_["capcut_x"], fr_["capcut_y"]
            g["uniform_scale"] = {"on": True, "value": scale}
        elif STYLE["short"]:
            m = media[Path(s["src"])]
            fr_ = reframe_frame(m["width"], m["height"], edl["width"], edl["height"], scale, s.get("reframe_x", 0.0))
            if s.get("fit"):  # CapCut 1.0 = contain; a fit number k scales it k×, reframe_x picks the visible part
                fr_ = fit_frame(m["width"], m["height"], edl["width"], edl["height"], 1.0 if s["fit"] is True else float(s["fit"]),
                                s.get("reframe_x", 0.0))
            scale, tx = fr_["capcut_scale"], fr_["capcut_x"]
            g["uniform_scale"] = {"on": True, "value": scale}
        g["clip"] = {
            "scale": {"x": scale, "y": scale},
            "rotation": 0.0,
            "transform": {"x": tx, "y": ty},
            "flip": {"vertical": False, "horizontal": False},
            "alpha": 1.0,
        }
        return g

    segs, frame = [], fr(at)
    for s in main:
        f1 = fr(s["t"] + seg_len(s))
        segs.append(video_seg(s, frame, f1, 0))
        frame = f1
    main_end = frame_us(frame)
    if at:
        for g in segs:
            g["track_render_index"] = 0
        tracks[0]["segments"] += segs
    else:
        track(vt, segs, flag=0, attribute=0)
    if over:
        lane = pack_overlays(over)
        for L in range(max(lane) + 1):  # one CapCut video track per lane; a single lane is the draft of before (M1)
            track(vt, [video_seg(s, fr(s["t"]), fr(s["t"] + seg_len(s)), L + 1) for s, l in zip(over, lane) if l == L], flag=2, attribute=0)
    total = main_end

    tsegs = []
    sfx_t = {x["id"]: x["t"] for x in edl.get("sfx", [])}
    type_on = {}
    for i, x in enumerate(edl.get("text", [])):
        color, size, txt = x.get("color", "#F5CE0A"), float(x.get("size", 15)), x["content"] + (f"\n{x['sub']}" if x.get("sub") else "")
        title = x["kind"] != "context-line"
        cf = capcut_font(x["kind"])
        font = {"path": cf["path"], "id": cf["resource_id"]}
        stroke = (style_json()["text"].get(x["kind"], {}) if STYLE["short"] else {}).get("stroke_px")
        style = {
            "fill": {"content": {"solid": {"color": hex_rgb(color)}, "render_type": "solid"}},
            "range": [0, len(txt.encode("utf-16-le")) // 2],
            "size": size,
            "bold": text_bold(x["kind"], cf["title"]),
            "useLetterColor": True,
            "font": font,
        }
        tsh = text_shadow(x["kind"])
        if tsh is not None:
            title = title and tsh["alpha"] > 0
        if title:
            sh_ = tsh or {"diffuse": 0.025, "angle": -45, "distance": 5.0, "alpha": 0.9}
            style["shadows"] = [
                {
                    "diffuse": sh_["diffuse"],
                    "angle": sh_["angle"],
                    "distance": sh_["distance"],
                    "alpha": sh_["alpha"],
                    "content": {"solid": {"color": [0, 0, 0]}, "render_type": "solid"},
                }
            ]
        m = copy.deepcopy(tm)
        m.update(
            id=uid(),
            content=json.dumps({"styles": [style], "text": txt}, ensure_ascii=False),
            text_color=color.lower(),
            font_size=size,
            font_path=font["path"],
            font_resource_id=font["id"],
            font_source_platform=cf["source_platform"],
            font_id="",
            font_name="",
            font_title="none",
            has_shadow=title,
            shadow_color="#000000",
            shadow_alpha=tsh["alpha"] if tsh else 0.9,
            shadow_distance=tsh["distance"] if tsh else 5.0,
            shadow_angle=tsh["angle"] if tsh else -45.0,
            **({"shadow_smoothing": round(tsh["diffuse"] * 18, 4)} if tsh else {}),
            # a style that states stroke_px decides the border alone (0 = none); else the vlog rule: context lines bordered
            border_color=("#000000" if stroke else "") if stroke is not None else "" if title else "#000000",
            border_width=0.08,
            alignment={"left": 0, "center": 1, "right": 2}[x.get("align", "center")],
            recognize_task_id="",
            group_id="",
            fonts=(
                []
                if not font["id"]
                else [
                    {
                        "id": uid(),
                        "resource_id": font["id"],
                        "third_resource_id": "",
                        "category_id": cf["category_id"],
                        "category_name": cf["category_name"],
                        "source_platform": cf["source_platform"],
                        "path": font["path"],
                        "effect_id": font["id"],
                        "title": cf["title"],
                        "team_id": "",
                        "file_uri": "",
                        "request_id": "",
                    }
                ]
            ),
        )
        mats["texts"].append(m)
        f0, f1 = fr(x["t"]), fr(x["t"] + x["dur"])
        cap = round((frame_us(f1) - frame_us(f0)) * 0.4)
        anims = []
        for k in ("in", "out"):
            if cc_anim(x, k):
                a = copy.deepcopy(ex["anims"][(k, cc_anim(x, k))])
                a.update(start=0, duration=min(a["duration"] or 500000, cap), request_id="")
                anims.append(a)
                if k == "in":
                    for sid in x.get("sfx", []):
                        if fr(sfx_t[sid]) == fr(x["t"]):
                            type_on[sid] = TYPE_SFX["fixed_s"] or a["duration"] / 1e6 + TYPE_SFX["tail_s"]
        anim_ref = next(r for r in ts["extra_material_refs"] if SI[r][0] == "material_animations")
        g = copy.deepcopy(ts)
        g.update(
            id=uid(),
            material_id=m["id"],
            extra_material_refs=[add("material_animations", SI[anim_ref][1], animations=anims)],
            target_timerange={"start": frame_us(f0), "duration": frame_us(f1) - frame_us(f0)},
            render_index=14000 + i,
            common_keyframes=[],
            keyframe_refs=[],
            visible=True,
            group_id="",
            raw_segment_id="",
            uniform_scale={"on": True, "value": 1.0},
        )
        g["clip"] = {
            "scale": {"x": 1.0, "y": 1.0},
            "rotation": 0.0,
            "transform": {"x": float(x.get("x", 0.0)), "y": float(x.get("y", 0.0))},
            "flip": {"vertical": False, "horizontal": False},
            "alpha": 1.0,
        }
        tsegs.append(g)
        total = max(total, frame_us(f1))
    if tsegs and STYLE["short"]:
        for kind in dict.fromkeys(x["kind"] for x in edl["text"]):
            track(tt, [g for g, x in zip(tsegs, edl["text"]) if x["kind"] == kind], name=kind, is_default_name=False)
    elif tsegs:
        track(tt, tsegs)

    if edl.get("grade"):
        adj_track, aseg, am = ex["adjust"]
        g = copy.deepcopy(aseg)
        g.update(
            id=uid(),
            material_id=add("placeholders", am, name="Adjust1"),
            extra_material_refs=[add("effects", ex["lut"], value=float(edl["grade"].get("intensity", 1.0)))],
            target_timerange={"start": frame_us(fr(at)), "duration": main_end - frame_us(fr(at))},
            render_index=0,
            common_keyframes=[],
            keyframe_refs=[],
            group_id="",
            raw_segment_id="",
        )
        track(adj_track, [g])

    def audio_seg(kind, x, name, t0, src_in, dur_s, file_dur, vol, extra, fades=None, keyframes=()):
        _, aseg, am, arefs = ex["audio"][kind]
        mid = add(
            "audios", am, name=name, path=x["path"], duration=us(file_dur), request_id="", local_material_id="", wave_points=[], **extra
        )
        refs = []
        for c, m in arefs:
            if c == "audio_fades":
                continue
            ov = {"speed": 1.0, "curve_speed": None} if c == "speeds" else {}
            if c == "beats":
                ov = {
                    "user_beats": [],
                    "enable_ai_beats": False,
                    "ai_beats": {**(m.get("ai_beats") or {}), "beats_url": "", "beats_path": "", "melody_url": "", "melody_path": ""},
                }
            refs.append(add(c, m, **ov))
        if fades:
            refs.insert(
                2,
                add(
                    "audio_fades",
                    {"type": "audio_fade", "fade_type": 0, "fade_in_duration": us(fades[0]), "fade_out_duration": us(fades[1])},
                ),
            )
        f0, f1 = fr(t0), fr(t0 + dur_s)
        d = frame_us(f1) - frame_us(f0)
        kfs = []
        if keyframes:
            kfs = [
                {
                    "id": uid(),
                    "material_id": "",
                    "property_type": "KFTypeVolume",
                    "keyframe_list": [
                        {
                            "id": uid(),
                            "curveType": "Line",
                            "time_offset": us(src_in) + min(round((T - t0) * 1e6), d),
                            "left_control": {"x": 0.0, "y": 0.0},
                            "right_control": {"x": 0.0, "y": 0.0},
                            "values": [g],
                            "string_value": "",
                            "graphID": "",
                        }
                        for T, g in keyframes
                    ],
                }
            ]
        g = copy.deepcopy(aseg)
        g.update(
            id=uid(),
            material_id=mid,
            extra_material_refs=refs,
            speed=1.0,
            volume=vol,
            last_nonzero_volume=1.0,
            source_timerange={"start": us(src_in), "duration": d},
            target_timerange={"start": frame_us(f0), "duration": d},
            render_index=0,
            common_keyframes=kfs,
            keyframe_refs=[],
            visible=True,
            group_id="",
            raw_segment_id="",
        )
        return g, frame_us(f1)

    speech = [(s["t"], s["t"] + seg_len(s)) for s in main if s.get("role") in SPEECH_ROLES and s.get("volume", 1.0) > 0]
    vo = edl.get("voiceover", [])
    lib = {}
    idx_path = CACHE / "capcut-library.json"
    if idx_path.is_file():
        lib = {i.get("music_id") or i.get("effect_id"): i["name"] for i in json.loads(idx_path.read_text())["items"]}
    for x in edl.get("music", []):
        base = db(x.get("gain_db", 0.0))
        duck = x.get("duck_under_speech_db")
        spans = [(a, b, base * db(duck)) for a, b in speech] if duck is not None else []
        spans += [(v["t"], v["t"] + v["dur"], base * db(v.get("duck_music_db", -15.0))) for v in vo]
        kf = duck_curve(spans, base, x["t"], x["t"] + x["dur"]) if spans else ()
        mid = x.get("capcut_music_id") or ""
        g, end = audio_seg(
            "music",
            x,
            lib.get(mid, Path(x["path"]).stem),
            x["t"],
            x["src_in"],
            x["dur"],
            audio_dur[x["id"]],
            kf[0][1] if kf else base,
            {"music_id": mid, "category_name": "", "category_id": ""},
            fades=(x.get("fade_in", 0.0), x.get("fade_out", 0.0)),
            keyframes=kf,
        )
        track(ex["audio"]["music"][0], [g])
        total = max(total, end)
    local_audio = {}
    imported = {"music_id": "", "category_name": "local", "category_id": ""}
    lanes = {}
    for x in sorted(edl.get("sfx", []), key=lambda x: x["t"]):
        kind = "extract_music" if local_sfx(x) else "sound"
        if local_sfx(x):
            local_audio[x["path"]] = audio_dur[x["id"]]
        g, end = audio_seg(
            kind,
            x,
            x["name"],
            x["t"],
            x.get("src_in", 0.0),  # an SFX window (src_in + dur, e.g. the typing recording cut to the style's length)
            x["dur"] if "dur" in x else min(audio_dur[x["id"]], type_on.get(x["id"], audio_dur[x["id"]])),
            audio_dur[x["id"]],
            db(x.get("gain_db", 0.0)),
            (
                imported
                if local_sfx(x)
                else {"effect_id": x.get("capcut_resource_id") or "", "music_id": "", "category_name": "", "category_id": ""}
                | {k: v for k, v in x.get("capcut_material", {}).items() if k not in LIB_PER_USE}  # the creator's library sound, verbatim
            ),
            fades=(0.0, 0.1) if x["id"] in type_on or "dur" in x else None,
        )
        lane = next(
            (
                ln
                for ln in lanes.setdefault(kind, [])
                if ln[-1]["target_timerange"]["start"] + ln[-1]["target_timerange"]["duration"] <= g["target_timerange"]["start"]
            ),
            None,
        )
        if lane is None:
            lanes[kind].append(lane := [])
        lane.append(g)
        total = max(total, end)
    for kind, pool in lanes.items():
        for ln in pool:
            track(ex["audio"][kind][0], ln)
    vsegs = []
    for v in vo:
        if v["vo_pending"]:
            continue
        local_audio[v["path"]] = audio_dur[v["id"]]
        g, end = audio_seg(
            "extract_music",
            v,
            Path(v["path"]).name,
            v["t"],
            v.get("src_in", 0.0),
            v["dur"],
            audio_dur[v["id"]],
            db(v.get("gain_db", 0.0)),
            imported,
        )
        vsegs.append(g)
        total = max(total, end)
    if vsegs:
        track(ex["audio"]["extract_music"][0], vsegs, name="VO", is_default_name=False)
    pending = [v for v in vo if v["vo_pending"]]
    for v in pending:
        tracks.append({"id": uid(), "type": "audio", "flag": 0, "attribute": 0, "name": VO_LABEL, "is_default_name": False, "segments": []})
    marks = [(v["t"], f"{VO_LABEL} ({v['dur']:.1f}s)") for v in pending] + [(m["t"], m["title"]) for m in edl.get("markers", [])]
    if marks:
        old_marks = (j.get("time_marks") or {}).get("mark_items", [])
        j["time_marks"] = {
            "id": (j.get("time_marks") or {}).get("id") or uid(),
            "mark_items": old_marks
            + [
                {"color": "#00c1cd", "id": uid(), "time_range": {"duration": 0, "start": frame_us(fr(t))}, "title": title}
                for t, title in marks
            ],
        }

    for pa, d in local_audio.items():
        reg.append(
            {
                "ai_group_type": "",
                "create_time": -1,
                "duration": us(d),
                "enter_from": 0,
                "extra_info": Path(pa).name,
                "file_Path": pa,
                "height": 0,
                "id": uid(),
                "import_time": -1,
                "import_time_ms": -1,
                "item_source": 1,
                "material_color_tag": "",
                "md5": "",
                "metetype": "music",
                "roughcut_time_range": {"duration": us(d), "start": 0},
                "sub_time_range": {"duration": -1, "start": -1},
                "type": 0,
                "width": 0,
            }
        )
    j.update(duration=total, materials=mats, tracks=tracks)
    MASTER.clear()
    if STYLE["short"] and not STYLE.get("talk") and edl.get("audio_target"):
        # F41: render.py lifts a short mix to audio_target (make-up + linear loudnorm, one gain for everything); a draft
        # has no master stage, so the same single gain goes onto every audible clip. Relative balance is untouched.
        with tempfile.TemporaryDirectory() as td:
            i0, tp0 = bounce(j, Path(td) / "mix.wav")
        if math.isfinite(i0):
            g = edl["audio_target"]["lufs"] - i0
            k = db(g)
            clamped = []
            for t in tracks:
                for s in t["segments"] if t["type"] in ("audio", "video") else ():
                    if s.get("volume", 1.0) > 0:
                        if s["volume"] * k > MAX_CLIP_GAIN + 1e-9:
                            clamped.append(f"{t['type']}@{s['target_timerange']['start'] / 1e6:.1f}s {s['volume'] * k:.2f}->{MAX_CLIP_GAIN}")
                        s["volume"] = min(s["volume"] * k, MAX_CLIP_GAIN)
                        s["last_nonzero_volume"] = s["volume"]
                        for kf in s.get("common_keyframes", []):
                            for p in kf["keyframe_list"] if kf.get("property_type") == "KFTypeVolume" else ():
                                p["values"] = [v * k for v in p["values"]]
            tp = edl["audio_target"].get("tp", -1.0)
            MASTER.update(gain_db=round(g, 2), mix_lufs=i0, peak_dbtp_after=round(tp0 + g, 2), clamped=clamped,
                          peak_over_tp=round(tp0 + g - tp, 2) if tp0 + g > tp + 1e-9 else 0.0)  # F41b
    return j, reg


def shift_edl(edl, at):
    e = copy.deepcopy(edl)
    for k in ("segments", "text", "music", "sfx", "voiceover", "markers"):
        for x in e.get(k, []):
            x["t"] += at
    return e


def build_append(edl, main, over, media, audio_dur, seed, ex, base, base_meta, at):
    """A1-A6: keep base content before `at`, drop what starts at/after it, place the (relative) EDL from `at`."""
    fa, eps = fr(at), 1_000_000 / FPS
    atu = frame_us(fa)
    j = copy.deepcopy(base)
    tracks, straddle = [], []
    for t in j["tracks"]:
        kept = []
        for sg in t["segments"]:
            st, du = sg["target_timerange"]["start"], sg["target_timerange"]["duration"]
            if st >= atu - eps / 2:
                continue
            if st + du > atu + eps:
                if t is j["tracks"][0] or t["type"] in ("video", "text", "sticker"):
                    die(
                        f"base {t['type']} segment {sg['id']} straddles append point {at:.3f}s ({st / 1e6:.3f}-{(st + du) / 1e6:.3f}s) (A1/A2)"
                    )
                straddle.append((t["type"], sg))
            kept.append(sg)
        t["segments"] = kept
        tracks.append(t)
    if not tracks or tracks[0]["type"] != "video":
        die("base has no main video track (A1)")
    main_end_base = max((sg["target_timerange"]["start"] + sg["target_timerange"]["duration"] for sg in tracks[0]["segments"]), default=0)
    if abs(main_end_base - atu) > eps:
        die(f"append point {at:.3f}s is not on a main-track cut (base main track ends at {main_end_base / 1e6:.3f}s) (A1)")
    mats = j["materials"]
    e = shift_edl(edl, at)
    shift = lambda rows: [x | {"t": x["t"] + at} for x in rows]
    j, reg = build_content(j, mats, tracks, e, shift(main), shift(over), media, audio_dur, seed, ex, at)
    end = j["duration"]
    for ty, sg in straddle:
        if ty in ("adjust", "effect", "filter"):
            sg["target_timerange"]["duration"] = end - sg["target_timerange"]["start"]
    his_end = max(sg["target_timerange"]["start"] + sg["target_timerange"]["duration"] for t in tracks for sg in t["segments"])
    j["duration"] = max(end, his_end)
    meta = copy.deepcopy(base_meta)
    groups = meta.get("draft_materials") or []
    g0 = next((g for g in groups if g["type"] == 0), None)
    if g0 is None:
        groups.insert(0, g0 := {"type": 0, "value": []})
    have = {x["file_Path"]: x["id"] for x in g0["value"]}
    g0["value"] += [x for x in reg if x["file_Path"] not in have]
    relink = {x["id"]: have[x["file_Path"]] for x in reg if x["file_Path"] in have}
    for m in mats["videos"]:
        if m.get("local_material_id") in relink:
            m["local_material_id"] = relink[m["local_material_id"]]
    meta.update(draft_materials=groups, tm_duration=j["duration"], tm_draft_modified=int(time.time() * 1_000_000))
    info = {"at": at, "straddling_kept": [(ty, sg["id"]) for ty, sg in straddle]}
    return j, meta, None, j["id"], info


def build(edl, main, over, media, audio_dur, name, target, seed, ex, base=None, base_meta=None, at=0.0):
    _, sj, *_, smeta = seed
    now_us = int(time.time() * 1_000_000)
    tl_id, draft_id = uid(), uid()
    if base is not None:
        return build_append(edl, main, over, media, audio_dur, seed, ex, base, base_meta, at)
    j = {k: copy.deepcopy(v) for k, v in sj.items() if k not in ("materials", "tracks")}
    j.update(
        id=tl_id,
        name="",
        duration=0,
        fps=float(FPS),
        create_time=0,
        update_time=0,
        canvas_config={"ratio": "9:16" if edl["height"] > edl["width"] else "16:9", "width": edl["width"], "height": edl["height"], "background": None},
        keyframes={k: [] for k in sj["keyframes"]},
        keyframe_graph_list=[],
        relationships=[],
    )
    j["config"]["subtitle_taskinfo"] = []
    j["config"]["attachment_info"] = []
    mats = {k: ([] if isinstance(v, list) else copy.deepcopy(v)) for k, v in sj["materials"].items()}
    tracks = []
    j, reg = build_content(j, mats, tracks, edl, main, over, media, audio_dur, seed, ex, 0.0)
    total = j["duration"]

    meta = copy.deepcopy(smeta)
    groups = [{"type": g["type"], "value": reg if g["type"] == 0 else []} for g in smeta["draft_materials"]]
    if not any(g["type"] == 0 for g in groups):
        groups.insert(0, {"type": 0, "value": reg})
    meta.update(
        draft_id=draft_id,
        draft_name=name,
        draft_fold_path=str(target),
        draft_root_path=str(target.parent),
        draft_cover="",
        draft_materials=groups,
        draft_materials_copied_info=[],
        draft_segment_extra_info=[],
        draft_new_version="",
        draft_timeline_materials_size_=sum(m["size"] for m in media.values()),
        tm_draft_create=now_us,
        tm_draft_modified=now_us,
        tm_duration=total,
        draft_is_invisible=False,
        cloud_draft_sync=False,
    )
    project = {
        "config": {
            "color_space": -1,
            "hdr_vivid": False,
            "mixed_track_mode_on": False,
            "render_index_track_mode_on": False,
            "use_float_render": False,
        },
        "create_time": now_us,
        "id": uid(),
        "main_timeline_id": tl_id,
        "timelines": [{"create_time": now_us, "id": tl_id, "is_marked_delete": False, "name": "Timeline 01", "update_time": now_us}],
        "update_time": now_us,
        "version": 0,
    }
    return j, meta, project, tl_id, None


def write_append(build_dir, target, j, meta):
    body = json.dumps(j, ensure_ascii=False, separators=(",", ":"))
    for p in build_dir.rglob("*"):
        if p.is_file() and p.name in ("draft_info.json", "draft_info.json.bak", "template-2.tmp"):
            p.write_text(body, encoding="utf-8")
    (build_dir / "draft_meta_info.json").write_text(json.dumps(meta, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    if capcut_running():
        shutil.rmtree(build_dir)
        die("CapCut started during the build; nothing written (F5)")
    if target.exists():
        shutil.rmtree(build_dir)
        die(f"target appeared during build: {target} (F7)")
    shutil.move(str(build_dir), str(target))


def write(target, j, meta, project, tl_id):
    body = json.dumps(j, ensure_ascii=False, separators=(",", ":"))
    now_s = int(time.time())
    files = {
        "draft_info.json": body,
        f"Timelines/{tl_id}/draft_info.json": body,
        "Timelines/project.json": json.dumps(project, separators=(",", ":")),
        "draft_meta_info.json": json.dumps(meta, ensure_ascii=False, separators=(",", ":")),
        "timeline_layout.json": json.dumps(
            {"dockItems": [{"dockIndex": 0, "ratio": 1, "timelineIds": [tl_id], "timelineNames": ["Timeline 01"]}], "layoutOrientation": 1},
            separators=(",", ":"),
        ),
        "draft_settings": f"[General]\ncloud_last_modify_platform=mac\ndraft_create_time={now_s}\ndraft_last_edit_time={now_s}\n"
        "real_edit_keys=0\nreal_edit_seconds=0\n",
    }
    build_dir = CACHE / f"build-{now_s}-{uuid.uuid4().hex[:6]}"
    for rel, text in files.items():
        (build_dir / rel).parent.mkdir(parents=True, exist_ok=True)
        (build_dir / rel).write_text(text, encoding="utf-8")
    if target.exists():
        die(f"target appeared during build: {target} (F7)")
    shutil.move(str(build_dir), str(target))


def capcut_view(edl):
    """A segment with capcut_src (alpha overlay fallback) is written with that file; a .png one
    as a photo. Segments without it are untouched."""
    edl["segments"] = [s | {"src": s["capcut_src"], "still": s["capcut_src"].lower().endswith(".png")} if s.get("capcut_src") else s
                       for s in edl["segments"]]
    return edl


STAGING = {}  # S10: what stage_media did, for the snapshot
STAGE_DIR = "_media"


def edl_paths(edl):
    """Every file an EDL references, as written (after capcut_view)."""
    out = [s["src"] for s in edl["segments"]]
    out += [x["path"] for x in edl.get("music", []) + edl.get("sfx", []) if x.get("path")]
    out += [v["path"] for v in edl.get("voiceover", []) if not v["vo_pending"] and v.get("path")]
    return sorted(set(out))


def apply_staging(edl, mapping):
    """Rewrite an EDL's file references through a staging map {original: staged}. Unmapped paths stay."""
    for s in edl["segments"]:
        s["src"] = mapping.get(s["src"], s["src"])
    for x in edl.get("music", []) + edl.get("sfx", []):
        if x.get("path"):
            x["path"] = mapping.get(x["path"], x["path"])
    for v in edl.get("voiceover", []):
        if v.get("path"):
            v["path"] = mapping.get(v["path"], v["path"])
    return edl


def same_file(a, b):
    try:
        sa, sb = os.stat(a), os.stat(b)
    except OSError:
        return False
    return (sa.st_dev, sa.st_ino) == (sb.st_dev, sb.st_ino)


def clone_or_copy(src, dst):
    """APFS copy-on-write clone (clonefile(2), own inode, no extra disk) or, where that is impossible, a plain copy.
    Returns "clone" | "copy". cp -c is not used: it falls back to copyfile silently, so the mode would be unknowable."""
    try:
        import ctypes

        libc = ctypes.CDLL(None, use_errno=True)
        if libc.clonefile(os.fsencode(str(src)), os.fsencode(str(dst)), ctypes.c_int(0)) == 0:
            return "clone"
        err = ctypes.get_errno()
        if err not in (errno.EXDEV, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EINVAL):
            die(f"cannot clone {src} -> {dst}: {os.strerror(err)} (S2)")
    except (AttributeError, OSError):
        pass  # no clonefile on this platform: copy
    try:
        shutil.copy2(src, dst)
    except OSError as e:
        if Path(dst).exists():
            Path(dst).unlink()  # our own half-written copy, nothing else is ever removed here
        die(f"cannot copy {src} -> {dst}: {e} (S2)")
    return "copy"


def media_manifest(drafts, job):
    """What _media/<job> holds right now: {name: [inode, size, mode-per-sidecar]} (S5)."""
    d = drafts / STAGE_DIR / job
    if (drafts / STAGE_DIR).is_symlink() or not d.is_dir():
        return {}
    side = d / ".staging.json"
    book = json.loads(side.read_text()) if side.is_file() else {}
    out = {}
    for p in sorted(d.iterdir()):
        if p.name != ".staging.json" and p.is_file():
            st = p.stat()
            out[p.name] = [st.st_ino, st.st_size, book.get(p.name, {}).get("mode")]
    return out


def check_staged(mapping, stage_dir=None):
    """S1/S11 detector, shared with verify_draft: for every original -> staged pair, the staged file must exist (under
    stage_dir when given), carry the source's bytes (sha256) and not share its inode. Returns the list of failures."""
    bad = []
    for orig, staged in mapping.items():
        if orig == staged:
            continue
        sp = Path(staged)
        if not sp.is_file():
            bad.append(f"{sp.name}: missing")
        elif stage_dir and Path(stage_dir) not in sp.parents:
            bad.append(f"{sp.name}: outside {stage_dir}")
        elif not Path(orig).is_file():
            bad.append(f"{sp.name}: source gone ({orig})")
        elif same_file(orig, staged):
            bad.append(f"{sp.name}: hardlink of its source (follows in-place rewrites, S11)")
        elif sp.stat().st_size != Path(orig).stat().st_size or sha256(staged) != sha256(orig):
            bad.append(f"{sp.name}: bytes differ from {orig} (source rewritten since staging, S11)")
    return bad


def stage_media(edl, drafts, skip=(), enabled=True):
    """S1-S11: stage every file the EDL references under <drafts>/_media/<job>/ as a clone (or copy). Returns {original: staged}."""
    STAGING.clear()
    root = drafts / STAGE_DIR
    paths = edl_paths(edl)
    if not enabled:
        STAGING.update(mode="off", dir=str(root / edl["job"]), map={}, cloned=0, copied=0, restaged=0, bytes_copied=0, skipped=paths)
        return {}, ["media not staged (--no-stage-media): CapCut will ask to relink files outside its bookmarks (S9)"]
    if root.is_symlink():
        STAGING.update(mode="mirror-store", dir=str(root), map={}, cloned=0, copied=0, restaged=0, bytes_copied=0, skipped=paths)
        return {}, [f"{root} is a symlink into another store: media not staged, original paths kept (S7)"]
    if root.exists() and not root.is_dir():
        die(f"{root} exists and is not a directory (S7)")
    dst_dir = root / edl["job"]
    try:
        dst_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        die(f"cannot create {dst_dir}: {e} (S7)")
    if not os.access(dst_dir, os.W_OK):
        die(f"{dst_dir} is not writable (S7)")
    side = dst_dir / ".staging.json"
    book = json.loads(side.read_text()) if side.is_file() else {}
    mapping, cloned, copied, restaged, nbytes, skipped = {}, 0, 0, 0, 0, []
    for orig in paths:
        src = Path(orig)
        if orig in skip or dst_dir in src.parents:
            mapping[orig] = orig
            skipped.append(orig)
            continue
        st = os.stat(src)
        cur = {"src": orig, "size": st.st_size, "mtime": int(st.st_mtime)}
        plain = dst_dir / src.name
        e = book.get(plain.name) or {}
        h = None  # source sha256, computed at most once per file (content name and sidecar share it)
        if not plain.exists() and not plain.is_symlink():
            dst, mode = plain, None
        elif {k: e.get(k) for k in cur} == cur and e.get("mode") in ("clone", "copy") and not same_file(src, plain):
            dst, mode = plain, e["mode"]  # ours, fresh
        else:
            h = sha256(src)
            cand = dst_dir / f"{src.stem}-{h[:8]}{src.suffix}"
            e2 = book.get(cand.name) or {}
            if not cand.exists() and not cand.is_symlink():
                dst, mode = cand, None
                restaged += e.get("src") == orig  # S5: this source changed since it was staged under its plain name
            elif e2.get("sha256") == h and e2.get("mode") in ("clone", "copy") and not same_file(src, cand):
                dst, mode = cand, e2["mode"]  # the same bytes already staged (this source, or another path with identical content)
            else:
                die(f"cannot stage {orig}: {plain.name} and {cand.name} in {dst_dir} hold other files (S4)")
        if mode is None:
            mode = clone_or_copy(src, dst)
            if mode == "copy":
                nbytes += st.st_size
            book[dst.name] = cur | {"mode": mode, "sha256": h or sha256(src)}
        if mode == "copy":
            copied += 1
        else:
            cloned += 1
        mapping[orig] = str(dst)
    side.write_text(json.dumps(book, indent=1, ensure_ascii=False, sort_keys=True))
    STAGING.update(mode="staged", dir=str(dst_dir), map=mapping, cloned=cloned, copied=copied, restaged=restaged, bytes_copied=nbytes,
                   skipped=skipped)
    return mapping, []

def prune_media(drafts, job, apply=False):
    """S12 orphan prune of <drafts>/_media/<job>. Failure modes:
    P1  a draft the scan cannot read (CapCut encrypts on save; .recycle_bin copies too) may reference a twin: [G] an
        unreadable draft file blocks every twin created before that file was last written (it may name it); a twin
        younger than every unreadable file cannot be named by any of them and stays a candidate. Old encrypted
        drafts (0527, Barbados…) therefore never block the twins staged after them.
    P2  a twin referenced only from CapCut's .recycle_bin (the creator can restore the draft): [G] counts as referenced.
    P3  every regular file directly under _media/<job> except the sidecar is a candidate; subdirectories, other jobs and
        anything else are never touched. [G] a reference is the twin's full path in any form a draft file may carry it:
        raw, JSON-escaped (backslash-slash for /, backslash-u escapes for the en dash in the store path), each in NFC and NFD
        (macOS file names).
    P6  a draft file the scan does not read (draft_content.json on older CapCut versions): [G] scanned as well.
    P4  --apply while CapCut runs: [G] refused (F5); the dry run is read-only and allowed.
    P5  the sidecar keeps describing deleted twins: [G] --apply drops their entries too (dry run says so)."""
    root = drafts / STAGE_DIR / job
    if not root.is_dir():
        print(f"nothing to prune: {root} does not exist")
        return 0
    unreadable, texts = [], []  # unreadable: (mtime, relative path)
    for d in sorted(drafts.iterdir()) + sorted((drafts / ".recycle_bin").iterdir() if (drafts / ".recycle_bin").is_dir() else []):
        if not d.is_dir() or d.name == STAGE_DIR:
            continue
        for p in (list(d.glob("draft_info.json")) + list(d.glob("Timelines/*/draft_info.json")) + list(d.glob("draft_meta_info.json"))
                  + list(d.glob("draft_content.json"))):
            raw = p.read_bytes()
            if raw[:1] != b"{":
                unreadable.append((p.stat().st_mtime, str(p.relative_to(drafts))))
            else:
                texts.append(raw.decode("utf-8", "replace"))
    twins = sorted(p for p in root.iterdir() if p.is_file() and p.name != ".staging.json")
    import unicodedata

    def forms(path):  # P3: every spelling a draft file may use for this path
        out = set()
        for norm in ("NFC", "NFD"):
            sp = unicodedata.normalize(norm, str(path))
            esc = json.dumps(sp)[1:-1]  # \uXXXX for non-ASCII, quotes stripped
            out |= {sp, sp.replace("/", "\\/"), esc, esc.replace("/", "\\/")}
        return out

    referenced = {p for p in twins if any(f in t for f in forms(p) for t in texts)}
    born = lambda p: min(p.stat().st_birthtime, p.stat().st_mtime) if hasattr(p.stat(), "st_birthtime") else p.stat().st_mtime
    blocked = {p: [n for m, n in unreadable if m >= born(p)] for p in twins if p not in referenced}  # P1: may be named by a later-written opaque draft
    orphans = [p for p in twins if p not in referenced and not blocked[p]]
    nbytes = sum(p.stat().st_size for p in orphans)
    print(f"_media/{job}: {len(twins)} twins, {len(referenced)} referenced by {len(texts)} readable draft files (recycle bin included), "
          f"{sum(1 for p in blocked if blocked[p])} unreferenced but blocked by {len(unreadable)} unreadable (encrypted) draft files written after them, "
          f"{len(orphans)} orphans ({nbytes / 1e9:.2f} GB apparent)")
    for p in orphans:
        print(("delete " if apply else "would delete ") + p.name)
    for p, names in blocked.items():
        if names:
            print(f"kept (P1): {p.name} — may be named by {len(names)} opaque draft file(s), e.g. {names[0]}")
    if not apply:
        print("dry run: pass --apply to delete (CapCut must be quit)")
        return 0
    if capcut_running():
        die("CapCut is running; quit it first (F5/P4)")
    side = root / ".staging.json"
    book = json.loads(side.read_text()) if side.is_file() else {}
    for p in orphans:
        p.unlink()
        book.pop(p.name, None)
    if side.is_file():
        side.write_text(json.dumps(book, indent=1, ensure_ascii=False, sort_keys=True))
    print(f"deleted {len(orphans)} orphan twin(s), {nbytes / 1e9:.2f} GB apparent; sidecar entries dropped (P5)")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--edl", type=Path, help="required unless --prune-media")
    ap.add_argument("--name", help="required unless --prune-media")
    ap.add_argument("--seed", help="seed draft folder name (default: newest plain app-authored draft)")
    ap.add_argument("--drafts", type=Path, default=DRAFTS)
    ap.add_argument(
        "--markers", type=Path, help="extra timeline markers: [{t, title}] or {markers: [...]}, EDL clock; merged with the EDL's"
    )
    ap.add_argument("--no-stage-media", action="store_true", help="reference the original files instead of staging them under <drafts>/_media (S9)")
    ap.add_argument("--prune-media", metavar="JOB", help="list (or with --apply delete) _media/<JOB> twins no draft in the store references; nothing else runs")
    ap.add_argument("--apply", action="store_true", help="with --prune-media: delete what the dry run lists (CapCut must be quit)")
    a = ap.parse_args()
    if a.prune_media:
        sys.exit(prune_media(a.drafts, a.prune_media, a.apply))
    if not a.edl or not a.name:
        ap.error("--edl and --name are required (or --prune-media JOB)")

    if not a.name.startswith(PREFIX):
        die(f'name must start with "{PREFIX}" (F7)')
    if "/" in a.name or a.name.strip() != a.name:
        die("name must be a single folder name with no leading/trailing space")
    if capcut_running():
        die("CapCut is running; quit it first (F5)")
    target = a.drafts / a.name
    if target.exists():
        die(f"target exists: {target} (F7)")
    edl = capcut_view(json.loads(a.edl.read_text()))
    extra_marks = []
    if a.markers:
        raw = json.loads(a.markers.read_text())
        extra_marks = raw.get("markers", []) if isinstance(raw, dict) else raw
        edl["markers"] = edl.get("markers", []) + [{"t": float(m["t"]), "title": str(m["title"])} for m in extra_marks]
    STYLE.update(route_style(edl))
    so = Path(a.edl).resolve().parent.parent / "input/style_overrides.json"
    STYLE["overrides"] = json.loads(so.read_text()) if STYLE["short"] and so.is_file() else None
    TYPE_SFX.update(type_sfx_rule(a.edl))
    LABEL_FONT.update(label_font_rule(a.edl))
    if STYLE["short"]:  # a style font this machine has no CapCut block for silently becomes CapCut's fallback: say so
        st = style_json()
        fb = st["fonts"]["capcut"]["title"]
        for kind in sorted({x["kind"] for x in edl.get("text", [])}):
            want = Path(st["text"].get(kind, {}).get("font", "")).stem
            fam = want.split("-")[0].split("[")[0].lower()
            if fam and kind not in st["fonts"].get("capcut_kinds", {}) and not fb.lower().startswith(fam):
                print(f"warn      text {kind}: the style wants {want} but this machine's layer has no fonts.capcut_kinds.{kind}; "
                      f"the draft uses {fb} ({userenv.CLI} calibrate copies the block from a draft of the creator's that uses the font)")
    main_segs, over_segs = check_edl(edl)
    check_rotation(a.edl, main_segs + over_segs)
    media, warns = check_media(main_segs + over_segs)
    audio_dur = check_audio(edl)
    app = edl.get("append")
    if app:
        base_dir = a.drafts / app["draft"]
        if app["draft"] == a.name or not base_dir.is_dir():
            die(f"append base must be an existing draft other than the output: {base_dir} (A3)")
        base_j = load_plain(timeline_file(base_dir))
        if base_j is None:
            die(f"append base is encrypted or unreadable: {base_dir} (A1)")
    his = set()
    if app:
        base_meta0 = json.loads((base_dir / "draft_meta_info.json").read_text()) if (base_dir / "draft_meta_info.json").is_file() else {}
        his = {x["file_Path"] for g in base_meta0.get("draft_materials") or [] for x in g.get("value", []) if x.get("file_Path")}
    CACHE.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%dT%H%M%S")
    before = hash_store(a.drafts)  # before staging: _media is inside the guard window
    media_before = media_manifest(a.drafts, edl["job"])
    stage_map, stage_warns = stage_media(edl, a.drafts, skip=his, enabled=not a.no_stage_media)
    warns += stage_warns
    if stage_map:
        apply_staging(edl, stage_map)
        media = {Path(stage_map.get(str(p), str(p))): m for p, m in media.items()}
    seed = find_seed(a.drafts, app["draft"] if app else a.seed)
    for k in sorted({x["kind"] for x in edl.get("text", [])}):
        if not Path(capcut_font(k)["path"]).is_file():
            die(
                f"CapCut font cache missing for {k}: {capcut_font(k)['path']} — pick {capcut_font(k)['title']} once in CapCut to re-cache it (F8)"
            )
    ex = harvest(a.drafts, edl)

    append_info = None
    if app:
        try:
            from clone_draft import clone_into, tree_hash
        except ImportError:
            die("append mode (adding to a draft you already started) is not installed here; write a new draft instead")

        base_before = tree_hash(base_dir)
        build_dir = CACHE / f"append-{ts}-{uuid.uuid4().hex[:6]}"
        clone_into(base_dir, base_j, build_dir, target, a.name)
        base_new = load_plain(timeline_file(build_dir))
        base_meta = json.loads((build_dir / "draft_meta_info.json").read_text())
        j, meta, _, tl_id, append_info = build(
            edl, main_segs, over_segs, media, audio_dur, a.name, target, seed, ex, base=base_new, base_meta=base_meta, at=app["at"]
        )
        write_append(build_dir, target, j, meta)
        append_info |= {
            "base": str(base_dir),
            "base_draft_info_sha256": sha256(timeline_file(base_dir)),
            "base_tree_unchanged": tree_hash(base_dir) == base_before,
        }
    else:
        j, meta, project, tl_id, _ = build(edl, main_segs, over_segs, media, audio_dur, a.name, target, seed, ex)
        write(target, j, meta, project, tl_id)
    if capcut_running():
        warns.append("CapCut started during the write (F5)")
    after = hash_store(a.drafts, exclude=target)
    changed = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
    media_after = media_manifest(a.drafts, edl["job"])
    media_lost = sorted(f"_media/{edl['job']}/{n}" for n, v in media_before.items() if media_after.get(n, [None])[0] != v[0])
    changed += media_lost  # S5: a staged twin that vanished or changed inode is a store change
    info = target / "draft_info.json"
    snap = {
        "ts": ts,
        "draft_dir": str(target),
        "edl": str(a.edl.resolve()),
        "seed": seed[0].name,
        "seed_new_version": seed[1]["new_version"],
        "seed_app_version": seed[1]["last_modified_platform"]["app_version"],
        "written": {"draft_info_sha256": sha256(info), "draft_info_mtime": info.stat().st_mtime, "new_version": j["new_version"]},
        "append": append_info,
        "type_sfx": dict(TYPE_SFX),
        "master": dict(MASTER),
        "extra_markers": {"file": str(a.markers.resolve()), "markers": edl.get("markers", [])} if a.markers else None,
        "label_font": dict(LABEL_FONT),
        "staging": dict(STAGING) | {"media_before": media_before, "media_after": media_after, "media_lost": media_lost},
        "before": before,
        "after": after,
        "changed": changed,
    }
    snap_path = CACHE / f"capcut-hashes-{ts}.json"
    snap_path.write_text(json.dumps(snap, indent=1, ensure_ascii=False))

    print(f"draft     {target}")
    if MASTER:
        print(f"master    {MASTER['gain_db']:+.2f} dB on every audible clip (draft mix {MASTER['mix_lufs']} LUFS -> "
              f"{edl['audio_target']['lufs']}, render's level); peak {MASTER['peak_dbtp_after']:+.1f} dBTP, CapCut has no limiter (F41)")
        if MASTER.get("clamped"):
            warns.append(f"master gain clamped {len(MASTER['clamped'])} clip(s) at CapCut's {MAX_CLIP_GAIN} ceiling, their balance is lower than the render's: "
                         + ", ".join(MASTER["clamped"][:4]) + ("…" if len(MASTER["clamped"]) > 4 else "") + " (F41b)")
        if MASTER.get("peak_over_tp"):
            warns.append(f"draft peaks {MASTER['peak_dbtp_after']:+.1f} dBTP, {MASTER['peak_over_tp']:.1f} dB over audio_target.tp "
                         f"{edl['audio_target'].get('tp', -1.0)}; CapCut has no limiter, the render had one (F41b)")
    print(f"seed      {seed[0].name} (new_version {seed[1]['new_version']}, app {seed[1]['last_modified_platform']['app_version']})")
    print(
        f"segments  {len(main_segs)} main, {len(over_segs)} overlay on {max(pack_overlays(over_segs), default=-1) + 1} track(s), "
        f"{len(edl.get('text', []))} text, {len(edl.get('music', []))} music, "
        f"{len(edl.get('sfx', []))} sfx, {len(edl.get('transitions', []))} transitions, grade {'on' if edl.get('grade') else 'off'}; "
        f"duration {j['duration'] / 1e6:.3f}s"
    )
    if append_info:
        print(
            f"append    base {append_info['base']} at {append_info['at']:.3f}s; base tree unchanged: {append_info['base_tree_unchanged']}; "
            f"straddling kept: {append_info['straddling_kept']}"
        )
        if not append_info["base_tree_unchanged"]:
            changed.append("append base modified (A3)")
    if STAGING.get("mode") == "staged":
        print(f"staging   {len(STAGING['map']) - len(STAGING['skipped'])} files -> {STAGING['dir']} ({STAGING['cloned']} cloned, "
              f"{STAGING['copied']} copied, {STAGING['bytes_copied']} bytes copied, restaged {STAGING['restaged']} changed sources, "
              f"{len(STAGING['skipped'])} kept in place)")
    for w in warns:
        print(f"warn      {w}")
    print(f"snapshot  {snap_path}")
    print(
        f"hash-guard {len(before)} existing files hashed before, {len(after)} after: "
        + ("BYTE-IDENTICAL" if not changed else f"CHANGED {changed}")
    )
    sys.exit(3 if changed else 0)


if __name__ == "__main__":
    main()
