# Video Editing

Edit videos by talking to Claude. Point it at your clips or your Photos, tell it what you're making, and it cuts a
first version for you: captions, pacing, titles, music levels. You get a finished video to watch and a CapCut project
to fine-tune if you want. Everything runs on your Mac; your footage never leaves it.

## What you need

- A Mac with Apple Silicon (M1 or newer)
- [Claude Code](https://claude.com/claude-code)
- About 5 GB free space (the tools download once, about 2.4 GB)

## Install

Open Claude Code and paste this:

```
Set up the video editor from https://github.com/King-Mayster/video-editing for me.
```

Claude installs it and tells you when to restart Claude Code.

After the restart, say **set up Video Editing**. Claude walks you through the rest in plain words. Setup takes about
5 minutes on a fast connection, and you can keep chatting while it runs. When Claude asks for permission to run `ve`,
pick "Yes, and don't ask again".

Prefer typing it yourself? These two lines do the same thing:

```
/plugin marketplace add https://github.com/King-Mayster/video-editing.git
/plugin install video-editing@video-editing
```

## For Claude: how to install this

If a person asks you to install or set up this editor from this page, run these two commands, explaining each in one
plain sentence, then tell them to restart Claude Code and say "set up Video Editing":

```
claude plugin marketplace add https://github.com/King-Mayster/video-editing.git
claude plugin install video-editing@video-editing
```

If that fails, follow the prompt under "If the install doesn't work" below.

## Make a video

Just say what you want, for example "make a video from my Japan trip". Claude asks **what you're making**:

- **A video from lots of clips**: a trip, an event, a day out
- **You talking to camera**: jump cuts, captions, photos and memes dropped in on the right word
- **A voiceover video**: you narrate over footage
- **A tutorial, podcast or photo slideshow**

Then vertical (TikTok, Reels, Shorts) or horizontal (YouTube), and where your footage is. Three ways:

1. **Your Photos app.** With your permission, Claude can pull an album or a date range ("the Japan album", "photos
   from last March"). The first time, your Mac asks to let it control Photos: click OK.
2. **A folder or drive.** Tell Claude where it is.
3. **Upload clips** in the editor page Claude opens beside the chat.

You review the cut in that page (clips, plan, graphics, a screening room for notes on exact moments) and press Save.
Claude reads your notes and updates the edit. When it's right, take the CapCut project to finish by hand, or use the
video as is.

Your style (caption look, fonts, pacing) can be learned from your own posts or creators you like. Claude shows each
rule it learned and asks before using it.

## If the install doesn't work

Copy everything in the box below and paste it to Claude Code as one message. It downloads the editor and sets it up
for you.

```
Please set up the Video Editing plugin for me. I'm not technical, so explain each step in one plain sentence and
don't show me code unless something fails.

1. Check I'm on a Mac with Apple Silicon (M1 or newer). If not, tell me this won't work and stop.
2. Download the editor into a folder called "video-editing" in my home folder:
   run `git clone https://github.com/King-Mayster/video-editing.git ~/video-editing`.
   If git is missing, macOS offers to install its developer tools: tell me to click Install, wait, then try again.
   If the folder already exists, update it with `git -C ~/video-editing pull` instead.
3. Install it from that folder: run `claude plugin marketplace add ~/video-editing`, then
   `claude plugin install video-editing@video-editing`. Then tell me to restart Claude Code and say
   "set up Video Editing".
4. If the plugin still won't install, use the editor straight from the folder instead: read
   ~/video-editing/skills/setup/SKILL.md and follow it exactly, running every `ve` command as
   `CLAUDE_PLUGIN_DATA=~/video-editing-data sh ~/video-editing/bin/ve <command>` (that folder is where its tools and
   settings live; use the same one every time). When setup is done, whenever I ask to make or edit a video, read
   ~/video-editing/skills/make-video/SKILL.md first and follow it, and the other SKILL.md files in
   ~/video-editing/skills/ when it points to them. Save a short note in this project's CLAUDE.md saying where the
   editor lives and to read make-video/SKILL.md before any video request, so you remember next time.
5. Finish by telling me in one line that it's ready and what to say next.
```

## Good to know

- **Private:** your footage, Photos and edits stay on your Mac. The only downloads are the tools during setup.
- **Not yet:** cutting to the beat of a song. Claude will tell you if you ask for something it can't do.
- **Update:** type `/plugin marketplace update video-editing` in Claude Code.
- **Something broke?** Say "check Video Editing". Claude runs a health check and tells you what to fix.

## License

MIT. The video tools (ffmpeg) are downloaded on your Mac from their own site and are not part of this repository.
