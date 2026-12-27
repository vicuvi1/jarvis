# Round 4 / 03 — Review the code and the real interface

Base: main 5e30f83 (0.10.0), with briefs 01 and 02 of this round being built beside it. Everything ran
on invented data: fixture checkouts, a stand-in for the app behind the window, a phone page whose every
request is answered by the test. No model was asked, nothing went to a PC or the internet, and the
user's desktop was never looked at.

## What there is

| File | What it does |
|---|---|
| `plugins/growth/findings.py` | One finding = one dict: `rule`, `component`, `build`, `kind` (code, ui, design, conversation), `where`, `observed`, `consequence`, `confidence` (verified, needs_verification, opinion), `proposal`, `test`, `fingerprint`, `evidence`. `make`, `fingerprint(rule, component, scenario)`, `problems` (refuses a place on this PC, a verified finding without what was run, a design idea that isn't an opinion) |
| `plugins/growth/code_review.py` | `review(scope)`: a read-only index of a checkout and five rules over it |
| `plugins/growth/ui_review.py` | `journeys(run, build, area)` and `review(scope)`: four walks through the real pages. No browser in this file |
| `scripts/review_journeys.py` | Opens the pages (Playwright, a development package) and prints the walks' result as JSON |
| `tests/fixtures/review/` | `before/` and `after/`: the defects of 7f1579a as tiny checkouts and the same places put right; three things to put into a page to show a walk notices them |

## Reading the source

- Python through `ast`, scripts and markup as text. Nothing of the checkout is imported or run (a
  file that would write when run is read and nothing is written: test).
- Read: `core`, `brain`, `voice`, `ui`, `plugins`, `tests`, `scripts`; `.py`, `.js`, `.html`, `.json`.
  Never: build products, `data`, `logs`, fixtures, anything named like a key (`.env`, secret,
  credential, token, keystore), files over 600 kB, links that lead out of the checkout. At most 5,000
  files; `stop()` and the deadline are asked per file and per rule.
- Kept per file: names and places (symbols, imports, routes, handlers, ids, a plugin's permissions and
  settings), never text. Reused by content and analyzer version; a moved file keeps its facts; a deleted
  one leaves the cache. A rule runs again only when one of the files it reads changed.
- On this PC: this checkout (614 files) 2.2 s the first time, 0.3 s after.

| Rule | Area | It looks for |
|---|---|---|
| `settings.search.misses_action` | setup | a button in Settings that opens a form, which the settings search doesn't list |
| `providers.remove.changes_destination` | setup | `remove()` setting the roles of a removed service to Claude without being told what takes over |
| `calls.callback.without_owner` | phone calls | an `async` function of the call that changes the call after an `await` and never asks whose call it is |
| `timing.first_sound_as_answer` | voice | Growth's week or the Slow mark going by the first sound while Speed has the useful answer |
| `models.capability.not_declared` | growth | a Growth job that sends pictures while a saved service has nothing that says what its model takes |

All of them say `needs_verification`: the source can't show what happens at run time. None says
"rewrite", and none goes by a file's size; each names the smallest change and the test for it.

**Example A (removing a service).** `removal_resets_roles(folder)` runs the project's own `remove()`
with a throwaway settings database and a pretend keyring: on the 7f1579a shape both roles are Claude
afterwards → the finding becomes `verified` and says what was run; its consequence is worded as a
change of destination on later use, "No request was observed". On this branch `remove()` no longer does
that (brief 01): the rule is silent and the check returns "not any more". This check swaps the keyring
class for a moment, so it is for a build or a test (`scope["confirm"]` = an empty folder), never for the
running app.

**Example B (the wait).** One invented turn (end of speech 260 ms before, acknowledgement written at
550 ms, answer at 6,200 ms) in a throwaway database: the useful wait is 6,460 ms and 810 ms is only the
first sound. `week_shows_first_sound(folder)` asks the running `report.week` whether 6,460 is in it. On
the 7f1579a shape it isn't → one `verified` finding with zero real turns. On this branch it is → even
with the old-looking fixture source the advice is dropped. Both ways are tests.

## Walking the screens

`journeys(run, …)` walks each journey at its sizes, the first size also with reduced motion; one cause
seen at two sizes is one finding with both in its evidence. What it reports was tried: a key, a click
that would land (`reachable`), a count of Tab presses, the element that really lies at the focus.
A walk that meets a page built differently says "not finished" and claims nothing.

| Journey | Sizes | What it tries |
|---|---|---|
| `journey.find_openrouter` | 800×720, 1440×900 | search "OpenRouter", "add a provider", "API key" with the form closed; Enter opens the form with OpenRouter chosen and Model focused, the focus visible; Tab reaches Save and a click lands; saving without a model says why, where it can be seen; no sideways scroll, every control named |
| `journey.growth_after_a_week` | 800×720, 1440×900 | written for the new room (ids below); until then "not walked, it needs the new room" |
| `journey.dropped_call` | 320×568, 390×844 | a pretend live line drops and comes back: "Reconnecting" then "Live"; "Microphone on" follows the pretend track; to the chat and back with the bar; 200 % text and a long Romanian answer: End call on the screen and a tap lands; after End call no track is live |
| `journey.voice_and_microphone` | 800×720, 1440×900 | favourite microphone unplugged: "Preferred" and "Using now" say both and why; a dead microphone's check gives the result, a next step and "Pick another microphone"; the page's sentence about where spoken words go equals the one worked out from the invented settings ("local voice only") |

Not driven yet: assigning the fake account only to Growth (the selector comes with brief 01's
component), offline states of the window, and keyboard-only on the phone page.

**Design ideas** are `kind: "design"`, `confidence: "opinion"`, never a defect. The one so far:
`growth.models.far_from_status`: from Growth, connecting a model takes five selections (counted on the
walk); proposed "Models & API keys" next to Growth's model status, two selections; to be compared by
selections and Tab presses before and after. It says that nothing was measured for the proposal. It goes
away when the page has `#growth-models-keys`.

### The room's ids the Growth journey expects

`#growth-review-now`, `#growth-pause`, `#growth-status`, `#growth-last-scan` (when it last reviewed),
`.growth-card` with `[data-act="evidence"]`, `[data-act="copy"]`, `[data-act="later"]`,
`[data-act="never"]` and `.growth-evidence` inside it, `#growth-undo`, `#growth-empty` (what was
checked when nothing was found), `#growth-said` (says "Copied…"), `#growth-models-keys`. Sample data
for the room: `Run(growth_answers={...})`, handed to the page as the stand-in bridge's answers.

## Red and green

| | Red | Green |
|---|---|---|
| Code | `tests/fixtures/review/before`: all five rules fire, with their places | `after`: nothing; this checkout: A and B silent |
| UI | the phone page with `call_end_pushed_off.css`: `phone.call.end_unreachable`, verified at both sizes | the page as it is: nothing |
| UI | the window with `search_results_hidden.js`: `settings.search.misses_action`, verified | the page as it is: nothing (and the look at the source agrees) |
| UI | the stand-in room without Undo: one `growth.room.step_fails` | the stand-in room: none |

## What the sources say about this checkout now

- Walks: no failure. One design idea (above).
- Source: `calls.callback.without_owner` at `wakeCall` (after `await call.context?.resume()` it goes on
  without asking whose call it is: a possible mismatch, needs verification), and
  `models.capability.not_declared` for the job "Review Jarvis's screens", new in this round: it may send
  a picture and a saved service says nothing about pictures (brief 04's capability fields answer it).
- On a copy of 7f1579a the source rules find: the provider form, `remove()`, four call functions
  (`openCallSocket`, `stayOn`, `wakeCall`, `sendCallSentence`) and the timing definition.

## For the queue and the manifest

Both sources keep the contract: `review(scope) -> {"findings", "checked": [{"check", "what", "reused"}],
"evidence"}`. Two optional keys in the scope: `confirm` (an empty folder: try examples A and B; evidence
becomes "build") and, for `ui_review`, `run` (walk now) or `journeys` (the JSON of
`python scripts/review_journeys.py`, as a dict: handed on as the build's evidence, invalid findings
dropped). Without either, `ui_review.review` says "not walked: this app has no browser to drive".

## Tests

`tests/test_growth_code_review.py` (9) and `tests/test_growth_ui_review.py` (8): 17 passed, about a
minute. Ruff is clean on the new files.

## Left open

- The rules are five; the index also keeps routes, handlers and tests per file, which no rule uses yet
  (a "route without a test" rule was left out: it would mostly be noise).
- "Dependencies" are the files a rule names; an import that changes behaviour two files away is not followed.
- The phone walk needs a browser with an audio context (no microphone is used); real devices are unverified.
