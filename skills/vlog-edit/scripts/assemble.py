"""U6 assemble: story plan (LLM, ids only) -> edit/edl.json + edit/pacing.json + edit/edl.txt (code).

  assemble.py --job projects/<job> [--target-min 20] [--replan] [--max-revise 2] [--no-llm]

The LLM (story-plan.v1, story-revise.v1) picks clips and word ranges. Everything with a number in it is
computed here from the transcript word timings, the shot logs and styles/vlog/style.json.
"""
import argparse
import json
import math
import unicodedata
import subprocess
import re
import pathlib
import statistics
import sys

import jsonschema

import capcut_library
import group as G
import userenv

STOP = {"that", "this", "with", "have", "like", "just", "what", "they", "were", "there", "then", "here", "going",
        "gonna", "really", "about", "because", "know", "yeah", "okay", "right", "want", "think", "some", "your"}
GENERIC = {"about", "there", "their", "would", "could", "should", "think", "going", "gonna", "really", "right", "pretty",
           "little", "thing", "things", "people", "today", "maybe", "actually", "literally", "basically", "everything",
           "something", "nothing", "where", "which", "while", "being", "doing", "getting", "looks", "looking", "shows",
           "showing", "camera", "frame", "shot", "shots", "handheld", "static", "close", "front", "behind", "background",
           "other", "another", "these", "those", "first", "again", "still", "person", "woman", "women", "people's",
           "right.", "whole", "every", "never", "always", "because", "though", "through", "around", "after", "before"}
REPAIR_KEYS = ("damaged picture", "off usable", "luma jump")
TAIL_S = 0.08
PREROLL_S = 0.04  # talk out-point: last word end + 80 ms (rough-cut: let the word ring out)
FADE_S = 0.03
SIZZLE_FLOOR_S = 1.3
FACES_RUN_MAX_S = None  # = style pacing.tighten_takes.max_stretch_without_cutaway_s
LABEL_MATCH_S = 20  # a section label moves up to this far into its event to land on a matching shot; footage never moves
PERF_S = 20  # a performance plays at least this long when the footage has it
PERF_WORDS = ("perform", "dance", "danc", "drum", "samba", "capoeira", "stage", "band", "singing", "concert")
UNUSABLE_S = 2.0  # a talk stretch longer than this outside every usable[] window of its clip gets a cutaway (tech T10)
RECENT_S = 60
REPAIR_REPEAT_S = 30  # a repair cover may reuse a clip range >= 30 s after its last appearance
PICTURE_WORDS = ("tour", "reveal", "walking", "walks", "room", "view")  # the picture is the point: never cover it
LOW_LABEL_WORDS = ("recap", "taxi", "ride", "drive", "car", "transit", "uber", "bus", "airport", "debrief")
GATE_FPS = 10  # tech gate: proxy scanned at this rate for white-outs, black frames and whips
GATE_WHITE, GATE_BLACK, GATE_WHIP = 225, 20, 20  # YAVG white/black; YDIF >= 20 over 6+ frames is a whip (calibrated:
# fast whips run 20-42, steady handheld/walking/surf footage stays under 17)
LABEL_GAP_S = 60  # never two section labels closer than this
MONTAGE_MIN_S = 5.0
CUTAWAY_S = (2.0, 3.0)
QUIET_DB = -27.0  # tech T8: speech with mean level below this is masked by a -15 dB bed: beds stop there  # cutaways 1.5-3 s; the long end keeps body shots from collapsing to 1.5 s
# a montage run shorter than this is noise under a music bed: dropped  # a cutaway never reuses a clip that was on screen in the previous RECENT_S
END_PUNCT = (".", "?", "!")
LABEL_Y_OVER_FACE = 0.6  # tech review T4: a section label over a face moves to the upper third (EDL y: up is positive)
LUMA_JUMP = 0.12
SKIP_IS_SHOT_S = 3.0  # a join inside one take that skips more source time than this shows a different moment  # tech review T6: a tighten-join whose frames differ more than this in mean luma gets covered  # floor inside the measured 1.1-1.6 s sizzle median  # audio fade at every talk cut; the EDL has no per-segment fade field, the renderer applies it
SKILL = G.SKILL


def merge(base, over):
    """Job style overrides (input/style_overrides.json) over styles/<name>/style.json; '_'-keys are notes."""
    out = dict(base)
    for k, v in over.items():
        if k.startswith("_"):
            continue
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def mid(r):
    return (r[0] + r[1]) / 2


def r3(x):
    return round(x + 0.0, 3)


# ---------------------------------------------------------------- LLM inputs

def compact_style(st):
    p, h, t = st["pacing"], st["hook"], st["text"]
    return "\n".join([
        "structure: " + " -> ".join(st["structure"][:5]),
        f"sizzle {h['duration_s'][0]}-{h['duration_s'][1]} s, shots {h['shot_median_s'][0]}-{h['shot_median_s'][1]} s, "
        f"{h['dialogue']}; never open on static talk",
        f"location title inside the first {h['location_title']['within_s']} s; intro line at "
        f"{h['intro_line_at_s'][0]}-{h['intro_line_at_s'][1]} s, template: \"{h['intro_line_template']}\"",
        f"body: chronological, one section label per event every {p['section_label_every_min'][0]}-"
        f"{p['section_label_every_min'][1]} min; body {p['body_cuts_per_min'][0]}-{p['body_cuts_per_min'][1]} cuts/min, "
        f"median shot {p['body_median_shot_s'][0]}-{p['body_median_shot_s'][1]} s, montage shots "
        f"{p['montage_shot_s'][0]}-{p['montage_shot_s'][1]} s (music, clip audio muted)",
        f"takes: code removes pauses > {p['tighten_takes']['remove_pauses_over_s']} s; you flag false starts/repeats; "
        f"uncut stretches over {p['tighten_takes']['max_uncut_take_s']} s get a b-roll cutaway from the event's pool",
        f"runtime {p['runtime_min'][0]}-{p['runtime_min'][1]} min; at most {t['max_items_per_20min']} text items per 20 min",
        "ending: " + st["ending"]["current"],
    ])


def compact_groups(groups):
    return "\n".join(f"{g['id']} day {g['day']} {g['start'][11:16]}-{g['end'][11:16]} \"{g['name']}\" "
                     f"{'KEEP' if g['keep'] else 'DROP'} footage {g['footage_s']:.0f}s clips {' '.join(g['clips'])}"
                     for g in groups)


def compact_logs(clips, logs, day_of):
    out = []
    for c in sorted(clips.values(), key=lambda c: c["captured_at"]):
        lg = logs.get(c["clip"])
        if not lg:
            out.append(f"{c['clip']} | day {day_of.get(c['clip'], '?')} {c['captured_at'][11:16]} | {c['duration']:.0f} | UNLOGGED")
            continue
        fl = ",".join(k for k in G.QUALITY_FLAGS if lg["quality"].get(k)) or "-"
        sp = lg["speech"]["summary"][:100] if lg["speech"]["has_speech"] else "-"
        out.append(f"{c['clip']} | day {day_of.get(c['clip'], '?')} {c['captured_at'][11:16]} | {c['duration']:.0f} | "
                   f"{lg['shot_type']} | {lg['place']['name']} | {','.join(lg['scene_role'])} | {lg['energy']:.2f} | "
                   f"{lg['best_moment']['sizzle_score']:.2f} | {fl} | {lg['summary'][:120]} | {sp}")
    return "\n".join(out)


def compact_transcripts(words, clips, thr, logs=None):
    out = []
    logs = logs or {}
    for cid in sorted(words, key=lambda x: clips[x]["captured_at"] if x in clips else ""):
        ws = words[cid]
        if not ws or cid not in clips:
            continue
        toks = []
        for i, w in enumerate(ws):
            toks.append(f"{i}:{w['word']}")
            if i + 1 < len(ws) and ws[i + 1]["start"] - w["end"] > thr:
                toks.append("/")
        lang = logs.get(cid, {}).get("speech", {}).get("language", "en")
        warn = f" [LOW CONFIDENCE: speech is {lang}, transcribed as English]" if lang != "en" else ""
        out.append(f"{cid}{warn}: " + " ".join(toks))
    return "\n".join(out)


def music_choices(lib):
    return [i for i in lib["items"] if i["type"] == "music" and i["cache_path"] and i["name"]]


# ---------------------------------------------------------------- story checks (code)

def performance(lg):
    """A show/performance shot: audience footage is shaky/dark by nature, so quality flags don't disqualify it."""
    return lg["shot_type"] in ("action", "crowd-party") and not lg["quality"]["black"] and \
        any(re.search(rf"\b{w}", (lg["summary"] + " " + lg["action"]).lower()) for w in PERF_WORDS)


def sanitize(story, clips, logs, words, groups, lib, sizzle_rng):
    """Drop anything the LLM got structurally wrong; return (story, problems)."""
    probs = []
    gmap = {g["id"]: g for g in groups}
    gof = {c: g["id"] for g in groups for c in g["clips"]}

    def ok_take(tk, where):
        ws = words.get(tk["clip"], [])
        if tk["clip"] not in clips:
            probs.append(f"{where}: unknown clip {tk['clip']}")
            return False
        if not (0 <= tk["in_word"] <= tk["out_word"] < len(ws)):
            probs.append(f"{where}: {tk['clip']} words {tk['in_word']}-{tk['out_word']} outside 0-{len(ws) - 1}")
            return False
        keep = [s for s in tk["cut_spans"] if tk["in_word"] <= s["from"] <= s["to"] <= tk["out_word"]]
        if len(keep) != len(tk["cut_spans"]):
            probs.append(f"{where}: dropped {len(tk['cut_spans']) - len(keep)} cut_spans outside the take")
        tk["cut_spans"] = keep
        return True

    seen, sz = set(), []
    for k, v in (("sizzle", []), ("establishing", None), ("intro", None), ("title_text", None), ("title_sub", None),
                 ("vo_script", ""), ("context_lines", [])):
        story.setdefault(k, v)
    for p in story["sizzle"]:
        c = p["clip"]
        if c not in logs or c in seen or (G.flagged(logs.get(c)) and not performance(logs[c])):
            probs.append(f"sizzle: dropped {c} ({'unknown' if c not in logs else 'repeat' if c in seen else 'quality-flagged'})")
            continue
        seen.add(c)
        sz.append(p)
    if len(sz) > sizzle_rng[1]:
        probs.append(f"sizzle: {len(sz)} picks, trimmed to {sizzle_rng[1]}")
        sz = sz[:sizzle_rng[1]]
    if len(sz) < sizzle_rng[0] and sizzle_rng[0]:
        probs.append(f"sizzle: only {len(sz)} valid picks (want >= {sizzle_rng[0]})")
    story["sizzle"] = sz
    if story["establishing"] and story["establishing"]["clip"] not in logs:
        probs.append(f"establishing: unknown clip {story['establishing']['clip']}")
        best = max(logs.values(), key=lambda l: ("establishing" in l["scene_role"] or l["shot_type"] in ("drone", "establishing"),
                                                  not G.flagged(l), l["best_moment"]["sizzle_score"]))
        story["establishing"] = {"clip": best["clip"], "why": "code fallback: best establishing-role clip"}
    for k in ("intro", "reflection"):
        if story.get(k) and not ok_take(story[k], k):
            story[k] = None
    evs, used = [], set()
    for ev in story["events"]:
        g = gmap.get(ev["group"])
        if not g or not g["keep"] or ev["group"] in used:
            probs.append(f"events: dropped {ev['group']} ({'unknown' if not g else 'not kept' if not g['keep'] else 'duplicate'})")
            continue
        used.add(ev["group"])
        tks = []
        for n, tk in enumerate(ev["takes"]):
            if gof.get(tk["clip"]) != ev["group"]:
                probs.append(f"{ev['group']}: take {tk['clip']} is not in this group, dropped")
            elif ok_take(tk, f"{ev['group']} take {n}"):
                tks.append(tk)
        ev["takes"] = tks
        pool = [c for c in dict.fromkeys(ev["montage_pool"]) if gof.get(c) == ev["group"] and c in logs]
        if len(pool) != len(ev["montage_pool"]):
            probs.append(f"{ev['group']}: dropped {len(ev['montage_pool']) - len(pool)} pool clips not in this group")
        ev["montage_pool"] = pool
        evs.append(ev)
    order = [g["id"] for g in groups]
    story["events"] = sorted(evs, key=lambda e: order.index(e["group"]))
    names = {m["name"] for m in music_choices(lib)}
    bad = [m["track"] for m in story["music"] if m["track"] not in names]
    if bad:
        probs.append(f"music: dropped unknown tracks {bad}")
    story["music"] = [m for m in story["music"] if m["track"] in names]
    return story, probs


# ---------------------------------------------------------------- assembly (code)

