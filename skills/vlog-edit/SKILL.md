---
name: vlog-edit
description: The editing engine behind Video Editing, reached through the make-video skill, which asks what the creator is making and picks the route. Handles multi-clip vlog footage (hundreds of camera clips, no script: ingest and QC every clip, shot-log it with a vision backend, group it into days/events, let the LLM pick and order the story, then emit one EDL that code turns into a 1080p30 first-cut render and an editable CapCut draft), plus its short voiceover and talking-head routes. Use directly when the creator asks for a trip or vlog edit.
---

# vlog-edit — AI first cut + editable CapCut draft

**Whole job:** turn a folder of raw trip footage into a first cut in the creator's vlog style
(`styles/vlog/`) that they can finish by hand in CapCut. The same skill also runs the short voiceover and talking-head routes below;
the `make-video` skill asks which one the creator wants.

## Job layout

```
projects/<job>/
  input/manifest.json      # every source clip: path, size, captured_at, fps, orientation, QC
  input/music/             # licensed tracks only, supplied by the creator. Empty = no music.
  proxy/                   # 960x540 proxies (read the 4K originals once, at ingest)
  audio/                   # per-clip wav for WhisperX + loudness
  transcript/              # per-clip WhisperX json (word timings)
  log/sheets/              # contact sheets (1 frame / 2 s) for the claude_frames backend
  log/claude/<clip>.json   # shot logs, one per clip, schemas/shotlog.schema.json
  log/gemini/<clip>.json   # same schema, gemini_video backend
  edit/groups.json         # days/events (code) + event names (LLM)
  edit/story.json          # LLM story plan, by segment/clip id only
  edit/edl.json            # schemas/edl.schema.json — the one source of truth for both deliverables
  edit/pacing.json         # pacing report vs style.json targets
  work/                    # render scratch (disposable)
  score/                   # comparison vs the published video
```

## Code vs LLM — never blur them

| Code (deterministic, re-runnable) | LLM (judgment) | Sub-agents |
|---|---|---|
| ingest, proxies, QC (`qc_measured`), capture-time ordering, day/time-gap grouping, snapping picks to word boundaries, take tightening (gaps > `pacing.tighten_takes.remove_pauses_over_s`), pacing math, loudness, EDL → render, EDL → CapCut draft, scoring | shot logging (per clip, schema-bound), event names, story picks and order, text-card copy | review passes (technical QA, composition) per `CLAUDE.md` |

The LLM refers to footage **by id** (clip id, `usable[]` index, segment id). It never writes
timestamps into the EDL by hand and **never writes CapCut JSON**.

## Running scripts

Run every script below as `ve run <script> [args]`, for example `ve run transcribe.sh <job>` or
`ve run assemble_talk.py <job>`. `ve` runs it on Video Editing's own Python, ffmpeg and WhisperX, never the Mac's. In the
source checkout, where `ve` is not on PATH, use `.claude/skills/portal/scripts/ve run ...` (it uses the repo `.venv`).
Never call `python3`, `./.venv/bin/python` or `scripts/<name>` directly.

## Footage from Photos, and photos as clips

Both write into the job's `input/raw/` folder (the portal's Raw footage pocket lands there too), then ingest reads it.

- `ve run photos.sh albums` lists album names with item counts. `ve run photos.sh export "<album>" <job>/input/raw` or
  `ve run photos.sh export-dates <YYYY-MM-DD> <YYYY-MM-DD> <job>/input/raw` copies the originals out of the Photos app
  (it downloads iCloud originals itself, so a big album can take a while). It finds by album name and date range only,
  never by what is in the picture. The first run makes the Mac ask "Terminal wants to control Photos": tell the creator
  to click OK. If they said no, the script prints where to allow it (System Settings > Privacy & Security > Automation).
  The destination must end in `input/raw`.
- `ve run stills.py <job>/input/raw [--secs 3]` turns each photo (jpg, png, heic) into a silent 3-second
  `<name>-photo.mp4` beside it, at the photo's own shape; the route's reframe fits it to the canvas. Run it before
  `ve run ingest.py --src <job>/input/raw --job <job>`, which only reads video files.

## Run order

