# Plan screen

The route's plan file, shown as numbered parts with the clips each one uses: `edit/story.json` (vlog), `edit/beats.json`
(short) or `edit/inserts.json` (talk), the first that exists. The adapters are code (`scripts/screens/plan.py`); a file they
cannot read shows "Plan not ready", never an error. Open with `#plan` once the plan file is written.

1. Tell the creator, in one line: "Here's the plan: every part of your video with the clips I picked. Mark what's right, add
   a note where it isn't."
2. Gate (after the `ve portal-status` check in SKILL.md step 5): AskUserQuestion, header "Plan", question "Ready to make
   the first take?". Options: "Go with this plan (my pick)", "Change a line", "Try a different story". With N notes from step
   3, the first option reads "Use my N notes and make the take (my pick)". Do not render until the creator picks the first
   option.
   Right before the card, run `ve gate <job> open plan "Ready to make the first take?"`.
   Once the creator answers, whichever option, run `ve gate <job> close`.
3. Read `<job>/edit/feedback.jsonl` from line K+1, rows with `"screen": "plan"`:
   - `{"type": "beat_ok", "beat", "plan_rev"}`: the creator marked that part right.
   - `{"type": "beat_note", "beat", "plan_rev", "text"}`: change that part as the note says.
   `beat` is the part's id (`beat-3`, `insert-2`, `cut-1`, `hook`, `establishing`, `cold-open`, `intro`, `event-2`).
   `plan_rev` is the sha256 of the plan file the creator was looking at. A note whose `plan_rev` is not the current file's
   was written about an earlier plan: check it still applies before acting on it.
4. Notes go into the revision prompt for the route (story-revise / beat-plan) as the creator's findings, in their words.
   Step chip: Your turn while a part of the current plan has no OK; Done when every part has one.
