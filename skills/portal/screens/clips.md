# Clips screen

Every clip, named, labelled and placed in a row by code. Open with `#clips`. Labels, first match wins: no usable span is
Unusable; `talk_framing: framed` is Talking head (tripod, sit-down, interview); `talk_framing: selfie` is Talking to camera;
a log without `talk_framing` (v3) with `selfie-talk`, a `talk` role, or `selfie-walk` with speech is Talking to camera;
`action` is Action; anything else is B-roll. Clips that are not done sit in the "Not done yet" row.
Card names: the shot log's `name` (prompt v5) when it is 2 to 5 words and at most 40 characters; otherwise, and for v3/v4
logs, a short form of the summary's first sentence. The whole summary shows on hover. "recheck my clips" re-logs with
`--recheck <clips>` and fills in names. A creator rename always wins.

The page shows each clip's true state from files code writes (`log/runs/<stage>.<run>.json`, one file per run, and the shot logs): Getting it ready
(ingest running), Claude is watching / Taking a second look (shot log running), Claude is watching this one again (a
clip that could not be reviewed, being reviewed again), Not reviewed yet, Not ready yet, Couldn't review this one. The
page polls by itself; you never need to tell the creator to reload. When the creator says:
- "review my clips": run the shot log (vlog-edit U3).
- "try that clip again": run the shot log for that clip with `--recheck <clip>` (vlog-edit U3).
- "get my clips ready": run ingest (vlog-edit U1), then transcribe (U2) and the shot log (U3).

1. Tell the creator, in one line: "Here are your clips. Change a label, rename or hide anything, then press
   Save changes."
2. Gate (after the `ve portal-status` check in SKILL.md step 5): ask with AskUserQuestion, one question, header
   "Clips", question "Done reviewing?". Count N as in step 3 first. Options: "Send my N changes (my pick)" and
   "Keep looking" (when N is 0: "Nothing to change (my pick)" and "Keep looking"). On "Keep looking", wait for the
   creator's next message, then ask again. Do not go on until they pick the first option.
   Right before the card, run `ve gate <job> open clips "Done reviewing?"`.
   Once the creator answers, whichever option, run `ve gate <job> close`.
3. Read `<job>/edit/feedback.jsonl` from line K+1. Clips lines carry no `screen` key. Each line is one JSON object:
   - `{"type": "relabel", "clip", "from", "to"}` with labels `talking-head`, `talking`, `b-roll`, `action`, `unusable`
   - `{"type": "rename", "clip", "from", "to"}`
   - `{"type": "hide", "clip"}` (the creator pressed Remove; nothing is deleted) or `{"type": "show", "clip"}` (Put back)
   - `{"type": "undo", "batch"}` cancels every line with that `batch`, even one before line K+1
   Every edit line carries `batch` and `ts`. The changes to act on are the edit lines after line K whose batch
   was not undone. That count is N.
4. Before story or beat planning, read `ve portal-view <job>`: each clip's label, name and removed (hidden) state with the creator's
   changes applied. Plan only with clips whose `usable` is true and `hidden` is false; skip the rest. Plan from that, not
   from the raw shot logs.
5. Repeat the changes back in plain words, for example "Pier jump: B-roll to Action. Removed Lens covered.". Use
   them in the next stage: a relabel or hide changes which clips the story and EDL can use; a rename is the
   clip's name from now on.
