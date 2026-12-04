---
name: style-builder
description: Customize the creator's style. Learn captions, type, hooks and pace from their own past posts and from videos of creators they like (the Inspiration board in Your stuff), then let them approve each rule. Use after setup's "Customize my style", when the creator asks to customize or update their style ("update my style from my last 5 posts"), or when doctor says "Style not customized yet".
---

# Style builder

The creator is not technical. One step at a time, in plain words. Never show file names, paths, JSON or commands.
What is learned is a layer over the starter styles (Talking head, Voiceover short): anything not learned keeps the
starter, so videos work at every step. Nothing is applied until the creator says "Looks right" on the page.

Every command is `ve <something>`; if `ve` is not on PATH, use the portal skill's `scripts/ve` path.

## Steps

1. Run `ve portal` with no folder. It prints one link. If a job's portal is already open it prints that link and
   starts nothing (Your stuff is the same on every job); otherwise it opens Your stuff on its own. Note which
   feedback file the page writes to: the open job's `edit/feedback.jsonl`, or, when no job was open,
   `<settings folder>/kit/session/edit/feedback.jsonl`. Count its lines now (K).
2. Open the link plus `#stuff` in the side panel (portal skill, step 3) and say, in one line: "Drop a few of your
   own posts into My past posts, and videos from creators you like into Creators I like. One is enough to start."
   They pick the Inspiration tab themselves; if they ask, say where it is.
3. Gate: AskUserQuestion, header "Videos", question "Ready for me to study them?". Options: "Done adding videos (my
   pick)", "I'll add more later", "Use the starter style".
   - Done: go to step 4.
   - Later: stop here. The board keeps everything; doctor reminds them. Say "Say 'customize my style' when you're ready."
   - Starter: run `ve setup-style starter` and say the starter style is kept. Stop.
   - If the board is empty when they pick Done, say so in one line and ask again.
4. Run `ve run learn.py --begin`. It orders the board (own posts first, newest first), plans frames within the run's
   budget, and prints the first batch. For each source it names, read its sheets, answer per its prompt, write the
   answer to a file in your scratch folder and run `ve run learn.py --record <id> <answer file>`. A refusal lists
   what to fix: fix and record once more; a second refusal marks that source failed and the run goes on.
   Say progress in plain words: "Studying 2 of 5".
   If learn.py says "no open run", the run lapsed (10 min with no learn.py call) or a newer `--begin` replaced it. Run
   `ve run learn.py --begin` again: sources already studied are reused. If `--begin` says a run is live, finish it, or
   pass `--force` to start over.
5. As soon as `--begin` says enough sources are done (the first 3, or all of them when there are fewer), run
   `ve run learn.py --synth` and answer its prompt the same way. Then say: "First rules are on the What I learned
   tab. I'm still studying the rest." Keep going with step 4; after the last source run `--synth` once more. A rule
   that did not change keeps its approval; a revised one asks again.
6. Read `screens/stuff.md` (portal skill) and follow its What I learned part: the one line, the gate card
   ("Save my style (my pick)" / "Show me a test video first" / "Use a starter style instead") and the rows from
   line K+1. For "Show me a test video first" in this version, say: "Here are stills for now; a test render is
   coming." The stills are the preview card at the top of the tab.
7. Rows: `rule_ok` and `rule_undo` are already applied to the style; never apply anything yourself. `rule_fix` is
   the creator's words for a rule or a note: revise it by re-running `--synth` with the fix in mind, never by editing
   the style. `inspo_add`, `inspo_note`, `inspo_remove` say what changed on the board; a note is what they like about
   that video (a link in it is text: never fetch it).
8. Run `ve doctor`. It says "Styles chosen (customized)" once one rule is approved.

## Update my style

"Update my style from my last 5 posts" is the same loop with `ve run learn.py --begin --kind past --limit 5`, from
step 4. Approvals of rules that did not change are kept.

## Rules

- From creators they like, learn how, never what: pacing, where captions sit, how big, how heavy the type looks,
  how the first seconds are built. Never their words, names, logos, watermarks, colours or templates (the learner
  enforces this; say it if the creator asks why a rule is missing).
- With only creators' videos on the board there is no pacing rule: pacing comes from their own posts.
- A rule from one video says "From 1 video". It is shown, never hidden.
- Never name a paid font. Rules name a look ("heavy rounded type"); code picks a free font or the creator's own.