| Unit | Step | Output |
|---|---|---|
| U1 | ingest + QC (`ve run ingest.py`) | `input/manifest.json`, `proxy/`, `audio/` |
| U2 | WhisperX per clip (`ve run transcribe.sh <job>`) | `transcript/` |
| U3 | shot log, `ve run shotlog.py --backend claude_frames` (`scripts/backends/claude_frames.py`: `scripts/contact_sheets.py` + `claude -p`); `--recheck <clips>` re-logs valid logs (v3/v4 logs stay done; a v5 re-log adds the card `name`); vision in this session instead: `--begin <clips>` prints the batches, `--record <clip> <answer.json>` validates and writes each log. Every run writes its own file, `log/runs/shotlog.<run>.json`, for the portal (one file per run, so a `--recheck` can run beside a full run) | `log/claude/`, 100% schema-valid |
| U5 | group: code splits days/events by time gap; LLM names them | `edit/groups.json` |
| U6 | assemble: LLM story plan by id → code snaps, tightens, places labels/music, writes pacing report; revise until inside `style.json` pacing | `edit/story.json`, `edit/edl.json`, `edit/pacing.json` |
| U7 | render 1080p30: sidechain duck (style opts in), two-pass loudnorm to `audio_target` | `work/` → deliverable 1 |
| U8 | review loop: 2-min spot render first, then full; tech QA + composition sub-agents | findings → back to U6 |
| U9 | CapCut draft from the real EDL, linking the 4K originals | deliverable 2 |

`run.sh` (source checkout only: it assumes `projects/` in the repo) chains the code units; the LLM units are run by the session. Prompts carry `{{...}}` name placeholders
(filled from `<config>/config.json` names): read a prompt as `ve run userenv.py <this skill's folder>/prompts/<file>` so they come filled. Extras that are not in every install
(CapCut acceptance spike, Gemini backend, scoring, short-form and talk fixtures): `EXTRAS.md` beside
this file, when present.

## Format: vertical or YouTube (every route, chosen per video)

Before assembling, ask once with a decision card (AskUserQuestion): "Phone video, vertical 9:16" / "YouTube,
horizontal 16:9", the remembered choice first and marked "(my pick)" (`format` in config.json; none yet = vertical).
Save the answer with `ve run stylecfg.py format <vertical|youtube> <job>` (writes `edit/brief.json` and remembers it).
Format is the canvas only: the style keeps its taste and supplies per-canvas pixel values in `layouts.<format>`; a style
with no layout for the chosen format stops with a plain message. At YouTube, `paper_card` inserts are skipped with a note.
`ve run ingest.py` (U1) runs first for every route: proxies are SDR bt709 (HLG, PQ, P3, bt2020 SDR converted with the
render's own colour chain), so the portal previews the colour the render delivers.
Caption fixes: the creator's transcript edits land in `edit/captions_fix.json` (written by the portal through
`captionfix.diff`); both assemblers apply them to caption text only (`scripts/captionfix.py`), never to timings or cuts. A fix
for an older transcript is ignored with a flag; re-assemble and re-render after the creator saves fixes.
Caption fixes E2E: `ve run e2e_captionfix.sh` (synthetic short + talk jobs).
Formats E2E: `ve run e2e_formats.sh` (generated footage matrix `fixtures/synthetic-formats/`: proxies and renders vs
Apple's own conversion (avconvert for HDR, AVFoundation's BT.709 decode for wide-gamut SDR), then the short and talk routes at both formats).

## Short mode (9:16, voiceover-led)

For a vertical episode whose timeline is a recorded VO (e.g. `styles/<your-short-style>/`), the units change, the
contract does not: one EDL -> render + CapCut draft.

| Step | Code / LLM | Output |
|---|---|---|
| VO transcripts | `ve run transcribe.sh <job> --vo` (audio/vo/vo-NN.mp3) | `transcript/vo-NN.json` |
| beat plan | LLM, `prompts/beat-plan.v2.md` — shots by clip + beat-tag index (`tag_idx`) or `usable[]` index, nouns/SFX/memes by VO word index | `edit/beats.json` |
| assemble | `ve run assemble_short.py <job>` — VO end to end, cuts, captions, lockup, SFX, raw-beat gain | `edit/edl.json`, `edit/pacing.json` |
| render / draft | `ve run render.py`, `ve run capcut_draft.py`, `ve run verify_draft.py` as above (canvas from the EDL) | 1080x1920 or 1920x1080 cut, `AI – …` draft |

Framing is `scripts/reframe.py` in both deliverables (EDL `scale` 1.0 = fill, `reframe_x` -1..1). Short-form render parts
are conformed to bt709 limited range, SAR 1 (mixed parts re-init the composite and drop text).

## Talk route (9:16 talking head + noun-timed inserts, style `talk_style` from `<config>/config.json`)

One continuous take is the timeline; inserts sit on top as overlays (volume 0) so the creator's voice never stops.

