# Round 3 / 01B — Diagnose live calls before tuning for speed

Base: main 7f1579a plus briefs 01–03 of this round. Temporary profile, made-up microphone sound
(silence, one second of a tone, silence), the test's own local server, no paid service.

## What the review saw, and what happens here

In the review (Linux container, Xvfb, its own Chromium) the page that listens for the name never
showed its first transcript and said "Jarvis can't take a live call now."; the ordinary live call test
printed a failure and then ran past 80 seconds. Neither said why.

On this PC both pass, alone, together, and five times in a row each:

| | Runs | Passed | Seconds per run |
|---|---|---|---|
| `tests/test_live_call.py::test_the_page_calls_talks_calls_back_and_hangs_up` | 6 | 6 | 18–21 |
| `tests/test_phone_listens.py::test_the_page_listens_until_it_is_switched_off` | 6 | 6 | 20–37 |

Environment: Windows 11 (10.0.26300), Python 3.13.5, Playwright 1.66.0 driving Microsoft Edge (the
bundled Chromium isn't installed here, so `tests/desktop_page.py` `chromium()` takes Edge), aiortc
1.18.0, pipecat-ai 1.18.0. The GitHub workflow runs Python 3.13 on Ubuntu with Playwright's own
Chromium under Xvfb, and its fast suite passed on the reviewed commit.

**So the failure is not reproduced, and no production fault is shown.** The difference that remains is
the review's container (its Chromium build and its network: a container without a usable local UDP
path can't join the two ends, which gives exactly "no live line" after the PC's answer). That is a
guess until the trace below is read there.

## The first missing step can now be read

Opt-in, off by default (`localStorage "jarvis-trace" = "1"`, `lineSteps` in
`plugins/companion/web/live.js`): each try's steps with the ms since that try began, in
`window.lineTrace`. Only step names and the kind of the PC's answer (2xx, 4xx, 5xx, none): no
offer, no address, no ticket, no sound, no words. Removing `lineSteps` and its calls removes it.

Medians over five traced runs each (first try of the call; made-up sound, so the times of "hearing"
and later only show the order):

| Step | Ordinary call | Listening for the name |
|---|---|---|
| microphone ready | 202 ms | 252 ms |
| offer made | 207 | 259 |
| addresses gathered (never "time was up": the 2,000 ms limit was not reached) | 349 | 386 |
| the PC answered 2xx | 365 | 404 |
| the PC's sound is joined / answer taken | 369 | 408 |
| joined (limit 12,000 ms) | 556 | 637 |
| messages open | 563 | 651 |
| first state from the PC | ~3,000–3,500 | ~3,000 |
| state hearing → thinking → heard | 4,121 → 5,417 → 5,423 | 4,923 → 5,337 → 5,340 |

A run that fails now says where: after "offer made" without "the PC answered …" the offer never came
back; "the PC answered 5xx" is the PC's own no (also the designed outage of the second offer in the
name test, try 2); "answer taken" without "joined" within 12 s is the network between the two ends,
not the server. General chat working proves none of these.

The three limits in `live.js` (gather 2,000, join 12,000, shaky 4,000 ms) were measured, not changed:
here gathering takes about 0.14 s and joining about 0.19 s, so nothing suggests tuning them.

## What was fixed (shown by a test, not guessed)

- **A hung offer.** `openLine` now takes the call's abort signal: a call that ends while the PC never
  answers the offer stops at once and closes its connection, instead of waiting the request's 45 s.
  (`tests/test_live_line_steps.py`: the offer is aborted, every connection is closed, nothing was
  sent as a voice message.)
- **Tests that never end.** A failed check in the middle of a live call left the PC's call task
  running and the browser open. `use()` closes the browser in `finally`; both live tests end through
  `all_hung_up` (every call hangs up, 10 s for the tasks, then they are cancelled and the test says
  so). Proof: a temporary test that fails on purpose with a call on exits with the assertion after
  14 s (not kept in the suite).
- Denial and outage stay apart: private chat (403) ends the call with the PC's sentence and never
  takes turns; listening for the name never becomes voice messages (asserted in the name test and in
  `takeTurns` itself); an ordinary call may take turns after a 5xx or no answer, and says "Taking
  turns" — a fallback is not counted as a live call (the live test asserts `call.mode == "live"`).

## Acceptance

- Five ordinary and five by-name cycles in a row: 10 of 10. One transcript per question, sound
  arriving on the phone for ordinary calls (`totalAudioEnergy > 0.001`), a call back after one
  controlled loss, Stop surviving a reload, and no call task left (asserted by the tests themselves).
- A real Android phone: **not available here, not run** (see brief 02's list).
- Expired pairing, a service that is starting and a stalled message channel were not separately
  simulated; the name test's second offer covers "service starting" as a 503.

Owner of the follow-up: whoever next has the Linux review container — run the name test there with
the trace on and read the last step of try 1.