class Asm:
    def __init__(self, job, style, clips, logs, words, groups, lib):
        self.job, self.st, self.clips, self.logs, self.words, self.groups, self.lib = job, style, clips, logs, words, groups, lib
        self.gof = {c: g["id"] for g in groups for c in g["clips"]}
        self.cont = G.continuation(job)  # continuing the creator's own edit: the creator's used source ranges are never reused
        self.gmap = {g["id"]: g for g in groups}
        gp = json.loads((job / "edit/groups.json").read_text()).get("params", {}) if (job / "edit/groups.json").exists() else {}
        self.local_offset_h = gp.get("local_offset_h", 0.0)
        self.notes = []

    def window(self, clip, dur, center=None):
        c, lg = self.clips[clip], self.logs.get(clip)
        if center is None:
            center = lg["best_moment"]["t"] + lg["best_moment"]["dur"] / 2 if lg else c["duration"] / 2
        rngs = [(u["in"], min(u["out"], c["duration"])) for u in (lg["usable"] if lg else []) if u["out"] > u["in"]]
        rng = next((r for r in rngs if r[0] <= center <= r[1]), max(rngs, key=lambda r: r[1] - r[0]) if rngs else (0, c["duration"]))
        d = min(dur, rng[1] - rng[0])
        s = min(max(center - d / 2, rng[0]), rng[1] - d)
        return r3(s), r3(s + d)

    def excluded(self):
        """Clips whose rotation flag is wrong (input/rotation_overrides.json) or changes mid-clip: CapCut applies the
        file's flag itself, so they cannot be made upright reliably. Never used anywhere."""
        if not hasattr(self, "_excl"):
            f = self.job / "input/rotation_overrides.json"
            d = json.loads(f.read_text()) if f.exists() else {}
            self._excl = {k for k in d if not k.startswith("_") and k != "rotation_changes"} \
                | set(d.get("rotation_changes", [])) \
                | {c for c, lg in self.logs.items()  # the shot log says the picture itself is rotated: CapCut can't fix it
                   if re.search(r"rotat|sideways|upside[- ]down", (lg["summary"] + " " + lg["quality"]["notes"]).lower())}
        return self._excl

    def shot(self, clip, dur_rng, role, reason, center=None, reuse=False):
        if clip in self.excluded():
            note = f"{clip}: excluded (wrong or mid-clip rotation flag; CapCut would show it sideways)"
            if note not in self.notes:
                self.notes.append(note)
            return None
        lg = self.logs.get(clip)
        want = min(max(lg["best_moment"]["dur"] if lg else mid(dur_rng), dur_rng[0]), dur_rng[1])
        taken = self.shown.setdefault(clip, [])
        D = self.clips[clip]["duration"]
        sweep = [D * f for f in (0.25, 0.75, 0.5, 0.1, 0.9)] + [x * 0.5 for x in range(int(D * 2) + 1)]
        for c in [center] + sweep:  # never show the same footage twice, never a damaged/white/black/whip window
            s, e = self.window(clip, want, c)
            if (reuse or not any(s < b and a < e for a, b in taken)) and not self.bad_picture(clip, s, e):
                break
        else:
            if role != "cutaway":  # cutaway callers try the next clip and report only when every source is spent
                self.notes.append(f"{clip}: no unused window for a {role} shot, skipped")
            return None
        taken.append((s, e))
        if e - s < dur_rng[0] * 0.5:
            self.notes.append(f"{clip}: too short for a {role} shot ({e - s:.2f}s), skipped")
            return None
        return {"clip": clip, "start": s, "end": e, "role": role, "volume": 0.0, "text": "", "reason": reason}

    def damage(self, clip):
        """Damaged picture windows named in the shot log's quality notes: '18-26s', '07:14-07:16', 'first ~4s',
        'last 3 s', 'around 00:16' (+-0.5 s)."""
        lg = self.logs.get(clip)
        if not lg:
            return []
        notes, dur = lg["quality"]["notes"], lg["duration"]
        sec = lambda v: int(v.split(":")[0]) * 60 + float(v.split(":")[1]) if ":" in v else float(v)
        num = r"(\d{1,2}:\d{2}(?:\.\d+)?|\d+(?:\.\d+)?)"
        out = []
        for a, b in re.findall(num + r"\s*s?\s*(?:-|–|to)\s*~?" + num + r"\s*s?", notes):
            x, y = sec(a), sec(b)
            if 0 <= x < y <= dur + 1:
                out.append((x, y))
        for w, v in re.findall(r"\b(first|last|opening|final)\s*~?\s*" + num + r"\s*s", notes, flags=re.I):
            v = sec(v)
            out.append((0.0, v) if w.lower() in ("first", "opening") else (max(0.0, dur - v), dur))
        for v in re.findall(r"(?:around|at|near)\s*~?\s*(\d{1,2}:\d{2}(?:\.\d+)?)(?!\s*(?:-|–|to))", notes):
            v = sec(v)
            out.append((max(0.0, v - 0.5), v + 0.5))
        return out

    def gate(self, clip, a, b):
        """Proxy picture gate over [a, b] source seconds, every frame: >= 3 frames above GATE_WHITE or below GATE_BLACK
        (white-out / black), and whips = >= 6 consecutive frames with YDIF >= GATE_WHIP (sustained motion smear).
        Returns bad source intervals."""
        key = f"{clip}@{a:.2f}-{b:.2f}"
        if key not in self.gate_cache or not isinstance(self.gate_cache[key], dict):
            r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{a:.3f}", "-to", f"{b:.3f}", "-i",
                                str(self.job / self.clips[clip]["proxy"]), "-vf",
                                "signalstats,metadata=print:file=-", "-f", "null", "-"], capture_output=True, text=True)
            y = [float(x.split("=")[1]) for x in r.stdout.split() if x.startswith("lavfi.signalstats.YAVG=")]
            d = [float(x.split("=")[1]) for x in r.stdout.split() if x.startswith("lavfi.signalstats.YDIF=")]
            self.gate_cache[key] = {"y": y, "d": d}
        y, d = self.gate_cache[key]["y"], self.gate_cache[key]["d"]
        step = 1 / self.clips[clip]["fps"]
        bad = []

        def runs(flags, need):
            k = 0
            for i, f in enumerate(flags + [False]):
                if f:
                    k += 1
                    continue
                if k >= need:
                    bad.append((a + (i - k) * step, min(b, a + i * step)))
                k = 0
        lg_ = self.logs[clip]  # a dark stage or a glowworm cave is the scene itself, not a black frame
        black = 8 if performance(lg_) or lg_["qc_measured"]["yavg_mean"] < 45 else GATE_BLACK
        runs([v > GATE_WHITE or v < black for v in y], 3)
        occ = self.occlusion(clip, a, b)
        bad += occ
        n_extreme = len(bad)
        base = statistics.median(d[1:]) if len(d) > 2 else 0.0  # whip = motion far above this shot's own baseline
        runs([i > 0 and v >= max(GATE_WHIP, 2 * base) for i, v in enumerate(d)], 6)
        self.last_whips = bad[n_extreme:]
        merged = []
        for x, z in sorted(bad):
            if merged and x <= merged[-1][1] + step:
                merged[-1] = (merged[-1][0], max(merged[-1][1], z))
            else:
                merged.append((x, z))
        return merged

    def occlusion(self, clip, a, b, fps=10):
        """Lens occlusion (shoulder, strap, phone): one frame quadrant falls below half its own median brightness for
        >= 0.5 s. Frames are area-averaged to 2x2, so each byte is a quadrant mean."""
        key = f"occ:{clip}@{a:.2f}-{b:.2f}"
        if key not in self.gate_cache:
            r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{a:.3f}", "-to", f"{b:.3f}", "-i",
                                str(self.job / self.clips[clip]["proxy"]), "-vf", f"fps={fps},scale=2:2:flags=area,format=gray",
                                "-f", "rawvideo", "-"], capture_output=True)
            q = r.stdout
            self.gate_cache[key] = [list(q[i:i + 4]) for i in range(0, len(q) - 3, 4)]
        fr = self.gate_cache[key]
        if len(fr) < fps:
            return []
        meds = [statistics.median(f[k] for f in fr) for k in range(4)]
        # calibrated: a strap/shoulder over the lens takes a quadrant to near black (8-17 vs median 44);
        # a dim corner of a selfie only halves (~23 vs 48)
        low = [any(meds[k] > 30 and f[k] < min(0.4 * meds[k], 20) and
                   all(f[j] >= 0.8 * meds[j] for j in range(4) if j != k) for k in range(4)) for f in fr]  # one corner only
        out, run0 = [], None
        for i, flag in enumerate(low + [False]):
            if flag and run0 is None:
                run0 = i
            elif not flag and run0 is not None:
                if i - run0 >= fps // 2:
                    out.append((a + run0 / fps, min(b, a + i / fps)))
                run0 = None
        return out

    def bad_picture(self, clip, a, b):
        dmg = [(max(a, x), min(b, y)) for x, y in self.damage(clip) + self.pic_overrides(clip) if y > a and x < b]
        return sorted(set(dmg + self.gate(clip, a, b)))

    def take_segs(self, tk, role, tag):
        if tk["clip"] in self.excluded():
            self.notes.append(f"{tk['clip']}: take dropped, excluded (wrong or mid-clip rotation flag)")
            return []
        ws, fix = self.words[tk["clip"]], self.st["fixes"]["tighten_takes"] and not tk.get("emotional_peak")
        tt = self.st["pacing"]["tighten_takes"]
        drop = set()  # the story's cut_spans always apply, protected or not (only pause-tightening is optional)
        if tt["remove_false_starts"]:
            for sp in tk["cut_spans"]:
                drop |= set(range(sp["from"], sp["to"] + 1))
        hurt = set()  # damaged picture is covered by a cutaway (usable() subtracts it); words are never cut for it
        used = (self.cont or {}).get("used_before", {}).get(tk["clip"], [])
        hurt |= {i for i in range(tk["in_word"], tk["out_word"] + 1)
                 if any(a_ - 0.05 <= (ws[i]["start"] + ws[i]["end"]) / 2 <= b_ + 0.05 for a_, b_ in used)}
        keep = [i for i in range(tk["in_word"], tk["out_word"] + 1) if i not in drop and i not in hurt]
        if not keep:
            return []
        ends = lambda i: ws[i]["word"].rstrip('"\'').endswith(END_PUNCT)
        punct = any(ends(i) for i in keep)  # unpunctuated transcripts: sentence rules cannot apply
        if punct and not ends(keep[-1]) and not tk.get("ending_button"):  # out-point on a sentence end
            last = max(i for i in keep if ends(i))
            keep = [i for i in keep if i <= last]
        runs = []
        for i in keep:
            if runs and i == runs[-1][-1] + 1 and (not fix or ws[i]["start"] - ws[i - 1]["end"] <= tt["remove_pauses_over_s"]):
                runs[-1].append(i)
            else:
                runs.append([i])
        # A pause cut that leaves a fragment shorter than the style's shortest body shot makes a stutter of
        # jump cuts ("No," / "So," / "yeah."). Fold such a fragment back across its smaller pause instead;
        # never across an LLM cut span (that would bring dropped words back).
        min_s = self.st["pacing"]["body_median_shot_s"][0]
        rd = lambda r: ws[r[-1]]["end"] - ws[r[0]]["start"]
        gap = lambda a, b: ws[b[0]]["start"] - ws[a[-1]]["end"] if b[0] == a[-1] + 1 else None
        while fix:
            cand = []
            for i, r in enumerate(runs):
                if rd(r) < min_s:
                    for j in (i - 1, i + 1):
                        if 0 <= j < len(runs):
                            g = gap(runs[min(i, j)], runs[max(i, j)])
                            if g is not None:
                                cand.append((rd(r), g, min(i, j)))
            if not cand:
                break
            _, _, k = min(cand)
            runs[k:k + 2] = [runs[k] + runs[k + 1]]
        starts = lambda i: i == 0 or ends(i - 1)
        if punct and fix:  # a fragment shorter than the shortest body shot that is not a whole sentence is dropped
            short = [r for r in runs if rd(r) < min_s and not (starts(r[0]) and ends(r[-1]))
                     and not (tk.get("ending_button") and r is runs[-1])]
            if short and len(short) < len(runs):
                runs = [r for r in runs if r not in short]
        dur = self.clips[tk["clip"]]["duration"]
        segs = []
        for n, run in enumerate(runs):
            nxt_w = ws[run[-1] + 1]["start"] if run[-1] + 1 < len(ws) else dur
            prv_w = ws[run[0] - 1]["end"] if run[0] > 0 else 0.0
            s = max(prv_w, ws[run[0]]["start"] - PREROLL_S, 0.0)  # in-point never inside a word (WhisperX starts run late)
            e = min(ws[run[-1]]["end"] + TAIL_S, dur, max(nxt_w, ws[run[-1]]["end"]))  # tail never plays the next word
            tz = [r_ for c_, rs_ in ((self.cont or {}).get("teaser_ranges", {}) or {}).items() if c_ == tk["clip"] for r_ in rs_]
            for a_, b_ in tz:  # a payoff take runs on to the end of the teaser range the creator's cold open used (its beat)
                if a_ <= ws[run[-1]]["end"] <= b_ + 0.05 and run is runs[-1]:
                    e = max(e, min(b_, nxt_w, dur))
            for a_, b_ in used:  # never a frame of a range they already used
                if s < b_ and a_ < e:
                    if a_ > s:
                        e = min(e, a_)
                    else:
                        s = max(s, b_)
            if e - s <= 0.05:
                continue
            segs.append({"clip": tk["clip"], "start": r3(s), "end": r3(e), "role": role, "volume": 1.0,
                         "text": " ".join(ws[i]["word"] for i in run), "take_group": tag,
                         "protected": bool(tk.get("emotional_peak") or (tk.get("ending_button") and run is runs[-1])),
                         "picture": self.picture_take(tk["clip"]),
                         "reason": f"{tag} run {n + 1}/{len(runs)}: {tk['why'][:80]}"})
        return segs

    def picture_take(self, clip):
        """A selfie-walk, POV tour or reveal: the picture carries the scene; cutaways would hide it."""
        lg = self.logs.get(clip)
        if not lg:
            return False
        txt = (lg["summary"] + " " + lg["action"]).lower()
        return lg["shot_type"] == "selfie-walk" or any(re.search(rf"\b{w}", txt) for w in PICTURE_WORDS)

    def in_word_gap(self, clip, a, b, min_gap=0.15):
        """True when [a, b] touches no word and the silence around it is >= min_gap: cutting there never cuts speech."""
        ws = self.words.get(clip, [])
        if any(w["start"] < b and a < w["end"] for w in ws):
            return False
        prev = max((w["end"] for w in ws if w["end"] <= a), default=a - 1)
        nxt = min((w["start"] for w in ws if w["start"] >= b), default=b + 1)
        return nxt - prev >= min_gap

    def tour(self, clip):
        lg = self.logs.get(clip)
        return bool(lg) and lg["shot_type"] == "selfie-walk" and \
            bool(re.search(r"\btour\b|walkthrough|walk-through", (lg["summary"] + " " + lg["action"]).lower()))

    def coverable(self, seg):
        """Cutaways go only over static talking heads: never protected moments, never picture-led takes."""
        return not seg.get("protected") and not seg.get("picture")

    def pic_overrides(self, clip):
        if not hasattr(self, "pic_bad"):
            f = self.job / "edit/picture_overrides.json"
            self.pic_bad = {k: v for k, v in json.loads(f.read_text()).items() if not k.startswith("_")} if f.exists() else {}
        return [tuple(x) for x in self.pic_bad.get(clip, [])]

    def usable(self, clip):
        """Shot-log usable[] minus picture a reviewer marked bad in edit/picture_overrides.json {clip: [[a, b], ...]}."""
        if not hasattr(self, "pic_bad"):
            f = self.job / "edit/picture_overrides.json"
            self.pic_bad = {k: v for k, v in json.loads(f.read_text()).items() if not k.startswith("_")} if f.exists() else {}
        out = sorted((w["in"], w["out"]) for w in self.logs[clip]["usable"])
        for a, b in self.pic_bad.get(clip, []) + self.damage(clip):
            nxt = []
            for u0, u1 in out:
                if b <= u0 or a >= u1:
                    nxt.append((u0, u1))
                    continue
                if u0 < a:
                    nxt.append((u0, a))
                if b < u1:
                    nxt.append((b, u1))
            out = nxt
        return out

    def unusable(self, main, overlays, body_events):
        """Dialogue running > UNUSABLE_S outside its clip's usable[] windows (off-face: chin, wall, turned head) keeps
        its audio; the picture gets an on-topic muted cutaway. No b-roll, or a protected moment: kept, noted."""
        pools = {ev["group"]: ev["montage_pool"] for ev, _, _ in body_events}
        for x in main:
            lg = self.logs.get(x["clip"])
            if not lg or x["role"] not in ("talk", "hang", "reflection") or not lg["usable"]:
                continue
            gaps, cur = [], x["start"]
            for a, b in self.usable(x["clip"]) + [(x["end"], x["end"])]:
                if a > cur:
                    gaps.append((cur, min(a, x["end"])))
                cur = max(cur, b)
                if cur >= x["end"]:
                    break
            for g0, g1 in gaps:
                if g1 - g0 <= UNUSABLE_S:
                    continue
                at, end = x["t"] + g0 - x["start"], x["t"] + g1 - x["start"]
                grp = x["section"] if x["section"] in self.gmap else self.gof.get(x["clip"])
                while at < end - 0.5:
                    cov = next((o for o in overlays if o["t"] <= at < o["t"] + o["end"] - o["start"]), None)
                    if cov:
                        at = cov["t"] + cov["end"] - cov["start"]
                        continue
                    need = end - at  # one cutaway spans an off-face line (up to 4.5 s) rather than two stubs
                    s = None if not self.coverable(x) or grp not in self.gmap else self.cutaway(
                        grp, pools, f"cutaway: {x['clip']} {g0:.1f}-{g1:.1f}s off usable (off-face)", at, x["text"], main,
                        overlays, (min(max(need, CUTAWAY_S[0]), 4.5), min(max(need, CUTAWAY_S[1]), 4.5)), repair=True)
                    if not s:
                        self.unusable_open.append((round(at, 1), x["clip"], round(end - at, 1)))
                        self.notes.append(f"{x['clip']} off-usable {g0:.1f}-{g1:.1f}s at {at:.1f}s kept uncovered, accepted "
                                          f"({'protected take' if x.get('protected') else 'picture-led take' if x.get('picture') else 'no relevant same-day-part b-roll'})")
                        break
                    s["t"] = r3(at)
                    overlays.append(s)
                    at += s["end"] - s["start"]

    def repair_sweep(self, main, overlays, body_events):
        """Final overlay pass: every gate hit meant to be covered is checked against the overlays as they now stand and
        each uncovered gap gets an exact-fit cover (never overlapping another overlay; a too-short gap extends the
        previous cover). Nothing moves overlays after this."""
        pools = {ev["group"]: ev["montage_pool"] for ev, _, _ in body_events}
        def union_gaps(a, b):
            cur, gaps = a, []
            for o in sorted(overlays, key=lambda o: o["t"]):
                s0, s1 = o["t"], o["t"] + o["end"] - o["start"]
                if s1 <= cur or s0 >= b:
                    continue
                if s0 > cur + 0.04:
                    gaps.append((cur, s0))
                cur = max(cur, s1)
            if cur < b - 0.04:
                gaps.append((cur, b))
            return gaps
        for h in self.gate_hits:
            if h.get("fix") != "cover":
                continue
            for x in [m_ for m_ in main if m_["clip"] == h["clip"] and m_["start"] < h["src"][1] and h["src"][0] < m_["end"]]:
                a = x["t"] + max(h["src"][0], x["start"]) - x["start"]
                b = x["t"] + min(h["src"][1], x["end"]) - x["start"]
                for g0, g1 in union_gaps(a, b):
                    grp = x["section"] if x["section"] in self.gmap else self.gof.get(x["clip"])
                    cur = g0
                    for _ in range(6):  # a long hit is covered by a chain of cutaways, each exactly abutting the last
                        if cur >= g1 - 0.04 or grp not in self.gmap:
                            break
                        nxt = min((o["t"] for o in overlays if o["t"] > cur + 1e-6), default=1e9)
                        room = nxt - cur
                        if room < 1.0:
                            break
                        want = min(g1 - cur, room)
                        c_ = self.cutaway(grp, pools, f"cutaway: damaged picture {x['clip']} {h['src'][0]:.2f}-{h['src'][1]:.2f}s (sweep)",
                                          cur, x["text"], main, overlays, (min(max(want, 1.0), room), min(max(want, CUTAWAY_S[1]), room)),
                                          repair=True, last_resort=True, host=x["clip"])
                        if not c_:
                            break
                        c_["t"] = r3(cur)
                        c_["end"] = r3(c_["start"] + min(c_["end"] - c_["start"], room))
                        overlays.append(c_)
                        cur = c_["t"] + c_["end"] - c_["start"]
                    if cur >= g1 - 0.04:
                        continue
                    g0 = cur
                    nxt = min((o["t"] for o in overlays if o["t"] > g0 + 1e-6), default=1e9)
                    prv = max((o for o in overlays if o["t"] + o["end"] - o["start"] <= g0 + 0.05), key=lambda o: o["t"], default=None)
                    room = nxt - g0
                    need = g1 - g0
                    grp = x["section"] if x["section"] in self.gmap else self.gof.get(x["clip"])
                    dur = (max(need, min(CUTAWAY_S[0], room)), max(need, min(CUTAWAY_S[1], room)))
                    s_ = None
                    if grp in self.gmap and room >= max(need, 1.0):
                        s_ = self.cutaway(grp, pools, f"cutaway: damaged picture {x['clip']} {h['src'][0]:.2f}-{h['src'][1]:.2f}s (sweep)",
                                          g0, x["text"], main, overlays, dur, repair=True, last_resort=True)
                    if s_ and s_["end"] - s_["start"] >= need - 0.04:
                        s_["t"] = r3(g0)
                        s_["end"] = r3(s_["start"] + min(s_["end"] - s_["start"], room))
                        overlays.append(s_)
                        continue
                    if prv is not None and abs(prv["t"] + prv["end"] - prv["start"] - g0) < 0.06:  # extend the cover before
                        grow = min(g1 - g0 + 0.04, room)
                        if grow >= g1 - g0 - 0.04 and prv["end"] + grow <= self.clips[prv["clip"]]["duration"] and \
                                not self.bad_picture(prv["clip"], prv["end"], prv["end"] + grow):
                            prv["end"] = r3(prv["end"] + grow)

    def final_status(self, edl):
        """Last step before write: every gate hit gets exactly ONE status from the EDL as emitted. 'covered' means the
        union of overlay spans in edl['segments'] covers the hit's timeline span end to end."""
        main = [x for x in edl["segments"] if x["track"] == "main"]
        spans = sorted((o["t"], o["t"] + o["end"] - o["start"]) for o in edl["segments"] if o["track"] == "overlay")
        def covered(a, b):
            cur = a
            for s0, s1 in spans:
                if s0 <= cur + 0.04 and s1 > cur:
                    cur = s1
                if cur >= b - 0.04:
                    return True
            return cur >= b - 0.04
        self.gate_open, self.unusable_open = [], []
        for h in self.gate_hits:
            segs = [x for x in main if x["clip"] == h["clip"] and x["start"] < h["src"][1] and h["src"][0] < x["end"]]
            if not segs:
                h["status"] = h.get("fix", "trimmed")  # no longer in the cut: trimmed/split away
                continue
            ok = all(covered(x["t"] + max(h["src"][0], x["start"]) - x["start"], x["t"] + min(h["src"][1], x["end"]) - x["start"])
                     for x in segs)
            if ok:
                h["status"] = "covered"
            elif h.get("fix", "").startswith("kept"):
                h["status"] = "kept-content"
                self.unusable_open.append((h["src"][0], h["clip"], round(h["src"][1] - h["src"][0], 1)))
            else:
                h["status"] = "open"
                t0 = segs[0]["t"] + max(h["src"][0], segs[0]["start"]) - segs[0]["start"]
                self.gate_open.append({"clip": h["clip"], "src": h["src"], "t": round(t0, 2)})
                if h.get("fix") == "cover":
                    print(f"GATE: {h['clip']} {h['src']} at {t0:.2f}s was to be covered and is NOT in the emitted EDL",
                          file=sys.stderr)
        statuses = [h.get("status") for h in self.gate_hits]
        assert all(st_ in ("covered", "open", "kept-content", "trimmed in-point", "trimmed out-point", "split (word gap)",
                           "outside after trims", "trimmed") for st_ in statuses), statuses
        assert len(self.gate_open) + len(self.unusable_open) + sum(st_ == "covered" for st_ in statuses) <= len(statuses)

    def consolidate(self, overlays, runtime):
        """Repair covers closer than 5 s become one longer cutaway (extend the first clip's window when the footage
        allows); face/cutaway never alternates faster than every 3 s (a < 3 s gap is filled)."""
        overlays.sort(key=lambda o: o["t"])
        i = 0
        while i + 1 < len(overlays):
            a_, b_ = overlays[i], overlays[i + 1]
            a_end = a_["t"] + a_["end"] - a_["start"]
            gap = b_["t"] - a_end
            reps = any(k in a_["reason"] for k in REPAIR_KEYS) or any(k in b_["reason"] for k in REPAIR_KEYS)
            if gap < (5.0 if reps else 3.0):
                want = b_["t"] + b_["end"] - b_["start"] - a_["t"]  # a_ stretched to cover through b_'s end
                src_end = a_["start"] + want
                if want <= 12.0 and src_end <= self.clips[a_["clip"]]["duration"] and \
                        not self.bad_picture(a_["clip"], a_["end"], src_end):
                    a_["end"] = r3(src_end)
                    a_["reason"] += "; merged with the next cover"
                    overlays.pop(i + 1)
                    continue
                if 0 < gap < 3.0:  # can't merge: at least never flash back to the face for < 3 s
                    fill = a_["end"] + gap
                    if fill <= self.clips[a_["clip"]]["duration"] and not self.bad_picture(a_["clip"], a_["end"], fill):
                        a_["end"] = r3(fill)
            i += 1

    def faces_runs(self, main, overlays, body_events):
        FACES_RUN_MAX_S = self.st["pacing"]["tighten_takes"]["max_stretch_without_cutaway_s"]
        mt = self.st["pacing"]["montage_shot_s"]
        pools = {ev["group"]: ev["montage_pool"] for ev, _, _ in body_events}
        day_pools = {}
        for g, pool in pools.items():
            day_pools.setdefault(self.gmap[g]["day"], []).extend(pool)
        talky = ("talk", "hang", "reflection")
        breaks = sorted((o["t"], o["t"] + o["end"] - o["start"]) for o in overlays)
        run0 = None
        self.unbroken = []
        for n, seg in enumerate(main + [None]):
            if seg is not None and seg["role"] in talky and self.coverable(seg):
                run0 = seg["t"] if run0 is None else run0
                continue
            if run0 is None:
                continue
            last = main[n - 1]
            run1 = last["t"] + last["end"] - last["start"]
            joins = [x["t"] for x in main if run0 < x["t"] < run1]
            a = run0
            while True:
                nxt = next((b for b in breaks if b[1] > a and b[0] < run1), None)
                stop = nxt[0] if nxt else run1
                if stop - a <= FACES_RUN_MAX_S:
                    if not nxt:
                        break
                    a = nxt[1]
                    continue
                d = mid(mt)
                target = a + FACES_RUN_MAX_S - d
                hold = mid(self.st["text"]["section_label"]["hold_s"])
                in_label = lambda x: any(li["t"] - d <= x < li["t"] + hold for li in self.label_at.values() if li and "t" in li)
                cand = [j for j in joins if a + 5 < j <= target and not in_label(j)]
                at = cand[-1] if cand else target
                while in_label(at) and at > a + 1:  # never cover the shot a section label is typed over
                    at -= 0.5
                under = next(x for x in main if x["t"] <= at < x["t"] + x["end"] - x["start"])
                g = under["section"] if under["section"] in self.gmap else self.gof.get(under["clip"])
                shot = self.cutaway(g, pools, f"cutaway: faces-only run > {FACES_RUN_MAX_S}s", at, under["text"],
                                    main, overlays) if g in self.gmap else None
                if not shot:
                    self.unbroken.append((round(a, 1), round(stop - a, 1), g))
                    self.notes.append(f"faces-only run at {a:.1f}s lasts {stop - a:.1f}s: no unused b-roll in {g} or its day")
                    if not nxt:
                        break
                    a = nxt[1]
                    continue
                shot["t"] = r3(at)
                overlays.append(shot)
                breaks = sorted(breaks + [(shot["t"], shot["t"] + shot["end"] - shot["start"])])
                a = shot["t"] + shot["end"] - shot["start"]
            run0 = None

    BROLL = ("scenic", "establishing", "food", "transit", "action", "crowd-party", "drone", "interior", "other")

    NIGHT_WORDS = ("night", "nighttime", "night-time", "4am", "4 am", "after dark", "evening", "neon", "lamp-lit", "streetlight")
    DAY_WORDS = ("daylight", "sunlit", "sunny", "midday", "morning", "afternoon", "sunset", "sunrise", "bright sky", "blue sky",
                 "beach", "bay", "sea ", "ocean", "boats", "rain")

    def night(self, clip):
        """Night vs day from the footage (shot-log words), else the local clock: 19:00-06:00 = night (a tropical
        March evening is still light at 18:30; an 18:00 rule put sunset footage over a 4 a.m. debrief)."""
        lg = self.logs.get(clip)
        txt = (lg["summary"] + " " + lg["action"]).lower() if lg else ""
        if any(w in txt for w in self.NIGHT_WORDS):
            return True
        if any(w in txt for w in self.DAY_WORDS):
            return False
        return not 6 <= (G.ts(self.clips[clip]["captured_at"]).hour + self.local_offset_h) % 24 < 19

    def is_broll(self, c):
        """Scenic-type shots, plus people shots the creator is not in (a dinner table, a crowd): usable as cutaways."""
        lg = self.logs[c]
        return lg["shot_type"] in self.BROLL or (lg["shot_type"] == "hang" and not lg["people"][userenv.ON_CAMERA])

    def cutaway_sources(self, group, pools):
        def broll(g):
            return [c for c in self.gmap[g]["clips"] if c in self.logs and not G.flagged(self.logs[c])
                    and self.is_broll(c)]
        ids = [g["id"] for g in self.groups]
        k = ids.index(group)  # neighbouring events on the same day only: same light, same place, same story beat
        same_day = [ids[j] for j in (k - 1, k + 1) if 0 <= j < len(ids) and self.gmap[ids[j]]["day"] == self.gmap[group]["day"]]
        out = list(pools.get(group, [])) + broll(group)
        for g in same_day:
            out += list(pools.get(g, [])) + broll(g)
        return list(dict.fromkeys(out))

    def policy(self):
        """Job style repair policy. Default (channel style): same-event first, repeats >= 30 s, last resort in-event.
        Strict style: cover only with same-event, never-shown footage; flaws up to let_play_max_s play."""
        pol = {"sources": "default", "let_play_max_s": 0.0, "last_resort": True, "repeat_footage": True}
        pol.update(self.st.get("repair_policy", {}))
        return pol

    def cutaway(self, group, pools, reason, at, context, main, overlays, dur=None, repair=False, last_resort=False, host=None):
        """Pick b-roll by content: never a clip on screen in the previous RECENT_S; prefer shot-log keyword overlap
        with the words being spoken; then pool order."""
        mt = dur or CUTAWAY_S
        recent = {x["clip"] for x in main + overlays  # on screen within RECENT_S either side
                  if "t" in x and x["t"] < at + mid(mt) + RECENT_S and x["t"] + x["end"] - x["start"] > at - RECENT_S}
        said = {w[:5] for w in re.findall(r"[a-zà-ÿ]{5,}", context.lower()) if w not in GENERIC and w[:5] not in STOP}
        day = self.gmap[group]["day"]
        ref = self.night(self.gmap[group]["clips"][0])
        same_light = lambda c: self.night(c) == ref  # never a daylight shot over a night scene, or the reverse
        whole_day = list(dict.fromkeys(c for g in self.groups if g["day"] == day for c in g["clips"]
                                       if c in self.logs and (not G.flagged(self.logs[c]) or (repair and c in self.protected))
                                       and same_light(c)
                                       and self.is_broll(c)))
        own = set(self.gmap[group]["clips"])
        near = [c for c in self.cutaway_sources(group, pools) if c in own or same_light(c)]
        tiers = [[c for c in near if c not in recent]]  # never a repeat in 60 s
        if repair:  # a repair may repeat a clip last on screen >= REPAIR_REPEAT_S away: the event's own footage first
            near30 = {x["clip"] for x in main + overlays if "t" in x and x["t"] < at + mid(mt) + REPAIR_REPEAT_S
                      and x["t"] + x["end"] - x["start"] > at - REPAIR_REPEAT_S}
            tiers += [[c for c in near if c in recent and c not in near30]]
        tiers += [[c for c in whole_day if c not in recent]]
        if repair:
            tiers += [[c for c in whole_day if c in recent and c not in near30]]
        room = {self.gof.get(o["clip"]) for o in overlays if "t" in o and abs(o["t"] - at) < 10}
        own_ev_pre = [c for c in self.gmap[group]["clips"] + list(pools.get(group, [])) if c in self.logs and self.is_broll(c)]
        if repair and host and host in self.logs and self.is_broll(host):  # the scene's own clip, another clean window
            tiers = [[host]] + tiers
            recent.discard(host)
        if repair and self.policy()["sources"] == "same_event_unseen":  # the creator's style: the event's own, never-shown footage
            tiers = [[c for c in list(own_ev_pre) if c not in recent or c == host]]
            last_resort = False
        srcs = [c for c in dict.fromkeys(x for t in tiers for x in t) if (repair or c not in self.protected) and c not in self.excluded()
                and self.gof.get(c) not in room]  # never the same room twice within 10 s

        def score(c):
            lg = self.logs[c]
            hay = " ".join(str(x) for x in (lg["summary"], lg["action"], lg["place"]["name"], lg["shot_type"])).lower()
            return len(said & {w[:5] for w in re.findall(r"[a-zà-ÿ]{5,}", hay) if w not in GENERIC})
        own_ev = set(self.gmap[group]["clips"]) | set(pools.get(group, []))
        near_set = set(near)
        # own event: always; a repair may use a same-light neighbour event on 1 shared content word; anything else
        # (and every variety cutaway from another event) needs 2 shared content words
        linked = [c for c in srcs if c in own_ev or score(c) >= 2 or (repair and c in near_set and score(c) >= 1)]
        if not linked and last_resort:  # damaged picture must never show: the event's own or a neighbour's b-roll, flagged
            linked, reason = [c for c in srcs if c in near_set or c in own_ev], reason + " (last resort: no keyword link)"
        srcs = linked
        tier = {c: next(i for i, t in enumerate(tiers) if c in t) for c in srcs}
        for c in sorted(srcs, key=lambda c: (tier[c], -score(c))):
            # a repair may reuse footage shown earlier, but never a clip on screen in the last RECENT_S
            s = self.shot(c, mt, "cutaway", reason + (f"; matches '{context[:40]}'" if score(c) else "")
                          + ("; repeat >= 30 s" if c in recent else ""), reuse=repair)
            if s:
                return s
        return None

    def orientation(self, clip):
        """input/rotation_overrides.json (display rotation verified by eye) wins over the file's rotation flag."""
        if not hasattr(self, "rot"):
            f = self.job / "input/rotation_overrides.json"
            self.rot = {k: v for k, v in json.loads(f.read_text()).items() if not k.startswith("_")} if f.exists() else {}
        if clip in self.rot:
            c = self.clips[clip]
            w, h = c["width"], c["height"]
            if abs(c.get("_probe", {}).get("rotation", 0)) % 180 == 90:  # manifest dims have the file flag applied
                w, h = h, w
            if abs(self.rot[clip]) % 180 == 90:
                w, h = h, w
            return "portrait" if h > w else "landscape"
        return self.clips[clip]["orientation"]

    def face_shot(self, seg):
        lg = self.logs.get(seg["clip"])
        return bool(lg) and (lg["shot_type"] in ("selfie-talk", "selfie-walk", "hang")
                             or seg["role"] in ("talk", "hang", "reflection"))

    def has_face(self, seg):
        lg = self.logs.get(seg["clip"])
        return bool(lg) and (lg["people"][userenv.ON_CAMERA] or lg["shot_type"].startswith("selfie"))

    def luma(self, clip, t):
        key = f"{clip}@{t:.3f}"
        if key not in self.luma_cache:
            proxy = self.job / self.clips[clip]["proxy"]
            r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(t, 0):.3f}", "-i", str(proxy), "-frames:v", "1", "-vf",
                                "signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-", "-f", "null", "-"],
                               capture_output=True, text=True)
            vals = [float(x.split("=")[1]) for x in r.stdout.split() if x.startswith("lavfi.signalstats.YAVG=")]
            self.luma_cache[key] = vals[0] if vals else None
        return self.luma_cache[key]

    def luma_joins(self, main, overlays, body_events):
        """Cover tighten-joins (same take) whose last/first frames jump in mean luma by > LUMA_JUMP with a muted cutaway."""
        cache = self.job / "work/luma-cache.json"
        self.luma_cache = json.loads(cache.read_text()) if cache.exists() else {}
        pools = {ev["group"]: ev["montage_pool"] for ev, _, _ in body_events}
        day_pools = {}
        for g, pool in pools.items():
            day_pools.setdefault(self.gmap[g]["day"], []).extend(pool)
        fps = self.clips[main[0]["clip"]]["fps"] if main else 30
        mt = self.st["pacing"]["montage_shot_s"]
        self.luma_fixed, self.luma_open, self.luma_exempt = [], [], []
        for a, b in zip(main, main[1:]):
            if a["clip"] != b["clip"] or a["role"] not in ("talk", "hang", "reflection") or b["role"] not in ("talk", "hang", "reflection"):
                continue  # every join inside the same clip, across takes too
            fa = [self.luma(a["clip"], a["end"] - k / fps) for k in (1, 2, 3)]
            fb = [self.luma(b["clip"], b["start"] + k / fps) for k in (0, 1, 2)]
            if None in fa or None in fb:
                continue
            la, lb = sum(fa) / 3, sum(fb) / 3
            if abs(la - lb) / max(min(la, lb), 1) <= LUMA_JUMP:
                continue
            if any(o["t"] <= b["t"] <= o["t"] + o["end"] - o["start"] for o in overlays):
                continue
            g = b["section"] if b["section"] in self.gmap else self.gof.get(b["clip"])
            at = max(b["t"] - mid(mt) / 2, a["t"])
            shot = self.cutaway(g, pools, f"cutaway: luma jump {la:.0f}->{lb:.0f} at tighten-join", at,
                                a["text"] + " " + b["text"], main, overlays, repair=True, last_resort=True) \
                if g in self.gmap and not self.tour(b["clip"]) else None
            if shot:
                shot["t"] = r3(at)
                overlays.append(shot)
                self.luma_fixed.append(b["t"])
            elif self.tour(b["clip"]):
                self.luma_exempt.append(b["t"])  # a room-to-room tour: the light change is the content
            else:  # no b-roll: nudge the in-point (<= 0.5 s) to the first frame within LUMA_JUMP of the outgoing frame
                nud = next((k / 10 for k in range(1, 6) if b["start"] + k / 10 < b["end"] - 0.3 and
                            (v := self.luma(b["clip"], b["start"] + k / 10)) is not None and
                            abs(la - v) / max(min(la, v), 1) <= LUMA_JUMP), None)
                if nud:
                    b["start"] = r3(b["start"] + nud)
                    self.luma_fixed.append(b["t"])
                    self.notes.append(f"luma jump at {b['t']:.2f}s ({b['clip']}): in-point nudged +{nud:.1f}s to a matching frame")
                    continue
                self.luma_open.append((b["t"], round(la), round(lb)))
                self.notes.append(f"luma jump {la:.0f}->{lb:.0f} at {b['t']:.2f}s ({b['clip']}): no unused b-roll in the event or its day")
        cache.parent.mkdir(exist_ok=True)
        cache.write_text(json.dumps(self.luma_cache))
        (self.job / "work/gate-cache.json").write_text(json.dumps(self.gate_cache))

    def matches(self, label, clip):
        """Label <-> shot log keyword match: accents folded; 4-letter stems, 3 for long label words (so Portuguese
        labels match English logs: 'Folclorico' ~ 'folkloric')."""
        fold = lambda x: unicodedata.normalize("NFKD", str(x)).encode("ascii", "ignore").decode().lower()
        toks = [(t[:3] if len(t) >= 6 else t[:4]) for t in re.findall(r"[a-z]+", fold(label)) if len(t) >= 4]
        lg = self.logs.get(clip)
        if not toks or not lg:
            return False
        hay = fold(" ".join(str(x) for x in (lg["place"]["name"], lg["place"]["kind"], lg["shot_type"], lg["summary"], lg["action"])))
        words = re.findall(r"[a-z]+", hay)
        return any(any(w.startswith(t) for w in words) for t in toks)

    def label_text(self, ev):
        """The story's label, typed on the event's first shot. A story event with label: null gets no label; an
        old story without the key falls back to the group name. Code never invents one."""
        if "label" in ev:
            return ev["label"]
        return self.gmap[ev["group"]]["name"]

    def build(self, story):
        st, P = self.st, self.st["pacing"]
        self.notes, self.shown, self.label_at, self.labels_dropped, self.as_cutaway = [], {}, {}, [], []
        for c, rs in (self.cont or {}).get("used_before", {}).items():
            self.shown[c] = [tuple(r) for r in rs]
        self.gate_open, self.unusable_open, self.walk_whips, self.last_whips = [], [], 0, []
        gc = self.job / "work/gate-cache.json"
        self.gate_cache = json.loads(gc.read_text()) if gc.exists() else {}
        self.protected = {c for c, lg in self.logs.items() if performance(lg)}
        main, text, overlays = [], [], []
        # 1. establishing shot under the location title
        lt = st["hook"]["location_title"]
        title_dur = lt["anim_in_s"] + mid(lt["hold_s"]) + lt["anim_out_s"]
        est = self.shot(story["establishing"]["clip"], (title_dur, title_dur), "establishing",
                        "location title: " + story["establishing"]["why"][:80]) if story.get("establishing") else None
        if est:
            main.append(est | {"section": "open"})
        # 2. sizzle; if the cut rate is over the style max, drop the lowest sizzle_score x energy pick (never raise the floor)
        rng = (max(st["hook"]["shot_median_s"][0], SIZZLE_FLOOR_S), st["hook"]["shot_median_s"][1])
        sz = []
        for p in story.get("sizzle", []):
            s = self.shot(p["clip"], rng, "sizzle", p["why"][:80])
            if not s:
                continue
            said = [w["word"] for w in self.words.get(p["clip"], []) if w["start"] >= s["start"] - 0.05 and w["end"] <= s["end"] + 0.05]
            if p.get("stinger"):  # a reaction stinger keeps its audio (Whisper often drops "Ah!"); music ducks under it
                s.update(volume=1.0, text=" ".join(said) or "(reaction)")
            sz.append(s | {"section": "sizzle"})
        score = lambda s: self.logs[s["clip"]]["best_moment"]["sizzle_score"] * self.logs[s["clip"]]["energy"]
        span = lambda: sum(x["end"] - x["start"] for x in main + sz)
        while sz and (len(main) + len(sz) - 1) / (span() / 60) > st["pacing"]["sizzle_cuts_per_min"][1]:
            droppable = [x for x in sz if x["clip"] not in self.protected] or sz  # the trip's highlight stays
            worst = min(droppable, key=score)
            if span() - (worst["end"] - worst["start"]) < st["hook"]["duration_s"][0] + (main[0]["end"] - main[0]["start"] if main else 0):
                break
            sz.remove(worst)
            self.notes.append(f"sizzle: dropped {worst['clip']} (lowest score) to bring cuts/min under the style max")
        main += sz
        sizzle_n = len(main)
        # VO slot (the creator records it): starts at the title end; length from their own speaking rate in the intro take
        self.vo = None
        if story.get("vo_script") and story.get("intro"):
            it = story.get("intro")
            ws = self.words.get(it["clip"], []) if it else []
            span_w = ws[it["in_word"]:it["out_word"] + 1] if ws else []
            rate = len(span_w) / max(sum(w["end"] - w["start"] for w in span_w) * 1.25, 1) if span_w else 2.6
            n_words = len(story["vo_script"].split())
            t0 = lt["anim_in_s"] + mid(lt["hold_s"]) + lt["anim_out_s"]
            est = n_words / rate
            self.vo = {"t": r3(t0), "dur": r3(est), "words": n_words, "rate_wps": round(rate, 2)}
            vo_end = t0 + self.vo["dur"]
            stingers = [x for x in main if x["role"] == "sizzle" and x.get("volume")]
            if stingers:  # the approved script must fit before the closing stinger: grow sizzle shots up to the style max
                st_last = stingers[-1]
                need = vo_end - (sum(x["end"] - x["start"] for x in main if x is not st_last))
                hi = st["hook"]["shot_median_s"][1]
                for x in [x for x in main if x["role"] == "sizzle" and x is not st_last]:
                    if need <= 0:
                        break
                    grow = min(hi - (x["end"] - x["start"]), need, self.clips[x["clip"]]["duration"] - x["end"])
                    if grow > 0.05 and not self.bad_picture(x["clip"], x["end"], x["end"] + grow):
                        x["end"] = r3(x["end"] + grow)
                        need -= grow
            if stingers:  # the open ends on a laugh stinger right after the VO: last sizzle shot, before the intro
                st_ = stingers[-1]
                main.remove(st_)
                main.append(st_)
                self.notes.append(f"sizzle stinger {st_['clip']} closes the open, after the VO")
            cuts_, t = [], 0.0
            for x in main:
                cuts_.append(t)
                t += x["end"] - x["start"]
            cuts_.append(t)
            last = t - (main[-1]["end"] - main[-1]["start"]) if main and main[-1].get("volume") else None
            end = last if last is not None and vo_end - 3.0 <= last <= vo_end + 3 else \
                min((c for c in cuts_ if c >= vo_end - 0.3), default=vo_end)
            if last is not None and end > last:  # the laugh stinger must be heard: the slot ends at it
                end = last
            self.vo["trim_words"] = max(0, math.ceil((vo_end - end) * rate))
            self.vo["dur"] = r3(end - t0)  # music never swells mid-shot: the slot ends on a cut
            vo_end = end
            t = 0.0
            for x in main:
                if x.get("volume") and x["role"] == "sizzle" and t < vo_end - 0.5 and t + x["end"] - x["start"] > t0:
                    x.update(volume=0.0)
                    self.notes.append(f"sizzle stinger {x['clip']} muted: it falls under the VO slot")
                t += x["end"] - x["start"]
        # 3. intro
        intro_words = set()
        if story.get("intro"):
            tk = story["intro"]
            main += [s | {"section": "intro"} for s in self.take_segs(tk, "talk", "intro")]
            intro_words = {(tk["clip"], i) for i in range(tk["in_word"], tk["out_word"] + 1)}
        # 4. body, event by event, capture order inside each event
        refl = story["reflection"]
        events = list(story["events"])
        if refl and not any(e["group"] == self.gof.get(refl["clip"]) for e in events):
            events.append({"group": self.gof[refl["clip"]], "budget_s": 0, "takes": [], "montage_pool": [], "unlabelled": True})
            events.sort(key=lambda e: [g["id"] for g in self.groups].index(e["group"]))
            self.notes.append(f"reflection clip {refl['clip']} sits in {self.gof[refl['clip']]}, which the plan left out; added it")
        mt = P["montage_shot_s"]
        body_events = []
        for ev in events:
            items = []
            for n, tk in enumerate(ev["takes"]):
                if any((tk["clip"], i) in intro_words for i in range(tk["in_word"], tk["out_word"] + 1)):
                    self.notes.append(f"{ev['group']}: take {tk['clip']} overlaps the intro, dropped")
                    continue
                items += self.take_segs(tk, tk["role"], f"{ev['group']}-t{n + 1}")
            if refl and self.gof.get(refl["clip"]) == ev["group"]:
                items += self.take_segs(refl, "reflection", "reflection")
            for i in items:
                self.shown.setdefault(i["clip"], []).append((i["start"], i["end"]))
            talk_s = sum(i["end"] - i["start"] for i in items)
            n_mont = max(0, math.floor((ev["budget_s"] - talk_s) / mid(mt)))
            used = []
            for c in ev["montage_pool"]:
                if c in self.protected:  # performances play with their own sound, >= PERF_S when the footage has it
                    D = self.clips[c]["duration"]
                    s = self.shot(c, (min(PERF_S, D), max(PERF_S, min(D, 40))), "hang", f"{ev['group']} performance (protected)")
                    if s:
                        s.update(volume=1.0, text="(performance)", take_group=f"perf-{c}", protected=True)
                        items.append(s)
                        used.append(c)
                    continue
                if len([u for u in used if u not in self.protected]) >= n_mont:
                    continue
                s = self.shot(c, mt, "montage", f"{ev['group']} montage")
                if s:
                    if st["audio"].get("montage_clip_audio") == "up":  # sound-up montage: clip audio stays under the bed
                        s["volume"] = st["audio"].get("montage_clip_volume", 1.0)
                    items.append(s)
                    used.append(c)
            items.sort(key=lambda i: (self.clips[i["clip"]]["captured_at"], i["start"]))
            runs, cur = [], []
            for i in items + [None]:
                if i is not None and i["role"] == "montage":
                    cur.append(i)
                    continue
                if cur:
                    runs.append(cur)
                cur = []
            for r in runs:
                if sum(x["end"] - x["start"] for x in r) < MONTAGE_MIN_S and len(items) > len(r):
                    host = items[items.index(r[-1]) + 1] if items.index(r[-1]) + 1 < len(items) else items[items.index(r[0]) - 1]
                    if not self.coverable(host):
                        continue  # keep the short run on the main track rather than cover a picture-led take
                    for x in r:
                        items.remove(x)
                        x["role"], x["reason"] = "cutaway", f"short montage -> cutaway over {host['clip']}"
                    self.as_cutaway.append((host, r[:1]))  # one shot per room: a run is the same place
                    self.notes.append(f"{ev['group']}: montage run {[x['clip'] for x in r]} under {MONTAGE_MIN_S:.0f}s -> cutaways")
            name = self.label_text(ev) if not ev.get("unlabelled") else None
            self.label_at[ev["group"]] = None
            if items and name:
                t, anchor = 0.0, None
                hold_min = st["text"]["section_label"]["hold_s"][0]
                for i in items:  # first non-face shot in the first 20 s, long enough to hold the label
                    if t > LABEL_MATCH_S:
                        break
                    if not self.face_shot(i) and i["end"] - i["start"] >= hold_min and \
                            not self.bad_picture(i["clip"], i["start"], i["end"]):
                        anchor = i
                        break
                    t += i["end"] - i["start"]
                if anchor is None:  # open the event on 2 s of its own b-roll and type the label there
                    ids = [g["id"] for g in self.groups]
                    k_ = ids.index(ev["group"])
                    nb = [ids[j] for j in (k_ + 1, k_ - 1) if 0 <= j < len(ids) and self.gmap[ids[j]]["day"] == self.gmap[ev["group"]]["day"]]
                    cand = list(ev["montage_pool"]) + [c for g_ in [ev["group"]] + nb for c in self.gmap[g_]["clips"]]
                    cand = [c for c in dict.fromkeys(cand) if c in self.logs and
                            (self.is_broll(c) or not self.logs[c]["people"][userenv.ON_CAMERA])]
                    txt = lambda c: (self.logs[c]["summary"] + " " + self.logs[c]["quality"]["notes"]).lower()
                    cand.sort(key=lambda c: (bool(re.search(r"blur|shaky|out of focus|obstruct", txt(c))),  # a label reads on a clean wide
                                             not (re.search(r"\bwide\b|establish", txt(c)) or self.logs[c]["shot_type"] in ("establishing", "drone")),
                                             c not in self.gmap[ev["group"]]["clips"]))
                    for c in cand:
                        b = self.shot(c, (2.0, 2.0), "establishing", f"label shot for '{name}' (event opener)")
                        if b:
                            items.insert(0, b)
                            anchor = b
                            break
                if anchor is None:  # a label never sits over a face: no label rather than a bad one
                    self.notes.append(f"label '{name}' ({ev['group']}): no non-face shot or b-roll to carry it; label dropped")
                self.label_at[ev["group"]] = anchor
            if items and name and not any(self.matches(name, i["clip"]) for i in items[:2]):
                self.notes.append(f"label '{name}' ({ev['group']}): first shots don't obviously show it")
            for i in items:
                i["section"] = ev["group"]
            body_events.append((ev, items, used))
            main += items
        self.gate_hits, self.gate_cover = [], []
        out = []
        for x in main:
            if x["role"] not in ("talk", "hang", "reflection"):
                out.append(x)
                continue
            ws = [w for w in self.words.get(x["clip"], []) if w["start"] >= x["start"] - 0.01 and w["end"] <= x["end"] + 0.01]
            w0, w1 = (ws[0]["start"], ws[-1]["end"]) if ws else (x["end"], x["start"])
            off = []  # shot-log usable gaps inside the segment, any length
            cur = x["start"]
            for u0, u1 in (self.usable(x["clip"]) if self.logs.get(x["clip"], {}).get("usable") else []) + [(x["end"], x["end"])]:
                if u0 > cur + 0.3:
                    off.append((cur, min(u0, x["end"])))
                cur = max(cur, u1)
                if cur >= x["end"]:
                    break
            raw_hits = sorted(set(self.bad_picture(x["clip"], x["start"], x["end"]) + [(a, b) for a, b in off if b - a > 0.3]))
            hits = []
            for a, b in raw_hits:  # touching/overlapping bad ranges are one hit (off-usable runs on through its whip)
                if hits and a <= hits[-1][1] + 0.2:
                    hits[-1] = (hits[-1][0], max(hits[-1][1], b))
                else:
                    hits.append((a, b))
            off = [h for h in hits if any(h[0] <= o0 + 1e-6 and o1 <= h[1] + 1e-6 for o0, o1 in off)
                   and not any(h[0] <= d0 and d1 <= h[1] for d0, d1 in self.bad_picture(x["clip"], x["start"], x["end"]))] 
            if x.get("picture"):  # a walk swings the camera by nature: short whips are its content, not damage
                whips = [w_ for w_ in self.last_whips if w_[1] - w_[0] < 1.0 or self.tour(x["clip"])]  # tours: any length
                keep_ = [h_ for h_ in hits if not any(w_[0] - 0.01 <= h_[0] and h_[1] <= w_[1] + 0.01 for w_ in whips)]
                self.walk_whips = getattr(self, "walk_whips", 0) + len(hits) - len(keep_)
                hits = keep_
            pieces = [x]
            for a, b in hits:
                self.gate_hits.append({"clip": x["clip"], "src": [round(a, 2), round(b, 2)],
                                       "kind": "off-usable" if (a, b) in off else "damage"})
                seg = next((p_ for p_ in pieces if p_["start"] - 0.01 <= a < p_["end"]), None)
                if seg is None:
                    self.gate_hits[-1]["fix"] = "outside after trims"
                    continue
                if a <= seg["start"] + 0.05 and b <= max(w0 - PREROLL_S, seg["start"]):
                    seg["start"] = r3(min(b, seg["end"] - 0.3))
                    self.gate_hits[-1]["fix"] = "trimmed in-point"
                elif b >= seg["end"] - 0.05 and a >= min(w1, seg["end"]):
                    seg["end"] = r3(max(a, seg["start"] + 0.3))
                    self.gate_hits[-1]["fix"] = "trimmed out-point"
                elif (a, b) in off and self.tour(x["clip"]):  # a room-to-room tour: off-usable framing is its content
                    self.unusable_open.append((round(a, 1), x["clip"], round(b - a, 1)))
                    self.gate_hits[-1]["fix"] = "kept (picture-led)"
                elif self.in_word_gap(x["clip"], a, b):  # the hit sits in silence between words: a clean split
                    left, right = dict(seg, end=r3(a)), dict(seg, start=r3(b))
                    pieces[pieces.index(seg):pieces.index(seg) + 1] = [p_ for p_ in (left, right) if p_["end"] - p_["start"] > 0.2]
                    self.gate_hits[-1]["fix"] = "split (word gap)"
                elif False:
                    left, right = dict(seg, end=r3(a)), dict(seg, start=r3(b))
                    pieces[pieces.index(seg):pieces.index(seg) + 1] = [p_ for p_ in (left, right) if p_["end"] - p_["start"] > 0.2]
                    self.gate_hits[-1]["fix"] = "split"
                else:
                    self.gate_cover.append((seg, a, b, (a, b) in off))
                    self.gate_hits[-1]["fix"] = "cover"
            out += pieces
        main[:] = out
        if (self.cont or {}).get("speech_target_db") is not None:
            f_ = self.job / "work/level-cache.json"
            self.level_cache = json.loads(f_.read_text()) if f_.exists() else {}
            for x in main:
                if x["role"] in ("talk", "hang", "reflection"):
                    self.pop_guard(x)
        for a, b in zip(main, main[1:]):  # the +80 ms tail must not replay the start of the next cut from the same clip
            if a["clip"] == b["clip"] and a["start"] < b["start"] < a["end"]:
                a["end"] = b["start"]
        # timeline positions, main tiles [0, runtime)
        t = 0.0
        for n, seg in enumerate(main):
            seg["t"] = r3(t)
            seg["id"] = f"s{n + 1:04d}"
            t = r3(t + seg["end"] - seg["start"])
        runtime = t
        # 5. cutaways over long uncut takes, from the same event's pool
        mx = P["tighten_takes"]["max_uncut_take_s"]
        pools = {ev["group"]: ev["montage_pool"] for ev, _, _ in body_events}
        for ev, items, used in body_events:
            for seg in items:
                L = seg["end"] - seg["start"]
                if seg["role"] not in ("talk", "hang", "reflection") or L <= mx or not self.coverable(seg):
                    continue
                n = math.ceil(L / mx) - 1
                for j in range(1, n + 1):
                    at = seg["t"] + j * L / (n + 1) - mid(mt) / 2
                    s = self.cutaway(ev["group"], pools, f"cutaway over {seg['id']} (uncut {L:.1f}s)", at, seg["text"],
                                     main, overlays)
                    if not s:
                        self.notes.append(f"{seg['id']} ({seg['clip']}, {L:.1f}s uncut): no unused b-roll for a cutaway")
                        break
                    if s:
                        s["t"] = r3(at)
                        overlays.append(s)
        for host0, r in self.as_cutaway:
            host = next((m_ for m_ in main if m_["clip"] == host0["clip"] and m_["start"] < host0["end"]
                         and host0["start"] < m_["end"]), None)
            if host is None:
                continue
            at = host["t"] + min(1.0, (host["end"] - host["start"]) / 4)
            for x in r:
                if at + x["end"] - x["start"] > host["t"] + host["end"] - host["start"]:
                    break
                x["t"] = r3(at)
                overlays.append(x)
                at += x["end"] - x["start"]
        self.luma_joins(main, overlays, body_events)
        old = [(x["t"], x["t"] + x["end"] - x["start"]) for x in main]  # a nudged in-point shortens a segment: re-tile
        t = 0.0
        for x in main:
            x["t"] = r3(t)
            t = r3(t + x["end"] - x["start"])
        for o in overlays:
            k = next((i for i, (a, b) in enumerate(old) if a <= o["t"] < b), len(old) - 1)
            o["t"] = r3(max(0.0, o["t"] + main[k]["t"] - old[k][0]))
        runtime = t
        pools_ = {ev["group"]: ev["montage_pool"] for ev, _, _ in body_events}
        for x0, a, b, is_off in self.gate_cover:  # bad picture is covered even in a protected or picture-led take
            x = next((m_ for m_ in main if m_["clip"] == x0["clip"] and m_["start"] - 0.01 <= a < m_["end"]), None)
            if x is None:  # a later split or trim already removed it
                continue
            at, end = x["t"] + a - x["start"], x["t"] + min(b, x["end"]) - x["start"]
            if any(o["t"] <= at and end <= o["t"] + o["end"] - o["start"] for o in overlays):
                continue
            grp = x["section"] if x["section"] in self.gmap else self.gof.get(x["clip"])
            s_ = None if grp not in self.gmap else self.cutaway(
                grp, pools_, f"cutaway: damaged picture {x['clip']} {a:.2f}-{b:.2f}s", max(x["t"], at - 0.5), x["text"],
                main, overlays, (max(CUTAWAY_S[0], b - a + 1.0), max(CUTAWAY_S[1], b - a + 1.0)), repair=True,
                last_resort=not is_off)
            if s_:
                d_ = s_["end"] - s_["start"]
                s_["t"] = r3(max(x["t"], min(at, max(at - 0.5, end - d_))))  # start early enough to reach the hit end
                overlays.append(s_)
                for _ in range(2):  # a short source clip leaves the tail bare: chain another cover until the hit is gone
                    tail = s_["t"] + s_["end"] - s_["start"]
                    if tail >= end - 0.05:
                        break
                    nx = self.cutaway(grp, pools_, f"cutaway: damaged picture {x['clip']} {a:.2f}-{b:.2f}s (cont.)", tail,
                                      x["text"], main, overlays, (max(CUTAWAY_S[0], end - tail + 0.3), max(CUTAWAY_S[1], end - tail + 0.3)),
                                      repair=True, last_resort=not is_off)
                    if not nx:
                        break
                    nx["t"] = r3(tail)
                    overlays.append(nx)
                    s_ = nx
            elif is_off:
                self.unusable_open.append((round(a, 1), x["clip"], round(b - a, 1)))  # source time, like gate hits
            else:
                self.gate_open.append({"clip": x["clip"], "src": [round(a, 2), round(b, 2)], "t": round(at, 2)})
                self.notes.append(f"damaged picture {x['clip']} {a:.2f}-{b:.2f}s at {at:.1f}s NOT covered "
                                  f"(no same-event or keyword-linked same-day-part b-roll)")
        self.faces_runs(main, overlays, body_events)
        self.consolidate(overlays, runtime)
        overlays.sort(key=lambda o: o["t"])
        lab = [(x["t"], x["t"] + x["end"] - x["start"]) for x in self.label_at.values() if x and "t" in x]
        trimmed = []
        for o in overlays:  # a cutaway never runs into (or starts on) a label shot
            d_ = o["end"] - o["start"]
            hit = next(((a_, b_) for a_, b_ in lab if o["t"] < b_ and o["t"] + d_ > a_), None)
            if hit and o["t"] < hit[0] and hit[0] - o["t"] >= 1.0:
                o["end"] = r3(o["start"] + hit[0] - o["t"])
            elif hit:
                self.notes.append(f"overlay {o['clip']} at {o['t']:.2f}s dropped: it would cover a label shot")
                continue
            trimmed.append(o)
        overlays[:] = trimmed
        kept = []
        rep_ = lambda o: any(k in o["reason"] for k in REPAIR_KEYS)
        for o in overlays:  # one overlay track (CapCut writer F21): push a clash later if it still fits, else drop it
            if kept and rep_(o) and not rep_(kept[-1]) and o["t"] < kept[-1]["t"] + kept[-1]["end"] - kept[-1]["start"] - 1e-6:
                k_ = kept[-1]  # a correction outranks a variety cutaway: shorten or drop the variety one
                if o["t"] - k_["t"] >= 1.0:
                    k_["end"] = r3(k_["start"] + o["t"] - k_["t"])
                else:
                    kept.pop()
            if kept and o["t"] < kept[-1]["t"] + kept[-1]["end"] - kept[-1]["start"] - 1e-6:
                new_t = r3(kept[-1]["t"] + kept[-1]["end"] - kept[-1]["start"])
                if new_t + o["end"] - o["start"] > runtime:
                    self.notes.append(f"overlay {o['clip']} at {o['t']:.2f}s dropped: overlaps the previous cutaway")
                    continue
                o["t"] = new_t
            kept.append(o)
        overlays[:] = kept
        self.repair_sweep(main, overlays, body_events)
        for n, o in enumerate(overlays):
            o["id"] = f"o{n + 1:04d}"
        for h in []:  # superseded: statuses are derived from the emitted EDL in final_status()
            if h.get("fix") != "cover":
                continue
            x = next((m_ for m_ in main if m_["clip"] == h["clip"] and m_["start"] - 0.01 <= h["src"][0] < m_["end"]), None)
            if x is None:
                continue
            at, end = x["t"] + h["src"][0] - x["start"], x["t"] + min(h["src"][1], x["end"]) - x["start"]
            covered = any(o["t"] <= at + 0.05 and end - 0.05 <= o["t"] + o["end"] - o["start"] for o in overlays)
            listed = any(g["clip"] == h["clip"] and g["src"] == h["src"] for g in self.gate_open) or \
                any(u[1] == h["clip"] and abs(u[0] - round(h["src"][0], 1)) < 0.2 for u in self.unusable_open)
            if not covered and not listed:
                self.gate_open.append({"clip": h["clip"], "src": h["src"], "t": round(at, 2)})
                self.notes.append(f"cover for {h['clip']} {h['src']} at {at:.1f}s lost in overlay clean-up: NOT covered")
            assert covered or any(g["clip"] == h["clip"] and g["src"] == h["src"] for g in self.gate_open) or listed
        # 6. text
        fnt, col = st["fonts"]["display"], st["colours"]
        first = next((s for s in main if s["role"] == "establishing"), main[0])
        if story.get("title_text") and story.get("establishing"):
            text.append({"id": "x001", "kind": "location-title", "content": story["title_text"], "sub": story["title_sub"],
                         "t": first["t"], "dur": r3(min(title_dur, first["end"] - first["start"])), "font": fnt,
                         "color": lt["colour"], "size": round(mid(lt["capcut_size"])),
                         "y": -0.31 if self.has_face(first) else 0.0,  # style.md: lower-middle when the title sits over a face
                         "anim_in": lt["anim_in"], "anim_out": lt["anim_out"], "sfx": []})
        sl = st["text"]["section_label"]
        for ev, items, _ in body_events:
            if not items or ev.get("unlabelled") or self.label_at.get(ev["group"], items[0]) is None:
                continue
            g = self.gmap[ev["group"]]
            under = self.label_at.get(ev["group"], items[0])
            low = lambda x: any(w in x.lower() for w in LOW_LABEL_WORDS)
            gap_ = st["text"].get("label_gap_s", LABEL_GAP_S)
            if text and text[-1]["kind"] == "section-label" and under["t"] - text[-1]["t"] < gap_ \
                    and low(text[-1]["content"]) and not low(self.label_text(ev)):
                self.labels_dropped.append(text[-1]["content"])  # a place/event change beats a transit/recap label
                self.notes.append(f"label '{text[-1]['content']}' dropped for '{self.label_text(ev)}' (60 s spacing; recap yields)")
                text.pop()
            if text and text[-1]["kind"] == "section-label" and under["t"] - text[-1]["t"] < gap_:
                self.labels_dropped.append(self.label_text(ev))
                self.notes.append(f"label '{self.label_text(ev)}' dropped: {under['t'] - text[-1]['t']:.0f}s after "
                                  f"'{text[-1]['content']}' (min {gap_}s); merge the events under one label")
                continue
            text.append({"id": f"x{len(text) + 1:03d}", "kind": "section-label", "content": self.label_text(ev), "sub": None,
                         "t": under["t"], "dur": r3(min(mid(sl["hold_s"]), under["end"] - under["start"])),  # fade never crosses into the next shot
                         "font": fnt, "color": sl["colour"],
                         "size": sl["capcut_size"], "y": LABEL_Y_OVER_FACE,  # tech T4: upper band on every shot
                         "anim_in": sl["anim_in"], "anim_out": sl["anim_out"], "sfx": []})
        cl = st["text"]["context_line"]
        for c in story.get("context_lines", []):
            w = self.words.get(c["clip"], [])
            if c["word"] >= len(w):
                self.notes.append(f"context line '{c['text']}': word {c['word']} not in {c['clip']}; skipped")
                continue
            ws0 = w[c["word"]]["start"]
            seg = next((x for x in main if x["clip"] == c["clip"] and x["start"] - 0.05 <= ws0 <= x["end"]), None)
            if not seg:
                self.notes.append(f"context line '{c['text']}': {c['clip']} word {c['word']} is not in the cut; skipped")
                continue
            text.append({"id": f"x{len(text) + 1:03d}", "kind": "context-line", "content": c["text"], "sub": None,
                         "t": r3(seg["t"] + max(ws0 - seg["start"], 0)), "dur": r3(mid(cl["hold_s"])), "font": fnt,
                         "color": cl["colour"], "size": round(mid(cl["capcut_size"])),
                         "y": LABEL_Y_OVER_FACE if self.has_face(seg) else 0.0,
                         "anim_in": cl["anim_in"], "anim_out": cl["anim_out"], "sfx": []})
        lf = st["fonts"].get("label")  # job label font (e.g. a custom Uninsta-Heavy display font) for the kinds it names
        for x in text:
            if lf and x["kind"] in lf.get("applies_to", []):
                x["font"] = lf["capcut"]["title"]
        text.sort(key=lambda x: x["t"])
        for n, x in enumerate(text):
            x["id"] = f"x{n + 1:03d}"
        # 7. transitions: Black Fade at day ends, <=1 Film Blur per montage run, <= max share of joins
        tr = st["transitions"]
        day = {c: self.gmap[g]["day"] for c, g in self.gof.items()}
        trans = []
        body = [s for s in main if s["section"] not in ("open", "sizzle", "intro")]
        for a, b in zip(body, body[1:]):
            if day[a["clip"]] != day[b["clip"]]:
                trans.append({"after": a["id"], "name": tr["segment_end"]["name"], "dur": mid(tr["segment_end"]["duration_s"])})
        runs, cur = [], []
        for s in main:
            if s["role"] == "montage":
                cur.append(s)
            else:
                if len(cur) >= 3:
                    runs.append(cur)
                cur = []
        if len(cur) >= 3:
            runs.append(cur)
        cap = math.floor(tr["max_share_of_joins"] * (len(main) - 1))
        for run in runs:
            if len(trans) >= cap:
                break
            trans.append({"after": run[len(run) // 2 - 1]["id"], "name": tr["within_montage"]["name"],
                          "dur": tr["within_montage"]["duration_s"]})
        if len(trans) > max(cap, 1):  # the cap holds for day-end fades too (at least one is always allowed)
            self.notes.append(f"{len(trans) - max(cap, 1)} day-end fades dropped: over the {tr['max_share_of_joins']:.0%} transition cap")
            trans = trans[:max(cap, 1)]
        tmap = {x["after"]: x["name"] for x in trans}
        if not hasattr(self, "level_cache"):
            f_ = self.job / "work/level-cache.json"
            self.level_cache = json.loads(f_.read_text()) if f_.exists() else {}
        self.level_speech(main)
        # 8. music plan
        music, music_plan = self.music(story, main, runtime, (text[0]["t"] + text[0]["dur"]) if text else 0.0)
        # 9. sfx: only samples that exist (assets/sfx/ or a cached CapCut sound with an id)
        sfx = self.sfx(text)
        segs = []
        for s in main + overlays:
            c = self.clips[s["clip"]]
            segs.append({"id": s["id"], "track": "overlay" if s["id"].startswith("o") else "main", "src": c["src"],
                         "clip": s["clip"], "start": s["start"], "end": s["end"], "t": s["t"], "role": s["role"],
                         "speed": 1.0, "scale": st["canvas"]["vertical_clip_fill_scale"] if self.orientation(s["clip"]) == "portrait" else 1.0,
                         "volume": s["volume"], "text": s["text"], "reason": s["reason"],
                         "transition_out": tmap.get(s["id"]), "take_group": s.get("take_group")})
        for ev in list(story["events"]) + [{"takes": [t for t in (story.get("intro"), story.get("reflection")) if t]}]:
            for tk in ev["takes"]:  # assert: no kept segment plays a word the story cut
                ws = self.words.get(tk["clip"], [])
                for sp in tk.get("cut_spans", []):
                    for i in range(sp["from"], min(sp["to"], len(ws) - 1) + 1):
                        mid_ = (ws[i]["start"] + ws[i]["end"]) / 2
                        hit = [x["id"] for x in main if x["clip"] == tk["clip"] and x["start"] + 0.02 < mid_ < x["end"] - 0.02
                               and x.get("take_group") and x["reason"].split(" run ")[0] in (x["take_group"],)]
                        assert not hit, f"cut_span {tk['clip']} {sp['from']}-{sp['to']} word {i} plays in {hit}"
        slog = any(c.get("slog3") for c in self.clips.values())
        self.edl_props = json.loads((SKILL / "schemas/edl.schema.json").read_text())["properties"]
        edl = {"job": self.job.name, "style": "styles/vlog", "fps": st["canvas"]["long"]["fps"],
               "width": st["canvas"]["long"]["frame"][0], "height": st["canvas"]["long"]["frame"][1],
               "fixes": dict(st["fixes"]), "segments": segs, "text": text, "music": music, "sfx": sfx,
               "transitions": trans,
               "grade": None if self.cont else ({"capcut_lut_effect_id": None, "lut_name": st["grade"]["lut_log"]["file"],
                                                 "intensity": st["grade"]["lut_log"]["intensity"]} if slog else None),
               "audio_target": {"lufs": st["audio"]["target_lufs"], "lra_max": st["audio"]["max_lra_lu"],
                                "tp": st["audio"]["true_peak_db"]}}
        if self.cont:  # CapCut append mode: every time in this EDL is relative to `at` in the creator's draft
            edl["append"] = dict(self.cont["append"])
        marks = []
        for mk in story.get("marker_ideas", []):  # editor-only notes for the creator, at the word they refer to
            w = self.words.get(mk["clip"], [])
            seg = next((x for x in main if w and mk["word"] < len(w) and x["clip"] == mk["clip"]
                        and x["start"] - 0.05 <= w[mk["word"]]["start"] <= x["end"]), None)
            if seg:
                marks.append({"t": r3(seg["t"] + max(w[mk["word"]]["start"] - seg["start"], 0)), "title": mk["text"]})
            else:
                self.notes.append(f"marker '{mk['text'][:40]}': {mk['clip']} word {mk['word']} is not in the cut; skipped")
        if marks and "markers" in self.edl_props:
            edl["markers"] = marks
        if self.vo:
            entry = {"id": "vo01", "t": self.vo["t"], "dur": self.vo["dur"], "vo_pending": True,
                     "script_path": "edit/vo_script.md", "path": None, "duck_music_db": st["audio"]["music"]["duck_under_speech_db"]}
            if "voiceover" in self.edl_props:
                edl["voiceover"] = [entry]
            else:
                self.notes.append("voiceover slot not in the EDL schema yet; kept in pacing.json vo_slot")
            self.vo["entry"] = entry
        self.final_status(edl)
        return edl, {"main": main, "overlays": overlays, "body_events": body_events, "sizzle_n": sizzle_n,
                     "vo": self.vo,
                     "unbroken": self.unbroken, "luma_exempt": self.luma_exempt,
                     "labels_before": (self.cont or {}).get("labels_before", []),
                     "gate_hits": self.gate_hits, "gate_open": self.gate_open, "walk_whips": getattr(self, "walk_whips", 0), "unusable_open": self.unusable_open, "labels_dropped": self.labels_dropped, "luma_open": self.luma_open, "luma_fixed": self.luma_fixed,
                     "runtime": runtime, "music_plan": music_plan}

    def windows_p10(self, seg):
        """p10 of 0.5 s RMS windows inside the segment's spoken words (quiet second voices included)."""
        key = f"p10:{seg['clip']}@{seg['start']:.2f}-{seg['end']:.2f}"
        if key not in self.level_cache:
            sr = 48000
            r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{seg['start']:.3f}", "-to", f"{seg['end']:.3f}", "-i",
                                str(self.job / self.clips[seg["clip"]]["audio"]), "-af",
                                f"aresample={sr},asetnsamples=n={sr // 2},astats=metadata=1:reset=1,"
                                "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-", "-f", "null", "-"],
                               capture_output=True, text=True)
            vals = [float(x.split("=")[1]) for x in r.stdout.split() if x.startswith("lavfi.astats.Overall.RMS_level=")
                    and x.split("=")[1] not in ("-inf", "inf")]
            ws = [w for w in self.words.get(seg["clip"], []) if seg["start"] <= w["start"] < seg["end"]]
            spoken = [v for i, v in enumerate(vals) if any(seg["start"] + i * 0.5 < w["end"] and w["start"] < seg["start"] + (i + 1) * 0.5 for w in ws)]
            self.level_cache[key] = statistics.quantiles(spoken, n=10)[0] if len(spoken) >= 2 else (spoken[0] if spoken else None)
        return self.level_cache[key]

    def track_level(self, path, a, dur):
        key = f"trk:{path}@{a:.1f}+{dur:.1f}"
        if key not in self.level_cache:
            r = subprocess.run(["ffmpeg", "-hide_banner", "-ss", f"{a:.3f}", "-t", f"{dur:.3f}", "-i", path, "-af", "volumedetect",
                                "-f", "null", "-"], capture_output=True, text=True).stderr
            m = re.search(r"mean_volume: ([-\d.]+)", r)
            self.level_cache[key] = float(m.group(1)) if m else None
        return self.level_cache[key]

    def montage_run_s(self, main, x):
        """Length of the contiguous montage run x belongs to (across event boundaries)."""
        i = main.index(x)
        a_ = i
        while a_ > 0 and main[a_ - 1]["role"] == "montage":
            a_ -= 1
        b_ = i
        while b_ + 1 < len(main) and main[b_ + 1]["role"] == "montage":
            b_ += 1
        return sum(y["end"] - y["start"] for y in main[a_:b_ + 1])

    def level_speech(self, main):
        """The creator's habit: hand clip gain on quiet talk (2-10x). Each talk segment is levelled to the creator's measured speech level
        (input/continuation.json speech_target_db), capped at CapCut's 10x; the pop guard nudges a hard in-point."""
        target = (self.cont or {}).get("speech_target_db")
        if target is None:
            return
        for x in main:
            if x["role"] not in ("talk", "hang", "reflection") or not x.get("volume"):
                continue
            lv = self.level(x)
            if lv is not None:
                x["volume"] = round(min(10.0, max(0.25, 10 ** ((target - lv) / 20))), 3)

    def pop_guard(self, x):
        """A handling pop right at the in-point (peak >= 18 dB over the next 250 ms) moves the in-point 50 ms later."""
        wav = str(self.job / self.clips[x["clip"]]["audio"])
        def stat(a, b, k):
            r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{a:.3f}", "-to", f"{b:.3f}", "-i", wav, "-af",
                                f"astats=metadata=1,ametadata=print:key=lavfi.astats.Overall.{k}:file=-", "-f", "null", "-"],
                               capture_output=True, text=True).stdout
            v = [x_.split("=")[1] for x_ in r.split() if x_.startswith(f"lavfi.astats.Overall.{k}=")]
            return float(v[-1]) if v and v[-1] not in ("-inf", "inf") else None
        pk, rm = stat(x["start"], x["start"] + 0.05, "Peak_level"), stat(x["start"] + 0.05, x["start"] + 0.3, "RMS_level")
        w0 = min((w["start"] for w in self.words.get(x["clip"], []) if w["start"] >= x["start"] - 0.01), default=x["end"])
        if pk is not None and rm is not None and pk - rm >= 18 and x["start"] + 0.05 <= w0 - PREROLL_S:
            x["start"] = r3(x["start"] + 0.05)

    def level(self, seg):
        key = f"{seg['clip']}@{seg['start']:.2f}-{seg['end']:.2f}"
        if key not in self.level_cache:
            r = subprocess.run(["ffmpeg", "-hide_banner", "-ss", f"{seg['start']:.3f}", "-to", f"{seg['end']:.3f}", "-i",
                                str(self.job / self.clips[seg["clip"]]["audio"]), "-af", "volumedetect", "-f", "null", "-"],
                               capture_output=True, text=True).stderr
            m = re.search(r"mean_volume: ([-\d.]+)", r)
            self.level_cache[key] = float(m.group(1)) if m else None
        return self.level_cache[key]

    def quiet(self, seg, montage_led):
        if seg["role"] not in ("talk", "hang", "reflection") or seg.get("section") in montage_led:
            return False
        lv = self.level(seg)
        return lv is not None and lv < QUIET_DB

    def music(self, story, main, runtime, title_end):
        am = self.st["audio"]["music"]
        f = self.job / "work/level-cache.json"
        self.level_cache = json.loads(f.read_text()) if f.exists() else {}
        dur = {}
        for x in main:
            k = "m" if x["role"] == "montage" else "t"
            dur.setdefault(x["section"], {"m": 0, "t": 0})[k] += x["end"] - x["start"]
        montage_led = {g for g, d in dur.items() if d["m"] >= d["t"]}
        regions = []
        sz_end = max((s["t"] + s["end"] - s["start"] for s in main if s["section"] in ("open", "sizzle")), default=0)
        if sz_end:
            regions.append({"use": "sizzle", "group": None, "t0": 0.0, "t1": sz_end})
        cur = None
        for s in main:
            if s["role"] == "montage":
                e = s["t"] + s["end"] - s["start"]
                if cur and abs(cur["t1"] - s["t"]) < 1e-6:
                    cur["t1"] = e
                else:
                    cur = {"use": "montage", "group": s["section"], "t0": s["t"], "t1": e, "full_at": s["t"]}
                    regions.append(cur)
            else:
                cur = None
        if am.get("ducking", True) is False and am.get("bed_gain_db"):  # fixed-bed style: a lone insert is not a montage
            regions = [r for r in regions if r["use"] != "montage" or r["t1"] - r["t0"] >= MONTAGE_MIN_S]
        cov = lambda: sum(r["t1"] - r["t0"] for r in regions) / runtime if runtime else 0
        lo, hi = am["coverage_share"]
        static_style = am.get("ducking", True) is False and am.get("bed_gain_db")
        if static_style and cov() < lo:  # the creator's style: beds carry whole sections; seed one per section, keep the longest
            spans = {}
            for x in main:
                if x["section"] in ("open", "sizzle", "intro"):
                    continue
                a_, b_ = spans.get(x["section"], (x["t"], x["t"]))
                spans[x["section"]] = (min(a_, x["t"]), max(b_, x["t"] + x["end"] - x["start"]))
            have = lambda a_, b_: any(r["t0"] < b_ and a_ < r["t1"] for r in regions)
            for g_, (a_, b_) in sorted(spans.items(), key=lambda kv: -(kv[1][1] - kv[1][0])):
                if cov() >= lo:
                    break
                if not have(a_, b_):
                    regions.append({"use": "montage", "group": g_, "t0": a_, "t1": b_, "full_at": a_})
        regions.sort(key=lambda r: r["t0"])
        for i, r in enumerate(regions):  # a montage bed starts under the preceding talk (ducked) so it is full at the montage
            if r["use"] == "montage":
                prev = next((x for x in reversed(main) if x["t"] < r["full_at"] - 1e-6), None)
                if prev is not None and self.quiet(prev, montage_led) and not static_style:
                    continue  # quiet speech before it: no pre-roll (the bed would mask it)
                r["t0"] = max(r["full_at"] - am["fade_in_s"][0], regions[i - 1]["t1"] if i else 0.0)
        i = 1
        while i < len(regions):  # beds closer than one fade-in apart play through, ducked under the speech between
            if regions[i]["t0"] - regions[i - 1]["t1"] < am["fade_in_s"][1]:
                regions[i - 1]["t1"] = regions.pop(i)["t1"]
            else:
                i += 1
        while cov() < lo:  # extend each bed forward over the next shot (ducked under speech) until coverage >= lo
            grew = False
            for i, r in enumerate(regions):
                nxt = next((s for s in main if s["t"] >= r["t1"] - 1e-6), None)
                limit = regions[i + 1]["t0"] if i + 1 < len(regions) else runtime
                if nxt and self.quiet(nxt, montage_led) and not static_style:  # fixed beds are the creator's choice, not ducking
                    r["stop"] = True
                if nxt and not r.get("stop") and nxt["t"] + nxt["end"] - nxt["start"] <= limit + 1e-6:
                    r["t1"] = nxt["t"] + nxt["end"] - nxt["start"]
                    grew = True
                if cov() >= lo:
                    break
            if not grew:
                break
        for r in sorted((r for r in regions if r["use"] == "montage"), key=lambda r: r["t1"] - r["t0"]):
            if r["t1"] - r["t0"] < am["fade_in_s"][0] and cov() - (r["t1"] - r["t0"]) / runtime >= lo:
                regions.remove(r)  # a bed shorter than one fade-in is noise
        while cov() > hi and len(regions) > 1:
            regions.remove(min((r for r in regions if r["use"] == "montage"), key=lambda r: r["t1"] - r["t0"]))
        merged = []
        for r in regions:
            if merged and r["t0"] - merged[-1]["t1"] < 1e-6 and r["use"] == merged[-1]["use"]:
                merged[-1]["t1"] = r["t1"]
            else:
                merged.append(dict(r))
        f.write_text(json.dumps(self.level_cache))
        tracks = {m["name"]: m for m in music_choices(self.lib)}
        pick = {}
        for m in story["music"]:
            pick.setdefault((m["use"], m["group"]), m["track"])

        def track_for(r):
            return (pick.get((r["use"], r["group"])) or pick.get(("montage", None)) or pick.get(("sizzle", None))
                    or next(iter(pick.values()), None))
        static = am.get("ducking", True) is False and am.get("bed_gain_db")
        if static:  # the creator's newest style: fixed bed level per section (no ducking); split each bed where its content changes
            pieces = []
            for r in merged:
                cur = None
                for x in main:
                    a_, b_ = max(r["t0"], x["t"]), min(r["t1"], x["t"] + x["end"] - x["start"])
                    if b_ <= a_ + 1e-6:
                        continue
                    grp = x["section"] if x["section"] in self.gmap else self.gof.get(x["clip"])
                    cls = "montage" if x["role"] in ("sizzle", "establishing") or (
                        x["role"] == "montage" and self.montage_run_s(main, x) >= MONTAGE_MIN_S) else \
                        ("night" if grp in self.gmap and self.night(self.gmap[grp]["clips"][0]) else "talk")
                    if cur and cur["cls"] == cls and abs(cur["t1"] - a_) < 1e-6:
                        cur["t1"] = b_
                    else:
                        cur = dict(r, t0=a_, t1=b_, cls=cls, first=not pieces or pieces[-1]["t1"] < a_ - 1e-6)
                        pieces.append(cur)
            for i_, pc in enumerate(pieces):
                pc["last"] = i_ + 1 == len(pieces) or pieces[i_ + 1]["t0"] > pc["t1"] + 1e-6
            merged = pieces
        plan, edl_music, pos = [], [], {}
        for n, r in enumerate(merged):
            name = track_for(r)
            tr = tracks.get(name)
            dur = r3(r["t1"] - r["t0"])
            entry = {"id": f"m{n + 1:02d}", "use": r["use"], "group": r["group"], "t": r3(r["t0"]), "dur": dur,
                     "track": name, "capcut_music_id": tr["music_id"] if tr else None,
                     "path": tr["cache_path"] if tr else None,
                     "gain_db": am["bed_gain_db"][r["cls"]] if static else am["montage_gain_db"],
                     "duck_under_speech_db": None if static else am["duck_under_speech_db"],
                     "fade_in": r3(min(am["fade_in_s"][0], title_end, dur) if r["use"] == "sizzle" else
                                   min(max(r.get("full_at", r["t0"]) - r["t0"], 0.0) or min(am["fade_in_s"][0], dur / 3), dur)),
                     "fade_out": r3(min(am["fade_out_s"][0], dur / 3))}
            margin = (self.cont or {}).get("bed_margin_db")
            if static and tr and r["cls"] != "montage" and margin:  # the creator's speech-to-bed margin, per word, not a flat level
                src0 = pos.get(name, 0.0)
                diffs = []
                for x in main:
                    if x["role"] not in ("talk", "hang", "reflection") or not x.get("volume"):
                        continue
                    if not (x["t"] < r["t1"] and x["t"] + x["end"] - x["start"] > r["t0"]):
                        continue
                    ws = [w for w in self.words.get(x["clip"], []) if x["start"] <= w["start"] and w["end"] <= x["end"]
                          and r["t0"] <= x["t"] + w["start"] - x["start"] < r["t1"]]
                    if not ws:
                        continue
                    key = f"words:{x['clip']}@{x['start']:.2f}-{x['end']:.2f}"
                    if key not in self.level_cache:
                        self.level_cache[key] = G.word_levels(G.rms_frames(self.job / self.clips[x["clip"]]["audio"],
                                                                           x["start"], x["end"]), x["start"], ws)
                    for w, lvl in zip(ws, self.level_cache[key]):
                        bs = src0 + (x["t"] + w["start"] - x["start"]) - r["t0"]
                        bkey = f"bed:{tr['cache_path']}@{bs:.2f}+{w['end'] - w['start']:.2f}"
                        if bkey not in self.level_cache:
                            self.level_cache[bkey] = G.word_levels(G.rms_frames(tr["cache_path"], bs, bs + w["end"] - w["start"] + 0.05),
                                                                   bs, [{"start": bs, "end": bs + w["end"] - w["start"]}])[0]
                        bl = self.level_cache[bkey]
                        if lvl is not None and bl is not None:
                            diffs.append(lvl + 20 * math.log10(x["volume"]) - bl)  # margin at 0 dB bed gain
                if len(diffs) >= 5:
                    g_med = statistics.median(diffs) - margin["median"]  # the creator's median margin
                    g_p10 = statistics.quantiles(diffs, n=10)[0] - am.get("margin_p10_floor_db", 6)  # and a p10 floor
                    entry["gain_db"] = round(min(g_med, g_p10), 1)
                    entry["margin"] = {"median": round(statistics.median(diffs) - entry["gain_db"], 1),
                                       "p10": round(statistics.quantiles(diffs, n=10)[0] - entry["gain_db"], 1), "words": len(diffs)}
            if static:  # level steps inside one bed are hard (the creator's beds change level by segment, not by fade)
                entry["fade_in"] = entry["fade_in"] if r.get("first") else 0.0
                entry["fade_out"] = entry["fade_out"] if r.get("last") else 0.0
            if tr:  # CapCut will not loop audio: a bed longer than what is left of its track is split
                t_at, left, part = entry["t"], dur, 0
                while left > 1e-3:
                    src_in = pos.get(name, 0.0)
                    if src_in >= tr["duration_s"] - 1.0:
                        src_in = 0.0
                    d = r3(min(left, tr["duration_s"] - src_in))
                    piece = dict(entry, id=f"{entry['id']}{chr(97 + part) if dur > d or part else ''}", t=r3(t_at),
                                 dur=d, src_in=r3(src_in),
                                 fade_in=entry["fade_in"] if part == 0 else 0.5,
                                 fade_out=entry["fade_out"] if left - d <= 1e-3 else 0.5)
                    edl_music.append({k: piece[k] for k in ("id", "path", "src_in", "t", "dur", "gain_db", "duck_under_speech_db",
                                                            "fade_in", "fade_out", "capcut_music_id")})
                    pos[name] = src_in + d
                    t_at, left, part = t_at + d, left - d, part + 1
                entry["src_in"] = edl_music[-1]["src_in"]
            plan.append(entry)
        (self.job / "work/level-cache.json").write_text(json.dumps(self.level_cache))
        if not tracks:
            self.notes.append("music: no named, cached CapCut library track; plan emitted with path null, EDL music empty")
        elif not pick:
            self.notes.append("music: story picked no track; plan emitted with path null")
        return edl_music, {"coverage": round(cov(), 3), "entries": plan}

    def sfx(self, text):
        pal = self.st["audio"]["sfx"]["palette"]
        files = {p.stem.lower(): p for p in (G.ROOT / "assets/sfx").glob("*") if p.suffix.lower() in (".wav", ".mp3", ".m4a")}
        sounds = [i for i in self.lib["items"] if i["type"] == "sound" and i["cache_path"] and i["effect_id"]]

        def find(key):
            toks = key.lower().replace("-", " ").split()
            f = next((p for s, p in files.items() if all(t in s for t in toks)), None)
            if f:
                return {"name": key, "path": str(f), "capcut_resource_id": None}
            s = next((s for s in sounds if all(t in s["name"].lower() for t in toks)), None)
            return {"name": s["name"], "path": s["cache_path"], "capcut_resource_id": s["effect_id"]} if s else None
        out, missing = [], set()
        for x in text:
            keys = [pal["text_card"]] + (["title-hit"] if x["kind"] == "location-title" else [])  # no mouse-click on labels
            for k in keys:
                hit = next((h for h in map(find, ("riser", "bell", "whoosh", "woosh", "swoosh")) if h), None) \
                    if k == "title-hit" else find(k)
                if not hit:
                    missing.add("riser/bell/whoosh" if k == "title-hit" else k)
                    continue
                sid = f"fx{len(out) + 1:03d}"
                at = x["t"] + (self.st["hook"]["location_title"]["anim_in_s"] if k == "title-hit" else 0)  # under the hit
                out.append({"id": sid, "name": hit["name"], "path": hit["path"],
                            "capcut_resource_id": hit["capcut_resource_id"], "t": r3(at), "gain_db": 0})
                x["sfx"].append(sid)
        if missing:
            self.notes.append(f"sfx: no sample in assets/sfx/ or cached CapCut library for {sorted(missing)}; omitted")
        return out


