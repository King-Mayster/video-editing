# Style: talking-head (Video Editing starter)

A neutral starting point for one-take talking-head shorts (9:16). Everything the code needs is in `style.json`; this file
is the human summary. Generic choices, not copied from any creator.

- **Cut:** hard jump cuts on pauses over 0.4 s; inserts (own footage, stills, memes, logos, paper cards) land 0.15 s before
  the word that names them.
- **Type:** Geist only. Captions ExtraBold white, upper case, lower third, soft shadow. Hook title Black white at the top
  until the hook line ends. Sign-off tag "SEE YOU NEXT TIME" types on with a cursor when you say the series phrase.
- **Colour:** one accent, `#E9C46A`, on the sign-off tag and the paper-card heading. Paper cards: blue, green, red, black.
- **Sound:** -14 LUFS, true peak -1 dBTP. At most 2 reaction sounds (gasp, ding); click and paper ruffle on cards.

Make it yours: put only the keys you change in `<config>/styles/talking-head.json` (for example `series_phrase` and
`text.series-tag.content`). The plugin's copy is replaced on every update; your layer is not.
