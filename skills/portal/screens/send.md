# Send screen

Read only. Shows the CapCut draft and the MP4 from `out/exports.json`, or the newest `out/*.mp4` when that file is absent.
The MP4's shape, length and size come from the file (ffprobe). The FCPXML card reads "Coming later". Open with `#send`.

1. One line: "Take N is final. How do you want it?"
2. Gate: AskUserQuestion, header "Send", question "How do you want it?". Options: "CapCut draft (my pick)" and "Ready to post
   video". Make what they pick, then reload the page so the card shows it.
   Right before the card, run `ve gate <job> open send "How do you want it?"`.
   Once the creator answers, whichever option, run `ve gate <job> close`.
3. `out/exports.json` (written by the export step, never by the page):
   `{"exports": [{"kind": "capcut", "name", "take", "checks": {"passed", "failed"}}, {"kind": "mp4", "file": "out/<name>.mp4", "take"}]}`.
   `checks` is the `verify_draft` result: the CapCut card says ready only when `failed` is 0 and `passed` > 0, otherwise
   "Didn't pass its check". A `file` outside the job is ignored.
   Step chip: Done once a verified CapCut draft or an MP4 entry exists.
