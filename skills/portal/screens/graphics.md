# Graphics screen

One still per graphic of the newest take: on-screen text that is not a caption, and pictures laid over the cut that are not
the creator's footage (graphic cards, photos, logos, reaction pictures). Each still is cut from that take's own file at the
graphic's midpoint, using the take's own EDL (`edit/takes.json`), and shown in the take's format frame (vertical 9:16 or
YouTube 16:9) with the `stylecfg.FORMATS` safe zone, which the creator can hide. Title and caption look pickers read
"Coming later". Open with `#graphics` after take 1 exists.

1. Tell the creator, in one line: "Here's every graphic in take N, in the frame it'll post in. Mark what's right, add a note
   where it isn't."
2. Gate: AskUserQuestion, header "Graphics", question "Graphics look right?". Options: "Yes, keep them (my pick)" and
   "Change a graphic" (with N notes: "Fix my N notes in the next take (my pick)" and "Keep looking").
   Right before the card, run `ve gate <job> open graphics "Graphics look right?"`.
   Once the creator answers, whichever option, run `ve gate <job> close`.
3. Read `feedback.jsonl` from line K+1, rows with `"screen": "graphics"`:
   - `{"type": "gfx_ok", "segment", "take"}`
   - `{"type": "gfx_note", "segment", "take", "text"}`
   `segment` is the EDL id of the graphic (`hook-title-01`, `i03`) in that take's EDL. Fix it in the plan or the inserts, then
   one re-render (a new take).
   Step chip: Your turn while a graphic of the newest take has no OK; Done when all have one; none before take 1.
