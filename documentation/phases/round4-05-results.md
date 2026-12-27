# Round 4 / 05 — A Growth room I can check in one minute

Base: 0.10.0 (`5e30f83`) plus briefs 01–04 of this round. Everything ran with made-up data in temporary
profiles; no provider was asked and nothing was spent. No real device or remote check was part of it.

## The room, top to bottom

| | What it shows | Where it comes from |
|---|---|---|
| Header | Growth · **Review now** · **Pause** (Stop this review while one runs, Resume when reviews are off) · the On/Off switch | `#growth-review-now`, `#growth-pause` |
| Status | One line: "Reviews are off", "Review scheduled", "Reviewing now", "Waiting for a quiet moment", "Waiting for the PC", "Paused in Private", "N new issues", "No new issues" | `reviews.status`, worked out on the PC |
| Last review | When the last review **finished** (never when the page was opened), its build, how many checks, the next one | `#growth-last-scan` |
| Coverage | "Checked against the source of the running build", "Source version differs", "Build evidence only", "Limited coverage: …" | `manifest.coverage` |
| Models | "Local checks active · Connect a reviewer · $0 spent this month" and **Models & API keys** (opens the same place as Settings) | `#growth-models-keys` → `openModels()` |
| Filters | All · Interface · Code · Voice · Phone | `ranking.places` |
| Body | Up to three recommendations; more folded under "More suggestions"; opinions folded apart under "Ideas to consider: opinions, not defects" | `ranking.top` |
| Footer | What was checked and when (and what would be reused), then the existing ideas from conversations, the weekly report, spending and limits, before/after, phone feedback, models and spending | unchanged parts |

A missing key never empties the room: local checks need no key and no model. With reviews off the room
offers one switch, "Review Jarvis automatically", and says what it will and won't do.

## A card

Title (the proposal's first sentence) · a label that says how sure it is ("Verified interface issue",
"Needs verification · Code", "Design opportunity") · what was seen and why it matters · the change · how
to tell it worked · **Show evidence** (where, rule id, build, whether it was checked on this PC or when
the version was built) · **Copy for Fable** · **Later** · **Never** · **Already fixed** (asks for a
recheck; nothing is believed fixed because somebody said so or because a card was dismissed).

Later and Never can be taken back at once (**Undo**). They are saved under the finding's fingerprint
(rule + component + scenario), so rewording a card doesn't bring it back.

## What comes first (`plugins/growth/ranking.py`)

What was measured or run before what a rule only read; new before seen; one cause once; then spread over
interface, code, voice and phone before a second of any. A counted group from the talk log can be one of
the three (it points to its place in the list below). A design idea and a saved wish are opinions: never
among the three, never counted in "N new issues".

## Copy for Fable (`plugins/growth/handoff.py`)

Plain text: build, title, kind and how sure, rule, part, where, what was seen, why it matters, the change,
"Done when", evidence, the smallest scope, how to go back. The room shows the text before it is on the
clipboard. Anything shaped like a key or a path of this PC is left out; no words of the user, no whole
files, no pictures. It goes to this PC's clipboard and nowhere else, and copying it changes no code.

## Proof (`tests/test_growth_final_proof.py`, `tests/test_growth_room.py`, `tests/test_growth_ranking.py`, `tests/test_growth_handoff.py`)

1. A fresh profile, no provider, no conversation rows: the first review finds the seeded code issues (the
   real code checks reading a small made-up checkout, `tests/fixtures/review/before`) and a seeded interface
   issue; 0 turns, 0 history rows, 0 usage rows. With the defects put right (`after`) and a recheck: "No new
   issues", and the room lists what was checked. These are fixtures, not findings about Jarvis.
2. Nine days without use, then five looks: one catch-up, everything reused, nothing spent, no chat turn.
   A changed source then gets its own review.
3. Speech in the middle: the run is "interrupted" and none of its findings are kept. Private chat: the room
   answers only `{"private": true}`. Stop and Growth off: nothing runs, nothing is spent, and the owner's
   choices are still there when Growth is switched on again.
4. The room in a real browser at 800×720 and 1440×900: cards, evidence, filters, the brief and its copy,
   Later and Undo, Review now and Pause, no sideways scroll; the empty and the off state.
5. Jarvis's own walk of this room (`python scripts/review_journeys.py --area growth`): 0 findings.

Pictures: `round4-05/` (found at both sizes, the brief, reviews off, no new issues).

## Going back

The room's new part is one section of `ui/web/index.html` and the review functions in `ui/web/growth.js`;
removing them leaves the older room. Saved services, decisions (Later/Never), the review history and the
cost history are in their own tables and are not touched by that.
