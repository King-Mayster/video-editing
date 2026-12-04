# Screening room

Where the creator watches each take, leaves notes at exact moments, keeps parts they love, asks for plan changes, and fixes
transcript words that become captions. Open with `#screening` after a render.

## After every render (code first, then the explanation)

1. Record the take: `ve run take.py <job> --notes <batch ids this take answers, comma separated>`. It reads the render's
   `work/cut-vN.qc.txt` and stores `{n, file, edl, edl_sha, plan_rev, fixes_sha, fixes, notes_addressed, made_at}` in
   `edit/takes.json`. Never edit that file yourself.
2. Explain it: `ve run take.py <job> --summary N`. If it prints `"cached": true`, stop here. Otherwise run the prompt
   `prompts/cut-explain.v1.md` (this skill) with the four inputs it printed, write the JSON answer to a temp file and store it
   with `ve run take.py <job> --explain N <answer.json>`. Code checks the shape and keys it to the take's EDL, so the page shows
   "This explanation is for an older version" if it ever stops matching.
3. Before any re-cut, check the keep ranges: `ve run timeline.py <job> keeps`. A range reported `"kept": false` in the new take
   was changed: tell the creator which one and why, in words, before the gate.

## With the creator

1. One line: "Take N is ready. Pause anywhere to leave a note; fix any word in the transcripts and the captions follow."
2. Gate: AskUserQuestion, header "Take N", question "How's take N?". Options: "Make take N+1 with my K notes (my pick)",
   "Keep watching", "This one's final". K counts the note, keep, plan_change and caption_fix rows after line K+1. On "Keep
   watching", wait for the next message and ask again.
   Right before the card, run `ve gate <job> open screening "How's take N?"`.
   Once the creator answers, whichever option, run `ve gate <job> close`.
3. Read `feedback.jsonl` from line K+1, rows with `"screen": "screening"`:
   - `{"type": "note", "take", "t", "text", "at": {"segment", "clip", "src", "over"}}`: `t` is seconds into that take; `at` is
     what code found under it in that take's EDL (main segment, clip, source time, and the graphic or cutaway on top).
   - `{"type": "keep", "take", "from", "to"}`: leave that stretch as it is in the next take (step 3 above checks it).
   - `{"type": "plan_change", "take", "text"}`: a change to the plan, not to one moment; revise the plan first.
   - `{"type": "caption_fix", "key", "lines", "changed", "fixes", "fixes_sha"}`: the creator fixed transcript words. The
     fixes are already in `edit/captions_fix.json`; the assemblers apply them (captions only, never the cut, never a timing).
     Re-assemble and render; nothing else to do.
   - `{"type": "transcript_ok", "key", "fixes_sha"}`: the creator approved that transcript as it was.
   Every row has a `batch`; pass the batches a take answers to `take.py --notes`.

## What the page writes and how

- Notes, keeps and plan changes are rows; the server fills `take`, `at` and checks the time against the take's length.
- Transcript lines are `assemble_short.vo_words` of `transcript/<clip|vo>.json`, one line per WhisperX segment, only lines
  that play in the take. Save fixes sends the edited lines; the server diffs each against the original words with
  `captionfix.diff`, adds the line's start index and replaces that line's fixes in `edit/captions_fix.json` (atomic write
  under the portal lock), `_base` = sha256 of the transcript bytes. A re-run transcript makes old fixes stale: the page says
  so and the next save drops them.
- Step chip: Your turn once a take exists.
