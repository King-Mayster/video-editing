---
name: make-video
description: Front door for making any video. Use whenever the creator wants to make, edit, cut or finish a video, for example "make a video", "edit my clips", "cut this footage", "turn this into a TikTok", "make a Reel or a YouTube video", "edit my vlog". Asks what they are making, then follows the right route in vlog-edit.
---

# Make a video

The creator is not technical. Plain words, one question at a time. If Video Editing is not set up yet, follow the
`setup` skill first.

## First question

Always start here, even if the request sounds obvious. Ask with AskUserQuestion, header "Making", question
"What are you making?", options:

- "A video from lots of clips (trip, event, day out)"
- "Me talking to camera"
- "A voiceover video (I narrate over footage)"
- "A tutorial, podcast or photo slideshow"

The free-text "Other" covers anything else.

## Route by the answer

Follow the named section of the `vlog-edit` skill, starting from its ingest step:

| Answer | Follow in `vlog-edit` |
|---|---|
| Lots of clips | "Run order" (the multi-clip vlog route) |
| Me talking to camera | "Talk route (9:16 talking head + noun-timed inserts ...)" |
| A voiceover video | "Short mode (9:16, voiceover-led)" |
| Tutorial, podcast or photo slideshow | ask which of the three, then the matching line below |

- Tutorial (walking someone through something): "Talk route" if they are on camera; "Short mode" if they narrate over
  footage or a screen recording.
- Podcast or interview: "Talk route". Say it honestly in one sentence: "I follow one main speaker's words for the cuts
  and captions."
- Photo slideshow with text on it: the photos become short clips (see "Footage from Photos, and photos as clips" in
  `vlog-edit`), then "Short mode" if they have a voiceover, otherwise "Run order". Text on screen uses the existing
  graphics and captions.
- Music-led or beat-synced edit: "I can't cut to the beat of a song yet; the closest is a video from lots of clips."

For "Other", match it to the closest route and say which you picked and why. If it does not fit any, say so.

## Then the format

Once the route is chosen and before assembling, ask the vertical or YouTube question exactly as defined in the
`vlog-edit` section "Format: vertical or YouTube". Do not restate or change its logic.

## Then the footage

Tell the creator, in plain words, that there are three ways to get footage to me:

1. "I can look in your Photos app, with your permission. Tell me the album, or roughly when or where, for example 'the
   Japan album' or 'photos from last March'. I find things by album name and dates, not by what is in the picture."
   The first time, the Mac asks "Terminal wants to control Photos": tell them to click OK. Use `ve run photos.sh` as
   described in `vlog-edit` ("Footage from Photos, and photos as clips"); turn a rough "last March" into exact dates
   and confirm them with the creator before exporting.
2. "Point me at a folder or a drive." Run `ve pick-folder` and use that folder.
3. "Upload video clips": open the portal (follow the `portal` skill: `ve portal <job folder>`, screen `#video`) and have
   them drop clips into Raw footage. That pocket takes MOV, MP4 and M4V only, so photos come by way 1 or 2.

Photos from any of these become clips with `ve run stills.py` (see `vlog-edit`), then carry on in `vlog-edit`.
