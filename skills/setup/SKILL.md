---
name: setup
description: Set up Video Editing on this Mac (one-time download of the video tools, Python and the speech model), check that it is ready, or pick a starter style. Use when the creator asks to install, set up, fix or check Video Editing, asks how setup is going, or when the session start line says setup is not finished.
---

# Setup

The creator is not technical. One step at a time, in plain words. Never show stack traces, file paths or commands
unless they ask. Everything downloads into Video Editing's own folder; nothing needs a password or the Terminal.

Every command below is `ve <something>`. The first time, the app asks for permission to run `ve`: tell the creator
"Pick 'Yes, and don't ask again' so I don't have to ask you every time."

## Steps

1. Run `ve doctor`. If the last line is `doctor: ready` and it shows "Styles chosen", tell the creator Video Editing is
   ready and stop.
2. If a `FAIL` line is about the Mac itself (Apple Silicon, macOS version, free space), explain it in one sentence
   with its `->` fix and stop. Setup cannot fix those.
3. Tell the creator: "Setting up Video Editing. It downloads about 2.4 GB once (the speech model is most of it), about
   5 minutes on a fast connection. You can keep chatting while it runs."
4. Run `ve setup` **in the background** (Bash `run_in_background`). When the creator asks, or every few minutes,
   run `ve setup-status` and pass its line on in plain words ("Downloading the speech model, 0.8 of 1.6 GB").
5. When it finishes:
   - Last line says everything is ready: go on.
   - Anything else: tell the creator the message in plain words. If it stopped part-way or says to say "set up
     Video Editing" again, run `ve setup` again: it continues where it stopped and never starts over.
   - If it says setup is already running, use `ve setup-status` instead.
6. Ask with AskUserQuestion, header "Style", question "How should your videos look?", options:
   "Use a starter style (my pick)": clean captions and pacing for talking videos and short voiceover videos;
   "Customize my style": learn it from your own videos or creators you like: you'll drop them into Your stuff next.
   - Starter: run `ve setup-style starter`.
   - Customize: run `ve setup-style custom`. It keeps the starter styles until yours is learned (so videos work
     right away) and marks your style as pending. Then follow the `style-builder` skill: it opens Your stuff with
     `ve portal` (no folder needed) on the Inspiration tab, where the creator drops one or more of their own posts
     and/or videos from creators they like. One video is enough to start, and none at all is fine: its gate offers
     "Use the starter style", which runs `ve setup-style starter`.
   If the settings file is not valid, the command says so and changes nothing: tell the creator, and do not edit
   the file yourself.
7. Run `ve doctor` once more. `WARN` lines are fine (CapCut can be installed later; "Style not customized yet" stays
   until the creator approves a learned rule). Tell the creator in one line
   that Video Editing is ready and what to do next: "Point me at a folder of clips and tell me what the video is about."

## Notes

- The video tools are ffmpeg builds by Martin Riedl (GPLv3), downloaded from his site on this Mac.
- `ve doctor --deep` re-checks every downloaded file and runs a short test transcription. Use it when a later stage
  fails in a way that looks like a broken install.
