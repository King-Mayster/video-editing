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

The free-text "Other" covers anything else.

## Route by the answer

Follow the named section of the `vlog-edit` skill, starting from its ingest step:

| Answer | Follow in `vlog-edit` |
|---|---|
| Lots of clips | "Run order" (the multi-clip vlog route) |
| Me talking to camera | "Talk route (9:16 talking head + noun-timed inserts ...)" |
| A voiceover video | "Short mode (9:16, voiceover-led)" |

For "Other", match it to the closest of the three and say which you picked and why. If it does not fit any, say so.

## What is not supported yet

Say it in one plain sentence, then offer the closest route. Never pretend.

- Tutorial or screen recording: "I can't edit screen recordings well yet; the closest is a voiceover video, where you narrate over footage."
- Podcast or interview with several people: "I can't handle videos with several speakers yet; I can cut one person talking to camera."
- Photo-only slideshow: "I can't make slideshows from photos alone yet; the closest is a voiceover video using your photos as footage."
- Music-led or beat-synced edit: "I can't cut to the beat of a song yet; the closest is a video from lots of clips."

## Then the format

Once the route is chosen and before assembling, ask the vertical or YouTube question exactly as defined in the
`vlog-edit` section "Format: vertical or YouTube". Do not restate or change its logic.

Then ask for the folder of clips, and carry on in `vlog-edit`.
