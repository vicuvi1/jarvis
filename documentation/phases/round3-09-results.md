# Round 3 / 09 — Repeated friction becomes a result that can be checked

Built on main `7f1579a` plus briefs 07 and 10, in the worktree `round-3`. Local watcher only: no model
call, no patching, no cloud, no telemetry. All numbers below come from invented turns in temporary
databases.

## Part 1: issues in the Growth room

- **An issue is a code at a source.** Codes: `plugins/growth/issues.py` `CODES` (slow, misheard,
  wrong_voice, cut_off, not_understood, error, no_answer, action_failed, kept_talking, could_not,
  corrected, repeated, setup, shortcut). Sources: `SOURCES` (a live call, taking turns, a voice message,
  typing on the phone, the phone, the talk key, saying "Jarvis", typing at the PC). The words on the
  screen are made from these in one place (`issues.sentence`, `ideas.SUGGEST`, `ideas.TITLES`).
- **A decision is saved under the names, not the words.** The key is `issues.stable_key(code, source,
  detail)`. Keys saved before today were a hash of the category and the title of that time;
  `ideas.old_key` still makes them from wording frozen in `OLD_SUGGEST` / `OLD_TITLES`, so an old "Never"
  or "Later" hides its group whatever the group is called now. A key nobody can match any more stays in
  the table untouched.
- **The room leads with one finding**: "Taking turns was slow on 4 of 60 replies.", then what to do
  ("Measure where slow replies lose time" when the step is unknown), then the period, the build, the week
  before as "12 of 60 (20%)", how it is known ("timed by Jarvis: 3, reported by you: 3"), the step that
  took longest or "Where the time goes was not measured", and how many replies have no measured time.
  Buttons: Inspect, Remind me next week, Never suggest. The other issues follow with the same three in
  their menu. Sentences and the builds to compare are closed until Inspect.
- **Nothing is copied.** Growth's store holds keys, tags, routes, builds and turn ids. A test puts a
  marker word in every turn and looks for it in Growth's tables.

## Part 2: feedback from the phone (off until switched on)

Switch: Growth room → "Feedback from your phone". Off by default; switching it off forgets what was kept.

Flow: a phone answer completes → the phone app plugin remembers which way it went and tells Growth
(`phone_feedback`, `do: "answered"`). On the phone, "⋯" under that answer asks `POST /api/feedback/open`
for a reference, shows four choices in a row under the answer (no window), and `POST /api/feedback` adds
or takes back one tag. "Noted: Too slow. Undo" follows.

### Fields

| From the phone | Accepted |
| --- | --- |
| `request_id` (open) | only this phone's own answer that completed since Jarvis started |
| `ref` | the random reference from open: 30 minutes, this phone only, gone at restart |
| `tag` | `too_slow`, `misheard`, `wrong_voice`, `cut_off` |
| `undo` | `true` takes that one tag back |

Anything else in the request is ignored. Worked out on the PC, never taken from the phone: the device,
the route (`phone_live`, `phone_turns`, `phone_note`, `phone_chat`), the build, the turn in the talk log.

| Kept in Growth's store | |
| --- | --- |
| `answers` | a hash of device + request id, time, device id, route, build, turn id |
| `feedback` | that hash, the tag, time, device id |

Refused: no or revoked pairing (401), private chat (403), an unknown tag (400), a reference that is old,
unknown or another phone's (410), more than 10 taps a minute (429), Growth off, collection off, or a
turn whose words are not kept (409, and "off" with the reason at open). A phone can read only what its
own answer is tagged with. The routes reach no setting, no worker, no spending and no approval.

### How long it lives

A row lives exactly as long as its turn in the talk log keeps its words. It goes when: the turn is
deleted, "Delete talk log text…" runs, the turn is older than 90 days, the phone is unpaired or locked
out (its rows only), every phone is unpaired, or the switch goes off. History off or private chat:
nothing is taken in the first place. Checked with every Growth check (`issues.tidy`), so also while the
room is open.

### One answer, one affected turn

An answer that Jarvis marked "Slow" and the user tagged "Too slow" is one affected turn with both kinds
of evidence: 10 replies, 3 marked, 3 tagged, 2 of them both → "slow on 4 of 10", `noticed 3`,
`reported 3`. Undo removes the tag only.

## Before and after

Inspect → "Did a change help? Compare [build] with [build]" saves the two builds for that issue
(`plugins/growth/compare.py`). Each side: affected of eligible, p50/p90 of the useful answer where this
PC measured it (never for a phone answer), not timed, errors.

| Example | Shown |
| --- | --- |
| 6 of 24 on the old build, 3 of 8 on the new | "Collecting evidence: 24 and 8 replies so far, 30 are needed on each build." The card says 3 of 8 with "The week before: 6 of 24 (25%)". |
| 12 of 60, then 4 of 60 | "12 of 60 (20%) before, 4 of 60 (7%) after. This is what was measured, not why." |
| one side from before "Slow" meant the useful answer | "Cannot compare: the two builds were measured in different ways." |
| 30 timed against 30 untimed (a slow issue) | "Cannot compare: one build has far more answers without a measured time." |
| the issue was dismissed | "You chose not to be reminded of this. That is not counted as solved." |

## Tests

- `tests/test_growth_issues.py` (10, one in Chromium for the desktop room): old and new wording, Later
  comes back once, off/private/Growth off/hidden history/B for A, forgetting, one affected turn, sources
  kept apart, 6/24 → 3/8, 12/60 → 4/60, unequal timing, the room.
- `tests/test_phone_feedback.py` (5; the last one drives the phone page in Chromium and was **not run**
  here): duplicates, undo, B with A's reference, malformed input, old reference, rate cap, private during
  submit, no history, unpair, Growth absent.
- Added to `tests/test_growth.py`, `tests/test_hub_devices.py`, `tests/test_retention.py`: one test each.

## Not done / to know

- The turn of a phone answer is found by time (the newest phone turn between question and answer): the
  talk log has no request id. Two phones answered in the same few seconds can miss their turn; then
  feedback is refused for that answer, never given to the wrong one.
- An answer shown after the page reconnected (drawn from history) has no "⋯".
- Phone timing from brief 04 is in memory and has no turn, so "timed by Jarvis" for phone sources means
  the talk log's own Slow mark, and the comparison shows no p50/p90 for the phone.
- Screenshot: `round3-09/growth-room.png` (desktop). No phone screenshot was taken.
