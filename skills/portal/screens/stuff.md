# Your stuff screen

Top-bar link, open with `#stuff`. Three tabs: Your uploads (the brand kit), Inspiration (the board the style is
learned from) and What I learned. Everything lives in `~/.config/video-editor/` (`VE_CONFIG`; survives an uninstall).
Rows go to the open job's `edit/feedback.jsonl` with `"screen": "stuff"`. `ve portal` with no folder opens this screen
without a job: it reuses a live portal, else starts one on a scratch job `CONFIG/kit/session/` (rows then go to
`CONFIG/kit/session/edit/feedback.jsonl`; the other screens are empty there).

- Your uploads: logo (PNG/JPG, newest is used), fonts (TTF/OTF) and music (MP3/M4A/WAV), both only with "I own this",
  intro and outro (MP4/MOV), overlays (PNG). Colours are `#RRGGBB`, up to 12.
- Inspiration: two pockets, My past posts (`past`) and Creators I like (`inspo`), MP4/MOV up to 4 GB each. Each card
  has a note ("what I like about it", up to 300 characters, plain text: a link in it is text, never fetched), a chip
  (Studied / Studying / Not studied this time / Not studied yet) and Remove (the file moves to `<pocket>/.trash/`).
  The same bytes twice are refused ("already on the board"). `kit/main/kit.json` holds `{colours, logo, fonts: [{file,
  family, owned}], music: [{file, owned}], intro, outro, overlays: [], past: [{id, file, added, note?}], inspo: [...]}`;
  `id` is `p-`/`i-` + 8 hex of the file's first MB and size.
- What I learned: rules and notes from `CONFIG/styles/<base>/learned.json` (the learner's output), one card per rule
  across the two bases ("Talking and voiceover videos"), each labelled From your own posts / Borrowed from creators
  you like (the idea, not their look) / Both, and "From 1 video" when it is. Looks right applies the rule's `patch`
  to the user style `CONFIG/styles/<base>.json` only when every path and value is allowed for that rule
  (`vlog-edit/scripts/patchable.py`) and `stylecfg.load` accepts the result; otherwise the creator sees why and the
  style is unchanged. A colour rule needs its own "Yes, change the colour" tick (no grading unless asked). Undo puts
  back what each path held before; a path changed since is left as is, and the page says so. Notes have Fix this only.
  Approvals live in `CONFIG/styles/<base>/approved.json` as `{key: {sha, prev}}` (an older `{key: sha}` still reads as
  approved; undo then has no earlier value), so a revised rule shows as not approved. The preview card shows
  `CONFIG/styles/<base>/preview/*.png`, re-made after every approve and undo (`vlog-edit/scripts/preview_still.py`).
- Writes outside the job, by design (plan v1 FM 16/17, accepted by enoch; style-and-inspo v1.2): approve and undo
  write the user style, `approved.json` and the preview stills; uploads, notes, removals and colours write
  `CONFIG/kit/main/`; `ve portal` with no folder makes `CONFIG/kit/session/`. Nothing in the shipped styles.

1. Say, in one line: "Here's your stuff: add your logo, colours, fonts and music once, drop videos you like on the
   Inspiration tab, and check what I learned."
2. Gate: AskUserQuestion, header "Your stuff", question "Happy with your style?". Options: "Save my style (my pick)",
   "Show me a test video first", "Use a starter style instead". "Show me a test video first" in this version: "Here
   are stills for now; a test render is coming." "Use a starter style instead": run `ve setup-style starter`.
3. Rows from line K+1:
   - `{"type": "kit_upload", "kind", "file", "size", "own"?}`, `{"type": "kit_colours", "from", "to"}`
   - `{"type": "inspo_add", "kind", "id", "file", "note"}`, `{"type": "inspo_note", "id", "from", "to"}`,
     `{"type": "inspo_remove", "id"}`: the board changed (the style-builder skill studies it).
   - `{"type": "rule_ok", "style", "key", "learned_sha", "grade"?}`, `{"type": "rule_undo", "style", "key",
     "learned_sha"}`: already applied to the user style.
   - `{"type": "rule_fix", "style", "key", "text", "learned_sha"}`: revise that rule or note with the creator's
     words. Never apply a fix as config yourself; it goes back through Looks right.
