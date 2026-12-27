# Round 4 — owner report (0.11.0)

Candidate: 0.10.0 (`5e30f83`) + round 4 briefs 01–05. Everything was built and tested with made-up
accounts, a pretend keyring, pretend money and temporary profiles. **No real request to any AI service
was made and nothing was spent.** No phone and no second PC were used.

## What now happens by itself

Nothing, until you switch it on. In Growth: **Review Jarvis automatically**. After that:

- one quick look at once, one a week (Sunday 10:00), one after each update, and one area a day while the
  PC is idle (setup, phone calls, voice, Growth, the rest);
- on this PC only, suggestions only, no spending, no microphone, no made-up chat turns;
- it waits for speech, calls, dictation, private chat, quiet hours, heavy work and low battery; a review
  that is interrupted keeps nothing;
- weeks missed while the PC was off are caught up once, not seven times. A local app can't look at
  anything while the PC is off, and Jarvis doesn't pretend otherwise;
- an installed Jarvis has no source to read: it shows what was checked when that version was built
  ("Build evidence only"). With a source folder you choose, it reads that folder (read-only, an allowlist)
  and says whether it is the running version or another one.

## Where to connect a model

Settings → **Models & API keys**, or the button of the same name in Growth (the same place). Search in
Settings finds "OpenRouter", "API key", "provider", "LLM", "Ollama" and each service by name; Enter opens
its form with the keyboard in Model. One account (one key) can back several exact models; a key is typed
once, kept in Windows' keyring and never shown again. The old "Keys" tab is now "Keyboard shortcuts".

Removing a model that is in use first shows what it does and asks what should take its place (Claude,
another model, or pause). Before, chat and background jobs silently went back to Claude.

## What would be sent, and the most it could cost

By default: nothing, to nobody, $0.

A model reviews Jarvis only when **both** are true: you chose it for "Review Jarvis's code" or "Review
Jarvis's screens", and you switched on what may be sent, after the room showed you where it goes and a
sample of the request:

| Switch | Sends |
|---|---|
| Local only | nothing leaves the PC |
| Send summaries only | findings of the local checks (rule, place, what was seen), no source |
| Allow selected source excerpts | short pieces of the allowed source files named by those findings |
| Allow synthetic screen images | a made-up screen picture (the switch exists; the app hands over no picture yet) |

Never: keys, settings, your messages, your screens, files outside the allowlist. The model gets no tools
and can't fetch or run anything; its answer is checked against a fixed shape and the evidence it was
given, and shown as plain text labelled "Suggested by a model · not run".

Money: a paid review needs the service's own listed price (fetched only when you click, a week old at
most), is held against Growth's daily and monthly limits and its own per-review maximum before the
request, covers the request and its single retry, and is settled once. An unknown or disagreeing price
blocks it. "Free" needs a listed zero and never falls on to a paid model. Growth's limits are the ones in
the room (today $1.00 a day and $10.00 a month unless you changed them); the product's daily limit also
applies.

## How to stop it

- **Pause** in the Growth room: no more reviews by themselves. **Stop this review** while one runs.
- The Growth switch (or "Stop growing"): everything of Growth stops; your choices stay.
- "Local only" in Models and spending: no model is asked.
- Private chat pauses all of it at once.

## What Jarvis's own review says about this build

- The walk through the real screens (search for OpenRouter, the Growth room, a dropped call on a narrow
  phone, microphone and voice route): **0 findings**.
- The code checks: **1 finding, needs verification** — `models.capability.not_declared`: the job that
  reviews screens would send pictures, and a saved service doesn't record whether its model takes them.
  (The model list from OpenRouter does record it; a typed model doesn't.)
- One finding the checks made was real and is fixed in this version: `wakeCall` on the phone page did
  not ask whose call it was after waiting.

## Tests

- Lint (`python -m ruff check .`): clean.
- The whole offline suite (`python -m pytest -q -p no:cacheprovider -m "not needs_models and not needs_hardware and not network"`)
  on Windows 11, Python 3.13.5: **3,992 passed, 1 failed, 1 deselected, 0 skipped** in 49 minutes. The one failure was a new
  settings test that lacked a table the reviewers added afterwards; with the table it passes. Unresolved failures: 0.
- Routing exam unchanged from round 3 (the router was not touched).
- Android: no change since 0.10.0, so the app that goes along is still `Jarvis-0.10.0.apk`.

## What is not verified, and other limits

- No real provider request, so no real OpenRouter key, list refresh, price or error was seen; the list's
  fields were read from the public documentation and a saved sample.
- Picture review: no picture is sent yet; whether a typed model takes pictures is unknown to Jarvis.
- Speech services' keys (Deepgram, OpenAI speech, Cartesia) are listed truthfully as coming from Windows'
  variables but can't be replaced or tested from the new place.
- A separate CI report as evidence while the desktop is closed is not built.
- The Workshop (changing code by itself) is still not on main; "Copy for Fable" hands a brief to a person.
- An installed app's coverage depends on the manifest packed at build time; the release build makes it
  from the code checks only (the screen walk needs a browser the build machine doesn't start).
- Real phone, real microphones and the real speed of answers: as open as after round 3.

## Going back

Each part can be removed alone: the room's review section, the reviewers, the queue. Saved services and
keys, Later/Never decisions, the review history and the cost history live in their own tables and stay.