# ---------------------------------------------------------------- invariants + pacing (code)

def check_invariants(edl, clips, schema, style):
    errs = list(jsonschema.Draft202012Validator(schema).iter_errors(edl))
    assert not errs, f"edl schema: {errs[0].message} at {list(errs[0].absolute_path)}"
    main = [s for s in edl["segments"] if s["track"] == "main"]
    t = 0.0
    for s in main:
        assert abs(s["t"] - t) < 1e-6, f"main track gap/overlap at {s['id']}: t={s['t']} expected {t}"
        t = r3(t + s["end"] - s["start"])
    for s in edl["segments"]:
        assert pathlib.Path(s["src"]).exists(), f"{s['id']}: src missing {s['src']}"
        assert 0 <= s["start"] < s["end"] <= clips[s["clip"]]["duration"] + 1e-6, f"{s['id']}: bad range {s['start']}-{s['end']}"
    intro_end = max((i for i, s in enumerate(main) if (s.get("take_group") == "intro")), default=-1)
    body = main[intro_end + 1:]
    body = [s for s in body if not s["reason"].startswith("label shot")]
    caps = [clips[s["clip"]]["captured_at"] for s in body]
    bad = [(body[i]["id"], body[i + 1]["id"]) for i in range(len(caps) - 1) if G.ts(caps[i + 1]) < G.ts(caps[i])]
    assert not bad, f"body not chronological at {bad[:3]}"
    ovl = sorted((s["t"], s["t"] + s["end"] - s["start"], s["id"]) for s in edl["segments"] if s["track"] == "overlay")
    clash = [(a[2], b[2]) for a, b in zip(ovl, ovl[1:]) if b[0] < a[1] - 1e-6]
    assert not clash, f"overlays overlap: {clash[:3]}"
    lib = {i["cache_path"]: i["duration_s"] for i in capcut_library.build()["items"] if i["cache_path"]} if edl["music"] else {}
    for m in edl["music"]:
        assert m["src_in"] + m["dur"] <= lib.get(m["path"], 1e9) + 0.01, f"{m['id']} runs past its track"
    lock = style["fonts"]["lock"]
    lf = style["fonts"].get("label")
    for x in edl["text"]:
        want = lf["capcut"]["title"] if lf and x["kind"] in lf.get("applies_to", []) else lock["font"]
        assert x["font"] == want, f"{x['id']}: font {x['font']} (want {want})"
        allowed = lock["colours"] if x["kind"] in lock["white_allowed_for"] else [style["colours"]["accent"]]
        assert x["color"] in allowed, f"{x['id']}: colour {x['color']} not allowed for {x['kind']}"
    return t


