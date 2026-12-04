# Style: voiceover-short (Video Editing starter)

A neutral starting point for voiceover-led shorts (9:16): a recorded voiceover per beat, shots cut under it, optional raw
camera beats and meme cutaways. Everything the code needs is in `style.json`. Generic choices, not copied from any creator.

- **Cut:** shots 1.0-3.5 s, a cut lands 0.15 s before the word a shot illustrates; raw beats play 2-3 s of camera sound.
- **Type:** Geist Black. Captions white with a 4 px stroke, upper case, 2-6 words, lower area. Lockup on beat 2 and again on
  the last beat: "PART {day}" in the accent over the episode name in white, top left.
- **Colour:** one accent, `#E9C46A`. Clips are colour-matched in the render.
- **Sound:** -14 LUFS, true peak -1 dBTP; camera audio muted under the voiceover, raw beats 3 dB over it.

Make it yours with `<config>/styles/voiceover-short.json` (only the keys you change).
