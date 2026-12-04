# Your video screen

Step 1, one page per video: the Brief, then three pockets. Open with `#video` (with no hash the portal opens it too).
The server picks every folder from the pocket and the file type; the page never names a path.

| Pocket | Takes | Lands in |
|---|---|---|
| Raw footage | MOV, MP4, M4V | `input/raw/` (read in place by `ve ingest --src <job>/input/raw`) |
| Audio: voiceover | MP3, M4A, WAV, up to 200 MB | `audio/vo/` |
| Audio: music | same, only with "I own this" ticked | `input/music/` |
| Assets | PNG/JPG up to 10 MB, TTF/OTF (with "I own this") up to 20 MB, PDF/TXT/MD up to 20 MB | `input/kit/{logo,fonts,docs}/` |

Docs are download-only in the panel. Read them yourself as context for the plan.

1. Say, in one line: "Tell me what this video is for in the Brief, then drop your clips, voiceover and anything else into
   its pocket."
2. Folder already on the Mac: run `ve pick-folder`. It opens the Mac's own folder window and prints the folder (or "No
   folder picked." and exit 1). Run `ve ingest` on that folder; the folder is read in place, never moved. The server
   never reads it.
3. Interview answers go in with `ve brief <job> platform=tiktok goal="..." avoid="..." vo_mode=voice`. Format follows the
   platform (youtube is YouTube, the rest vertical). `ve brief <job> format=youtube` sets it by hand and the page says
   so; a platform change then keeps it. `format=auto` hands it back to the platform.
4. Gate (after the `ve portal-status` check in SKILL.md step 5): AskUserQuestion, header "Your video", question "Ready
   for me to start?". Options: "Start with what's here (my pick)" and "I'm still adding things". Do not go on until
   they pick the first one.
   Right before the card, run `ve gate <job> open video "Ready for me to start?"`.
   Once the creator answers, whichever option, run `ve gate <job> close`.
5. Read `<job>/edit/feedback.jsonl` from line K+1, rows with `"screen": "video"`:
   - `{"type": "brief", "changes": {field: {"from", "to"}}}` for platform, goal, avoid, format, vo_mode; a script save
     is `{"changes": {"script": {"sha256", "lines"}}}` (read `edit/script.txt` for the text).
   - `{"type": "upload", "pocket": "raw|vo|music|kit", "file", "size", "own"?}`.
   Current values are in `edit/brief.json` (`platform`, `goal`, `avoid`, `format`, `vo_mode`) and `edit/script.txt`.

Step chip: In progress while an ingest lease is live (`log/runs/ingest.<run>.json`), Done once a brief is saved and footage
exists, else Your turn.