def pacing(edl, meta, style, target_rng):
    P, h = style["pacing"], style["hook"]
    rt = meta["runtime"]
    main = meta["main"]
    REPAIR = ("damaged picture", "off usable", "luma jump")  # corrections, not editing rhythm
    repairs = [o for o in meta["overlays"] if any(k in o["reason"] for k in REPAIR)]
    ov = {o["t"] for o in meta["overlays"] if o not in repairs}  # a variety cutaway over dialogue is ONE shot change
    ov_raw = ov | {r3(o["t"] + o["end"] - o["start"]) for o in meta["overlays"]}
    # raw cuts: every main join (incl. tighten jump cuts inside a take) + overlay in/out.
    # shot changes: a join counts only when the clip or the take changes (style targets were measured this way,
    # on untightened drafts); overlay in/out are shot changes too.
    raw = sorted({s["t"] for s in main[1:]} | ov_raw)
    take = sorted({y["t"] for x, y in zip(main, main[1:])
                   if x["clip"] != y["clip"] or x.get("take_group") is None or x.get("take_group") != y.get("take_group")
                   or y["start"] - x["end"] > SKIP_IS_SHOT_S} | ov)
    raw = [c for c in raw if 0 < c < rt]
    cuts = [c for c in take if 0 < c < rt]
    # what the viewer sees: every picture change incl. both edges of every cutaway; only same-take <= 3 s jump cuts excluded
    viewer = sorted(c for c in {y["t"] for x, y in zip(main, main[1:])
                                if x["clip"] != y["clip"] or x.get("take_group") is None or x.get("take_group") != y.get("take_group")
                                or y["start"] - x["end"] > SKIP_IS_SHOT_S} | ov_raw if 0 < c < rt)

    def shots_of(cs):
        edges = [0.0] + cs + [rt]
        return [(x, y) for x, y in zip(edges, edges[1:]) if y > x]
    shots, raw_shots = shots_of(cuts), shots_of(raw)
    sz_end = max((s["t"] + s["end"] - s["start"] for s in main if s["section"] in ("open", "sizzle")), default=0)
    intro = [s for s in main if s["section"] == "intro"]
    body_t0 = r3(intro[-1]["t"] + intro[-1]["end"] - intro[-1]["start"]) if intro else sz_end
    prot = [(x["t"], x["t"] + x["end"] - x["start"]) for x in main if x.get("protected")]
    inside = lambda a, b: any(p0 - 1e-6 <= a and b <= p1 + 1e-6 for p0, p1 in prot)
    prot_s = sum(p1 - p0 for p0, p1 in prot if p1 > body_t0)
    # protected moments (performances, emotional peaks) are exempt from body pacing, like the sizzle
    body_shots = [(max(a, body_t0), b) for a, b in shots if b > body_t0 and not inside(max(a, body_t0), b)]
    raw_body_shots = [(max(a, body_t0), b) for a, b in raw_shots if b > body_t0]
    per_min = lambda a, b, cs=None: sum(1 for c in (cuts if cs is None else cs) if a <= c < b) / ((b - a) / 60) if b > a else 0
    labels = [x for x in edl["text"] if x["kind"] == "section-label"]
    lab_t = [x["t"] for x in labels]
    prev = [x["t"] for x in meta.get("labels_before", [])]  # a continuation: the creator's last label counts for spacing
    if prev:
        lab_t = [max(prev)] + lab_t
    lab_gap = statistics.mean(b - a for a, b in zip(lab_t, lab_t[1:])) / 60 if len(lab_t) > 1 else \
        (statistics.mean(b - a for a, b in zip(lab_t, lab_t[1:] + [rt])) / 60 if lab_t else None)
    title = next((x for x in edl["text"] if x["kind"] == "location-title"), None)
    joins = len(main) - 1
    rows = []

    def row(name, val, lo, hi, owner="llm", fmt="{:.2f}"):
        ok = None if lo is None else (lo <= val <= hi)
        rows.append({"metric": name, "value": round(val, 3) if isinstance(val, float) else val,
                     "target": None if lo is None else [lo, hi], "ok": ok, "owner": owner,
                     "line": f"{'✓' if ok else '✗' if ok is False else '·'} {name}: {fmt.format(val)}"
                             + (f"  (target {lo}-{hi})" if lo is not None else "")})
    row("runtime_min", rt / 60, *target_rng)
    opener = not edl.get("append")  # a continuation of their own edit has no cold open, title or intro
    if opener:
        row("sizzle_s", sz_end - (main[0]["end"] - main[0]["start"] if main and main[0]["role"] == "establishing" else 0), *h["duration_s"])
        row("sizzle_cuts_per_min", per_min(0, sz_end), *P["sizzle_cuts_per_min"])
        row("location_title_end_s", (title["t"] + title["dur"]) if title else 99.0, 0, h["location_title"]["within_s"], "code")
        row("intro_at_s", intro[0]["t"] if intro else -1.0, *h["intro_line_at_s"])
    row("shot_changes_per_min_overall", len(cuts) / (rt / 60), None, None)
    row("raw_cuts_per_min_overall", len(raw) / (rt / 60), None, None)
    if opener:
        row("first_2min_cuts_per_min", per_min(0, min(120, rt)), *P["first_2min_cuts_per_min"])
    body_cuts = [c for c in cuts if c >= body_t0 and not any(p0 < c < p1 for p0, p1 in prot)]
    bc = P["body_cuts_per_min"]  # 10% tolerance on the upper bound (style number measured +-25%)
    row("body_cuts_per_min", len(body_cuts) / ((rt - body_t0 - prot_s) / 60), bc[0], round(bc[1] * 1.1, 2))
    row("protected_s_exempt_from_body_pacing", prot_s, None, None)
    bm = P["body_median_shot_s"]  # same x1.1 tolerance on the upper bound as body_cuts
    v_shots = [(max(a, body_t0), b) for a, b in shots_of(viewer) if b > body_t0 and not inside(max(a, body_t0), b)]
    row("viewer_median_shot_s", statistics.median(b - a for a, b in v_shots) if v_shots else 0.0, bm[0], round(bm[1] * 1.1, 2))
    row("take_level_median_shot_s_excl_repairs", statistics.median(b - a for a, b in body_shots) if body_shots else 0.0,
        None, None)  # underlying take length; the viewer median above is the one judged
    row("raw_body_cuts_per_min_incl_jump_cuts", per_min(body_t0, rt, raw), None, None)
    row("raw_body_median_shot_s_incl_jump_cuts",
        statistics.median(b - a for a, b in raw_body_shots) if raw_body_shots else 0.0, None, None)
    row("share_runtime_in_uncut_over_20s", sum(b - a for a, b in raw_shots if b - a > 20) / rt, 0,
        P["tighten_takes"]["max_share_runtime_in_shots_over_20s"])
    unprot = [(a, b) for a, b in raw_shots if not inside(a, b)]
    row("longest_unbroken_s", max((b - a for a, b in unprot), default=0.0), 0, P["tighten_takes"]["max_stretch_without_cutaway_s"], "code")
    row("longest_protected_unbroken_s", max((b - a for a, b in raw_shots if inside(a, b)), default=0.0), None, None)
    if meta.get("vo"):
        v = meta["vo"]
        row("vo_s", v["dur"], 20, 40)
        row("vo_ends_before_intro_s", (intro[0]["t"] if intro else rt) - (v["t"] + v["dur"]), 0, 9999)
        est_end = v["t"] + v["dur"]
        st_ = [x for x in main if x["role"] == "sizzle" and x.get("text") and x["t"] >= est_end - 0.5]
        # the open must end on an audible stinger after the voice: needs sizzle picks covering the whole script
        row("closing_stinger_after_vo", 1 if any(x["volume"] > 0 for x in st_) else 0, 1, 1, fmt="{}")
    row("damaged_picture_shown", len(meta.get("gate_open", [])), 0, 0, "code", fmt="{}")
    row("short_whips_kept_in_walks", meta.get("walk_whips", 0), None, None, fmt="{}")
    row("gate_hits_trimmed_or_covered", len(meta.get("gate_hits", [])) - len(meta.get("gate_open", [])), None, None, fmt="{}")
    row("faces_only_runs_over_45s_unbroken", len(meta.get("unbroken", [])), 0, 0, fmt="{}")
    row("protected_stretches_over_30s_exempt", sum(1 for p0, p1 in prot if p1 - p0 > 30), None, None, fmt="{}")
    row("off_usable_talk_uncovered_accepted", len(meta.get("unusable_open", [])), None, None, fmt="{}")
    row("tighten_joins_luma_jump_uncovered", len(meta.get("luma_open", [])), 0, 0, "code", fmt="{}")
    row("tighten_joins_luma_jump_covered", len(meta.get("luma_fixed", [])), None, None)
    row("repair_cutaways_excluded_from_body_pacing", len(repairs), None, None, fmt="{}")
    row("luma_jumps_in_picture_led_or_protected_takes", len(meta.get("luma_exempt", [])), None, None, fmt="{}")
    row("labels_dropped_under_60s_apart", len(meta.get("labels_dropped", [])), 0, 0, fmt="{}")
    since = (-max(prev)) if prev else 0.0  # continuation: seconds since the creator's last label, before our t = 0
    span_min = (rt + since) / 60
    lo_n = math.floor(span_min / P["section_label_every_min"][1]) - (1 if prev else 0)
    row("section_labels", len(labels), max(0 if prev else 1, lo_n),
        max(0, math.ceil(span_min / P["section_label_every_min"][0]) - (1 if prev else 0)), fmt="{}")
    if lab_gap is not None:
        row("mean_min_between_labels", lab_gap, *P["section_label_every_min"])
    row("text_items", len(edl["text"]), 0, math.ceil(style["text"]["max_items_per_20min"] * rt / 1200), fmt="{}")
    row("music_coverage", meta["music_plan"]["coverage"], *style["audio"]["music"]["coverage_share"], "code")
    row("transitions", len(edl["transitions"]), 0, max(1, math.floor(style["transitions"]["max_share_of_joins"] * joins)), "code", fmt="{}")
    sp = style["audio"]["sfx"]["per_video"]  # per ~20-min video; scaled to this runtime
    row("sfx_count", len(edl["sfx"]), math.floor(sp[0] * rt / 1200), math.ceil(sp[1] * rt / 1200), "code", fmt="{}")
    events = []
    for ev, items, used in meta["body_events"]:
        tk = sum(i["end"] - i["start"] for i in items if i["role"] != "montage")
        mo = sum(i["end"] - i["start"] for i in items if i["role"] == "montage")
        events.append({"group": ev["group"], "budget_s": ev["budget_s"], "actual_s": round(tk + mo, 1),
                       "takes_s": round(tk, 1), "montage_s": round(mo, 1), "montage_shots": len(used)})
    gate = {"hits": meta.get("gate_hits", []), "uncovered": meta.get("gate_open", [])}
    return {"runtime_s": rt, "picture_gate": gate, "definitions": {
        "viewer median shot": "PRIMARY median: body shots between every visible picture change incl. both edges of every "
                              "cutaway (repairs too); only same-take jump cuts skipping <= 3 s are not changes; protected moments exempt",
        "cutaway": "a variety overlay over continuing dialogue counts as one shot change (its start); repair cutaways (damaged "
                   "picture, off-face, luma) are corrections and are excluded from shot changes; raw cuts count every in and out",
        "shot change": "main join where the clip or take_group changes, or where one take skips more than "
                       f"{SKIP_IS_SHOT_S:.1f} s of source time (a different moment), plus overlay in/out; used for sizzle, "
                       "first-2-min and body targets (style targets were measured on untightened drafts)",
        "body_cuts tolerance": "upper bound = style max x 1.1 for body_cuts_per_min and body_median_shot_s",
        "protected": "performances, emotional_peak and ending_button takes: untightened, no cutaways, exempt from body "
                     "pacing and from the faces-only rule",
        "jump cut": f"join inside one take that skips <= {SKIP_IS_SHOT_S:.1f} s of source (pause/false-start removal)",
        "raw cut": "every main join incl. tighten jump cuts inside a take, plus overlay in/out; used for the uncut-stretch "
                   "targets (share over 20 s, longest unbroken) and reported as raw_* rows"},
        "rows": rows, "events": events, "music_plan": meta["music_plan"]}


