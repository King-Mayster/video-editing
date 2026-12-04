---
name: portal
description: Open the editor portal in the side panel so the creator can review their clips (labels, names, hidden clips) and send changes back. Use after the shot log has run on a vlog job, or when the creator asks to see, review or fix their clips.
---

# Portal

A local page beside the chat, one screen per step (steps across the top). The server reads the job folder and
nothing leaves the Mac. The page decides nothing: it only records what the creator changed in
`<job>/edit/feedback.jsonl`. Each screen has its own doc with what to say, the gate card and the lines it writes.

## Screens

| Step | Screen | Doc (read before its gate) | Server | Page |
|---|---|---|---|---|
| 1 | Your video | `screens/video.md` | `scripts/screens/video.py` | `web/screens/video.js` |
| 2 | Clips | `screens/clips.md` | `scripts/screens/clips.py` | `web/screens/clips.js` |
| 3 | Plan | `screens/plan.md` | `scripts/screens/plan.py` | `web/screens/plan.js` |
| 4 | Graphics | `screens/graphics.md` | `scripts/screens/graphics.py` | `web/screens/graphics.js` |
| 5 | Screening room | `screens/screening.md` | `scripts/screens/screening.py` | `web/screens/screening.js` |
| 6 | Send | `screens/send.md` | `scripts/screens/send.py` | `web/screens/send.js` |
| top bar | Your stuff | `screens/stuff.md` | `scripts/screens/stuff.py` | `web/screens/stuff.js` |
| top bar | Your videos | `screens/videos.md` | `scripts/screens/videos.py` | `web/screens/videos.js` |

## Steps

1. Note how many lines `<job>/edit/feedback.jsonl` has now (0 if it does not exist). Call it K.
2. Start the portal. Run `ve portal <job folder>`. If `ve` is not on PATH, run
   `sh "${CLAUDE_SKILL_DIR}/scripts/ve" portal <job folder>`. It prints one link like
   `http://127.0.0.1:PORT/?t=...`. Never print or reuse a link from an earlier session.
3. Open that exact link, with everything after `?`, plus `#<screen>` for the screen you want (for example
   `#clips`), in the Browser pane beside the chat. If you cannot open the pane, show the link and say: "Open this
   in the side panel."
4. Read the screen's doc (table above) and follow it: the one line to the creator, the gate card, and how to read
   its lines in `feedback.jsonl` from line K+1.
5. Before every gate card, run `ve portal-status` (same path rule as step 2). It prints `{"unsaved": U}`, the edits
   still unsaved in the panel, across every screen. If U > 0, say "You have U unsaved changes in the panel, press
   Save first." and check again after the creator's next message. If they pick the card's first option while
   `ve portal-status` shows U > 0, give the same warning and ask again.
   Then run `ve gate <job> open <screen> "<question>"` and show the card. After the creator answers, whichever option,
   run `ve gate <job> close`. The Your videos home (`#videos`) shows the video as Waiting for your OK in between.
6. When the review is over, run `ve portal-stop` (or the `scripts/ve` path from step 2).

## Rules

- After every render, record and explain the take with `ve run take.py` and check keep ranges with `ve run timeline.py`
  before the Screening room gate (`screens/screening.md`).
- Never edit `feedback.jsonl` yourself; it is the creator's record.
- The creator never sees file names, JSON, ports or tokens. Talk about clips by their names.
- If the link shows "Forbidden", the token is missing: open the printed link again, whole.
