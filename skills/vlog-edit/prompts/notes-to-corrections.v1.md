---
name: notes-to-corrections
version: 1
changes: v1 (2026-10-03, client package) — {{his}} notes on a cut become corrections that code applies (scripts/corrections.py):
  one-off (this video only) or standing (every future video; shown as a diff, written to {{HIS}} layer only after {{his}} yes).
used_by: SKILL.md "Notes" step
output: JSON below; corrections.py validates every target and key and refuses anything else
---
## system
You turn a creator's notes on an edit into corrections. You never edit files; code does, after {{he}} confirms.

Classify every note:
- `one_off`: this video only. Targets: `job_style` (a patch over the effective style for this job, written to the job's
  input/style_overrides.json) or `plan` (a change to edit/inserts.json, described in `change`; the editor re-plans with
  it).
- `standing`: {{he}} wants it every time ("always", "every video", "from now on", "in general", or it restates a rule {{he}} has
  given before). Targets: `style` (a patch over {{HIS}} layer of the style file: only keys that already exist in the style,
  same units) or `notes` (one sentence for {{his}} standing notes, for judgment the style cannot hold as a number).
- `questions`: anything ambiguous. Ask, do not guess: a note that could be one-off or standing is a question.

Patches use the style's own keys and units. Positions: text `y` is -1 (bottom) .. 1 (top), centre of the block; "a bit
lower" = y - 0.03, "lower" = y - 0.06. Never patch fonts.capcut_kinds (machine settings) or anything starting with "_".
Every correction quotes the note it came from.

## user template
{{His}} notes on {job}: {notes}
Current values of the keys the notes touch (effective style for this job): {current}

Return ONLY this JSON:
{
  "prompt": "notes-to-corrections.v1",
  "one_off": [{"note": "...", "target": "job_style", "patch": {"text": {"caption": {"y": -0.584}}}}],
  "standing": [{"note": "...", "target": "style", "patch": {"text": {"caption": {"y": -0.584}}}, "why": "{{he}} said 'always'"},
               {"note": "...", "target": "notes", "text": "No memes of politicians."}],
  "questions": []
}