| Step | Code / LLM | Output |
|---|---|---|
| take transcript | `ve run transcribe.sh <job>` (audio/<take>.wav) | `transcript/<take>.json` |
| inserts plan | LLM, `prompts/inserts-plan.v3.md` (v1, v2 kept) — kills, hook headline, inserts incl. paper cards, logos and `sound`, reaction SFX, respells, by word index / asset id only | `edit/inserts.json` |
| memes | `ve run memes.py <job>` — Giphy search (cached), short side ≥ 400 px, top-8 sheet `log/memes/<slug>.jpg`; exit 3 until each meme has `pick` (LLM, `prompts/meme-pick.v1.md`; the creator can override), then frozen | `input/memes/*.mp4` + `provenance.json` |
| assemble | `ve run assemble_talk.py <job>` — jump cuts (kills + pauses > 0.4 s), insert windows, captions, hook-title, typed series tag over a real keyboard-typing recording (style audio.sfx_typing, from 0.1 s before the first letter), event SFX from the overlays (click on pop-ins, click + paper ruffle on cards; style audio.event_sfx), reaction SFX at the style's measured offset | `edit/edl.json`, `edit/pacing.json` |
| render / draft | `ve run render.py`, `ve run capcut_draft.py`, `ve run verify_draft.py` unchanged in shape | cut + `AI – …` draft |

Footage from another job is registered by a manifest entry pointing at the original + its `log/beats/*.json` symlinked in.
E2E: `ve run e2e_talk.sh` (synthetic fixture `fixtures/synthetic-talk/`, refusals + `talk_checks.py`; `KEEP=1` reuses the job).
Short route E2E: `ve run e2e_vo_short.sh` (synthetic fixture `fixtures/synthetic-short/`: `say` voiceovers + lavfi clips; style = `short_style` in config.json, or `E2E_STYLE=<name>`).
`paper_card` (heading + 1-4 items, each on its spoken word) is built by `scripts/gfx_build.py` (HyperFrames composition in
`<job>/graphics-build/<id>/`, lint + check + duplicate-frame gate, opaque mp4 in `work/gfx/<id>-<hash>.mp4`, used by both
deliverables); assemble_talk calls it. `sound_s` on a footage insert plays its own audio for that long right after
`until_word`. Per-job look overrides (position, shadow) live in `<job>/input/style_overrides.json`, read by assemble_talk,
render and the CapCut writer; the style file stays the creator's. `logo` stickers: `scripts/logos.py` sources a full-colour PNG from Wikimedia Commons (contrast-checked against the wall, provenance in `input/logos/provenance.json`, unresolvable brands refused); placed with EDL `rect` in both deliverables. `meme_grid` is refused until built (P1).
Style learning: a learned rule may patch only the style paths listed in `scripts/patchable.py`; prompts `prompts/style-learn.v1.md`, `prompts/style-synth.v1.md`; shapes in `schemas/learned.schema.json`. Learner: `ve run learn.py --begin` (board -> frame plan, run open), `--prep <id>` (`scripts/measure.py` facts + sheets + transcript; prints the style-learn prompt), `--record <id> <answer.json>`, `--synth --base <style> [--answer <f.json>]` (first after min(3, total) sources, `partial: true`, then final); `ve run preview_still.py <style> <frame.jpg> <out_dir>` after every approval. E2E: `ve run e2e_learn.sh` (fixture `fixtures/synthetic-style/`).

## Two deliverables, one EDL

1. **Render** — `edl.json` → 1080p30 MP4 (FFmpeg). Goes to `finishing`/`export` like any cut.
2. **CapCut draft** — `edl.json` → `~/Movies/CapCut/User Data/Projects/com.lveditor.draft/AI – <name>/`,
   media linked to the original 4K files, editable tracks. Optional second deliverable; the creator finishes it by hand.

Both come from the same EDL. Changing the edit means changing the EDL and regenerating both, never
patching one of them.

## CapCut safety rules (hard)

- **Code writes the draft, never the LLM.** `scripts/capcut_draft.py` is a deterministic template
  writer seeded from the newest app-authored plain draft in the store (schema markers only, no content).
- Refuses if CapCut is running (`pgrep -x CapCut`), if the target folder exists, or if the name does
  not start with `AI – `.
- Writes **only** the one new `AI – …` folder. Never modifies an existing draft, never modifies
  `root_meta_info.json`. Before and after writing it sha256-hashes every existing
  `draft_info.json`/`draft_content.json` and `root_meta_info.json` and asserts they are byte-identical;
  the snapshot lands in `~/.cache/vlog-edit/capcut-hashes-<ts>.json`.
- If CapCut appears to need an index entry to list a draft, stop and ask the creator: it is their registry.
- `ve run verify_draft.py <draft-dir>` must PASS before handing the draft over; after the creator opens and
  saves it, `--after-open` proves CapCut accepted it.
- Encrypted drafts (opaque `draft_info.json`, `crypto_key_store.dat`) are unreadable, not a parse bug.

## Environment

Everything comes from `ve setup` (Video Editing's data folder): Python 3.12 with Pillow, numpy and `jsonschema`, ffmpeg and
ffprobe, and WhisperX in its own env with its models. `ve run` puts them first on PATH. In the source checkout, `ve run`
uses the repo `./.venv` and the PATH you already have.