# ---------------------------------------------------------------- driver

def vo_timing(story, meta, style):
    """VO sentences with estimated start times (speaker's pace from the slot start) + the sizzle shot slots, so the
    story can put each sizzle pick under the line it illustrates. Times are code's, not the LLM's."""
    v = meta.get("vo")
    if not v or not story.get("vo_script"):
        return "(no voiceover)"
    rate, t, out = v["rate_wps"], v["t"], []
    for sent in re.split(r"(?<=[.!?])\s+", story["vo_script"].strip()):
        out.append(f"{t:5.1f}s  {sent}")
        t += len(sent.split()) / rate
    slots = [f"slot {k + 1}: {x['t']:.1f}-{x['t'] + x['end'] - x['start']:.1f}s {x['clip']}"
             for k, x in enumerate(s for s in meta["main"] if s["section"] == "sizzle")]
    return "VO lines (estimated start):\n" + "\n".join(out) + "\n\nCurrent sizzle shots in order:\n" + "\n".join(slots)


def write_txt(path, edl, pac, notes):
    lines = [f"# {edl['job']} first cut, runtime {pac['runtime_s'] / 60:.2f} min, {len(edl['segments'])} segments",
             "# t | clip | role | text   (overlay rows marked ^, text items marked >>)"]
    ev = sorted([(s["t"], 0, s) for s in edl["segments"]] + [(x["t"], -1, x) for x in edl["text"]], key=lambda r: (r[0], r[1]))
    for t, _, x in ev:
        ts = f"{int(t // 60):02d}:{t % 60:05.2f}"
        if "kind" in x:
            lines.append(f"{ts} | >> {x['kind']}: {x['content']}")
        else:
            lines.append(f"{ts} | {'^' if x['track'] == 'overlay' else ' '}{x['clip']} {x['start']:.2f}-{x['end']:.2f} | "
                         f"{x['role']} | {x['text'] or '(' + x['reason'][:60] + ')'}"
                         + (f"  [{x['transition_out']}]" if x.get("transition_out") else ""))
    lines += ["", "# pacing"] + [r["line"] for r in pac["rows"]] + ["", "# notes"] + [f"- {n}" for n in notes]
    path.write_text("\n".join(lines) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True, type=pathlib.Path)
    ap.add_argument("--logs", default="claude_frames", help="log/<backend>/ to read: claude_frames or gemini_video")
    ap.add_argument("--style", type=pathlib.Path, default=G.ROOT / "styles/vlog/style.json")
    ap.add_argument("--target-min", type=float, help="target runtime (default: middle of style runtime_min)")
    ap.add_argument("--replan", action="store_true", help="ignore an existing edit/story.json")
    ap.add_argument("--max-revise", type=int, default=2)
    ap.add_argument("--no-llm", action="store_true", help="assemble edit/story.json as-is, no LLM calls")
    ap.add_argument("--findings", type=pathlib.Path, nargs="*", help="review findings files -> forces one story-revise pass")
    ap.add_argument("--reference", type=pathlib.Path, help="one-time reference (e.g. score/story-compare.md: what the creator's cut kept)")
    ap.add_argument("--live", action="store_true",
                    help="write into the live projects/<job>/edit/ (required to overwrite an EDL that has a ready marker)")
    a = ap.parse_args()
    userenv.vlog_route()
    job = a.job.resolve()
    live = (G.ROOT / "projects").resolve() in job.parents
    if live and not a.live and (a.no_llm or (job / "edit/_edl_ready.ok").exists()):
        # Hard guard: a replay/regression (or any run over a shipped EDL) never touches the live job. It runs on a
        # scratch copy: heavy inputs symlinked, edit/ and work/ copied. --live is the only way to write the real one.
        import shutil
        import tempfile
        scratch = pathlib.Path(tempfile.mkdtemp(prefix=f"vlog-edit-{job.name}-")) / job.name
        scratch.mkdir(parents=True)
        for d in job.iterdir():  # only edit/ and work/*.json are copied (small); renders and media stay symlinked
            if d.name == "edit":
                shutil.copytree(d, scratch / d.name, symlinks=True)
            elif d.name == "work":
                (scratch / "work").mkdir()
                for f in d.glob("*.json"):
                    shutil.copy2(f, scratch / "work" / f.name)
            else:
                (scratch / d.name).symlink_to(d)
        print(f"guard: live job {job} not touched; writing to scratch copy {scratch} (pass --live to write the real one)")
        job = scratch
    style = json.loads(a.style.read_text())
    if (job / "input/style_overrides.json").exists():
        style = merge(style, json.loads((job / "input/style_overrides.json").read_text()))
        print("style: job overrides merged from input/style_overrides.json")
    cont = G.continuation(job)
    findings = "\n\n".join(f"## {f.name}\n{f.read_text()}" for f in a.findings) if a.findings else None
    reference = a.reference.read_text() if a.reference else "(none)"
    excerpt = "(none)"
    if findings and (job / "edit/edl.json").exists():  # the reviewed EDL, before this run overwrites it
        old = json.loads((job / "edit/edl.json").read_text())
        ids = [int(x) for x in re.findall(r"\bs(\d{4})\b", findings)]
        lo, hi = (min(ids) - 2, max(ids) + 2) if ids else (0, 60)
        excerpt = "\n".join(f"{x['id']} | {x['t']:.2f} | {x['clip']} | {x['start']:.2f}-{x['end']:.2f} | {x['role']} | {x['text'][:120]}"
                             for x in old["segments"] if x["track"] == "main" and lo <= int(x["id"][1:]) <= hi)
    clips, logs = G.load_job(job, a.logs)
    words = G.load_words(job)
    gdoc = json.loads((job / "edit/groups.json").read_text())
    groups = gdoc["groups"]
    lib = capcut_library.build()
    target = a.target_min or mid(style["pacing"]["runtime_min"])
    target_rng = style["pacing"]["runtime_min"] if not a.target_min else [round(target * 0.9, 2), round(target * 1.1, 2)]
    day_of = {c: g["day"] for g in groups for c in g["clips"]}
    eligible = sum(1 for l in logs.values() if not G.flagged(l))
    sizzle_rng = (min(14, eligible), min(22, eligible)) if not cont else (0, 0)  # brief: 14-22 picks, one per clip
    if cont:  # the whole video should run the style's range; the creator's part already fills `at`
        at_min = cont["append"]["at"] / 60
        whole = style["pacing"].get("continuation_total_min", [20, 28])
        target_rng = [round(max(1.0, whole[0] - at_min), 2), round(whole[1] - at_min, 2)]
        target = mid(target_rng)
    story_schema = json.loads(userenv.read(SKILL / "schemas/story.schema.json"))
    llm_schema = {k: v for k, v in story_schema.items() if k not in ("$schema", "$id", "title")}
    llm_schema = json.loads(json.dumps(llm_schema))
    llm_schema["required"] = llm_schema["required"] + ["context_lines", "vo_script"]
    if cont:  # no cold open, title or intro in a continuation of their own edit
        llm_schema["required"] = ["events", "reflection", "music", "notes", "context_lines", "runtime_target_min"]
        for k in ("title_text", "title_sub", "establishing", "sizzle", "intro", "vo_script"):
            llm_schema["properties"].pop(k, None)
        story_schema = dict(story_schema, required=llm_schema["required"])
    thr = style["pacing"]["tighten_takes"]["remove_pauses_over_s"]
    shared = {"reference": reference, "groups": compact_groups(groups), "logs": compact_logs(clips, logs, day_of),
              "transcripts": compact_transcripts(words, clips, thr, logs),
              "music": "\n".join(f"{m['name']} | {m['duration_s']:.0f} | {m['category']}" for m in music_choices(lib)) or "(empty)"}
    cache = job / "edit/llm"
    story_path = job / "edit/story.json"
    if story_path.exists() and not a.replan:
        story = json.loads(story_path.read_text())
        print(f"story: using existing {story_path}")
    elif a.no_llm:
        sys.exit("no edit/story.json and --no-llm given")
    else:
        fill = shared | {"style": compact_style(style), "fixes": json.dumps(style["fixes"]),
                         "target_runtime_s": str(round(target * 60)), "sizzle_min": str(sizzle_rng[0]),
                         "sizzle_max": str(sizzle_rng[1])}
        if cont:
            fill = {k: v for k, v in shared.items() if k != "reference"} | {
                "style": compact_style(style), "at_min": f"{cont['append']['at'] / 60:.2f}",
                "lo": str(target_rng[0]), "hi": str(target_rng[1]),
                "story_so_far": "\n".join(cont["story_so_far"]), "selects": ", ".join(cont["selects"])}
            story = G.call_llm("story-continue.v1", fill, llm_schema, cache)
        else:
            story = G.call_llm("story-plan.v4", fill, llm_schema, cache)
    strip = lambda st_: {k: v for k, v in st_.items() if not (cont and k in (
        "title_text", "title_sub", "establishing", "sizzle", "intro", "vo_script"))}
    story = strip(story)
    jsonschema.validate(story, story_schema)
    story, probs = sanitize(story, clips, logs, words, groups, lib, sizzle_rng)
    for p in probs:
        print(f"story check: {p}")
    asm = Asm(job, style, clips, logs, words, groups, lib)
    edl_schema = json.loads((SKILL / "schemas/edl.schema.json").read_text())
    revise_schema = {"type": "object", "additionalProperties": False, "required": ["changes", "story"],
                     "$defs": story_schema["$defs"],
                     "properties": {"changes": {"type": "array", "items": {"type": "string"}},
                                    "story": {k: v for k, v in llm_schema.items() if k != "$defs"}}}
    for loop in range(a.max_revise + 1):
        edl, meta = asm.build(story)
        check_invariants(edl, clips, edl_schema, style)
        pac = pacing(edl, meta, style, target_rng)
        fails = [r for r in pac["rows"] if r["ok"] is False and r["owner"] == "llm"]
        print(f"\npass {loop}: runtime {pac['runtime_s'] / 60:.2f} min, {len(edl['segments'])} segments, "
              f"{sum(1 for r in pac['rows'] if r['ok'] is False)} ✗ ({len(fails)} story-fixable)")
        if (not fails and not (findings and loop == 0)) or loop == a.max_revise or a.no_llm:
            break
        out = G.call_llm("story-revise.v8", shared | {"findings": findings or "(none)", "edl_excerpt": excerpt if loop == 0 else "(none)",
            "pacing": "\n".join(r["line"] + ("" if r["owner"] == "llm" else f"  [{r['owner']}]") for r in pac["rows"]),
            "events": json.dumps(pac["events"]), "story": json.dumps(story),
            "vo_timing": vo_timing(story, meta, style)}, revise_schema, cache)
        new = out["story"]
        new["revisions"] = story.get("revisions", []) + [f"loop {loop + 1}: {c}" for c in out["changes"]]
        new = strip(new)
        jsonschema.validate(new, story_schema)
        story, probs = sanitize(new, clips, logs, words, groups, lib, sizzle_rng)
        for p in probs:
            print(f"story check: {p}")
        for c in out["changes"]:
            print(f"  revise: {c}")
    ed = job / "edit"
    story_path.write_text(json.dumps(strip(story), indent=1))
    tmp = ed / "edl.json.tmp"  # atomic: a renderer reading edl.json never sees a half-written file
    tmp.write_text(json.dumps(edl, indent=1))
    tmp.replace(ed / "edl.json")
    if meta.get("vo"):
        v = meta["vo"]
        pac["vo_slot"] = v["entry"]
        (ed / "vo_script.md").write_text(
            f"# Cold-open voiceover ({userenv.NAMES['creator']} records this)\n\nSlot: {v['t']:.1f}s to {v['t'] + v['dur']:.1f}s "
            f"({v['dur']:.1f}s at the creator's measured pace of {v['rate_wps']} words/s, {v['words']} words"
            + (f"; trim about {v['trim_words']} words so it ends before the closing stinger" if v.get("trim_words") else "")
            + "). "
            f"Music ducks under it; the render leaves the bed in place until the VO file exists.\n\n"
            + story["vo_script"].strip() + "\n")
    pac["notes"] = probs + asm.notes + [
        f"audio fade {FADE_S * 1000:.0f} ms at every talk/hang cut edge is for the renderer (no EDL field)",
        f"talk out-points = last word end + {TAIL_S * 1000:.0f} ms"]
    pac["style_targets_from"] = str(a.style)
    (ed / "pacing.json").write_text(json.dumps(pac, indent=1, ensure_ascii=False))
    write_txt(ed / "edl.txt", edl, pac, pac["notes"])
    print("\n".join(r["line"] for r in pac["rows"]))
    for n in pac["notes"]:
        print(f"note: {n}")
    print(f"wrote {ed}/edl.json, pacing.json, edl.txt, story.json")


if __name__ == "__main__":
    main()
