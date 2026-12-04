# Your videos (home)

Top-bar link, open with `#videos`. One card per video folder in the videos folder (`projects/` in the data folder), in four lanes the
server computes from files, first match wins:

| Lane | When |
|---|---|
| In progress | a step is running (a live progress file under `log/runs/`) |
| Waiting for your OK | Claude has a question card open (`edit/gate.json`, written only by `ve gate`) |
| Done | Send's own Done rule: a verified CapCut draft or an MP4 in `out/exports.json` |
| Your turn | everything else |

Cards are status only. Only the open video's card has an Open link (to `#video`). Any other card tells the creator to say "open
<name>" in the chat: to switch, run `ve portal <that job folder>` and open the new link with `#video`. The card image is the
video's own frame (`log/portal/home.jpg`, made from a clip frame, a graphic still, a contact sheet or one proxy frame). The page
writes nothing.

When the creator asks what's going on with their videos, run `ve portal` (no folder, or the open job) and open the link with
`#videos`. Your stuff (`#stuff`) is the taste half. This is the videos half. They never mix.

Gates: every step's gate card is wrapped in `ve gate <job> open <screen> "<question>"` right before the card and
`ve gate <job> close` once the creator answers, whichever option they pick (each screen doc names its screen and question).
`ve portal <job>` clears that job's gate when it starts, because a restarted portal is a new session. A card that has said
"Asked 3 days ago" for a while means a chat ended mid-question. Opening that video clears it.
No gate card of its own: the home is not a step.
