# Jarvis 0.12.2 → next run: results

Seven tickets, one commit each (ticket 06 has two), on the branch `viccc/clever-noether-gsv4rk`, starting from
`ae25f0f`. Everything below was run on Linux in a disposable container with temporary profiles and made-up
data. No Windows PC, no phone, no live provider, no paid request, no release.

Reproduction scripts and their outputs before and after: `documentation/phases/next-run-proofs/`.

| Ticket | Commit subject | New or changed tests |
| --- | --- | --- |
| 01 | Offer "make it instant" only for the answer Claude really gave, and publish releases only after their tests | `tests/test_instant_offer.py` (12), `tests/test_release_gate.py` (20), `tests/test_smarter.py` (the old test now goes through the router and the bridge) |
| 02 | Phone offers: tell fits, outside and unverified apart | `tests/test_call_prices.py` (106) |
| 03 | Dot reacts to the owner through the talk button | `tests/test_dot.py` (24) |
| 04 | Keep the fast speech path safe across edge-tts versions, say why a call takes turns, tie the Android app to its sources | `tests/test_edge_warm.py` (12), `tests/test_release_evidence.py` (+7), `tests/test_live_line_steps.py` (+1) |
| 05 | Growth notices what really changed in the source | `tests/test_growth_source_watch.py` (14), `tests/test_growth_ui_review.py` (+6) |
| 06 | Growth: tell a stopped tool from an uncollected one, and say exactly why a coding tool can't review by itself; a whole workshop cycle by hand | `tests/test_growth_runtimes.py` (+7), `tests/test_growth_center.py` (+7), `scripts/growth_cycle.py` |
| 07 | Since you left | `tests/test_growth_since.py` (10) |

## 01 The instant offer and the release gate

- Before: `python -m pytest tests/test_smarter.py::test_jarvis_offers_and_makes_it_instant_by_voice -q` → `IndexError`
  at line 111 (`01-instant-offer-before.txt`).
- Cause in production code, not only in the test: `RouterProcessor.answered()` took no identity. Every reply the
  engine publishes ends there, also an instant reply and "Heard at the PC" for a phone, so another turn's state
  could be used up, and a tool result that came back after the next question began was counted for that question.
- After: a turn identity (request id and sentence) set when a sentence is left to Claude and cleared by every new
  turn and by Stop; the bridge keeps a tool's result only while its own request is the open one.
- Release gate: `release.yml` = `tests` (the reusable `tests.yml` on the tagged commit) → `installer` → `publish`,
  which runs `scripts/release_gate.py`. Dry runs, red and green: `01-release-gate-dry-runs.txt`.
- CI on this branch (workflow `tests`, fast suite, started by hand on the branch):
  tickets 01–03 https://github.com/vicuvi1/jarvis/actions/runs/52180319650 (success),
  tickets 04–05 https://github.com/vicuvi1/jarvis/actions/runs/52183155988 (success).
  ticket 06 https://github.com/vicuvi1/jarvis/actions/runs/52185851055 (success).
- The whole fast suite on the final code, here: 4,701 passed, 43 skipped, 3 deselected, 0 failed (at `ae25f0f`:
  4,473 passed, 42 skipped, 3 deselected, 1 failed).
- Not done: the release workflow itself was not run (it builds on Windows and would publish from a tag). The 0.12.2
  release was not touched.

## 02 Phone offers

Before (`02-prices-before.txt`): all four reported cases fitted. After (`02-prices-after.txt`): 125 and 130 are
outside, "unknown" is unverified, 50 under a limit of 0 is outside; the 90–110 range under 100 is still outside.
The spoken summary of a whole fake call is checked down to the announced sentence. No real call was placed.

## 03 Dot

Before (`03-dot-hit-test-before.txt`): at 800, 1154 and 1440 the pointer is over `button#talk`, and Dot did not
react. After (`03-dot-hit-test-after.txt`): the same press reaches the talk button (one `press`) and Dot reacts.
Pictures and two clips (a successful turn, 17 s; an interrupted one, 11 s): `documentation/phases/next-run-03/`.
The 12 existing Focus and Ink tests pass unchanged.

## 04 Speech path, phone fallback, Android app

- Desktop: with edge-tts 7.4.3 the warm test failed with `FirstAudioTimeout`; now 37 of 38 pass on 7.4.3 and
  38 of 38 on the pinned 7.4.2 (`04-edge-tts-versions.txt`; the one refusal on 7.4.3 is the version-pin check itself).
- Not measured: the 30 paired trials of speech end → first audible output. The speech service's host is not
  reachable from this container and there is no sound hardware. No speed claim is made.
- Phone: `test_the_page_calls_talks_calls_back_and_hangs_up` passed here 3 of 3 in headless Chromium, so the
  fallback seen in the review was not reproduced. The test now prints the reason and the line's steps when it
  falls back, and the page says why a call takes turns. Not done: a physical Android phone on LAN and remote.
- Android app: read from the shipped file itself, `Jarvis-0.10.0.apk` has the old colours (bg `#f7f4ec`, accent
  `#1d6a43`); `android/` changed in `580f973`, 3.5 hours after it was built. `scripts/check_phone_app.py` now
  refuses that (exit 1), where it accepted it before (exit 0). **The app must be rebuilt** with
  `scripts/phone_app.py --push` (it needs the signing key, which is only on the owner's PC) before the next release.

## 05 Unattended reviews

- Before (`05-source-changes-before.txt`): identity `81f6aac+` with `digest_since=60` after edits at 60, 500 and
  550; a review due at 660. After (`05-source-changes-after.txt`): each change restarts the wait; not due at 1149,
  due at 1150.
- One UI defect found and retested with nobody talking to Jarvis (`05-unattended-cycle.jsonl`): in a disposable
  copy of the checkout with the 0.12.2 Dot defect put back, the first review walked 5 journeys and found
  `ink.dot.no_reaction`; ten quiet minutes after the file was repaired on disk the change was reviewed, the
  journeys were walked again and the finding was gone; nothing was redone afterwards. 0 chat turns, 0 model calls.
  The repair itself was written by the script, not by Growth.
- This exercises `GrowthPlugin.tick` with a made-up clock, not a week of real uptime.

## 06 One agent beyond Detect

- The cancellation test: the uncollected helper (a zombie) is reproduced on purpose and no longer counts as
  running; 78 pass, 1 skipped (the Windows process-tree test, which needs Windows).
- OpenCode: not installed here and not installable in a meaningful way (its model providers are not reachable
  and there is no account). The app says so, condition by condition, and gives the brief to paste by hand
  (`06-could-it-review.txt`, `documentation/phases/next-run-06/could-it-review.png`). Nothing is marked connected.
- A whole cycle with a free model (`documentation/phases/next-run-06/cycle.jsonl`): Qwen2.5-Coder-1.5B running on
  this machine (llama.cpp, 127.0.0.1) proposed a fix for a made-up project; Growth's own code rebuilt and checked
  it; `python:3.13-slim` by digest ran the tests without network: 1 failing test in 30 of 30 baseline runs, 0 in
  30 of 30 candidate runs, verdict "Improved", 196 tokens reported, $0, the project file unchanged, the run
  left "awaiting approval".
  What this is not: it is driven by `scripts/growth_cycle.py`, not started from the app; the project is made
  up, not Jarvis; the model returned a file and the script made the patch from it; "a second clean run asks
  nothing" is only shown as a record that exists, not as a second run.
- Not done: login expiry, a stale approval, rollback of an installed change (nothing is ever installed here).

## 07 Since you left

Pictures of the same night before and after, and after "Mark as seen": `documentation/phases/next-run-07/`.
Before, the Overview said "I ran 0 reviews" for a night in which one ran and found something.
Three made-up days alone are a test (`test_three_days_alone`). Not done: an actual unattended awake period on
the owner's PC, and a recording.

One existing assertion was changed on purpose: `tests/test_growth_center.py` expected "Nothing new since you
last looked" after a review that had found something; it now expects that review's numbers.

## What stays blocked or unverified

- Everything on Windows: the installer build, the real microphone and speakers, UI Automation, `taskkill`,
  the lock-screen check (`screen_locked`), Edge as the journeys' browser.
- The phone: a physical Android device, the live line over LAN and the remote route, the rebuilt APK.
- Real speech timing (edge-tts online) and any real call.
- A free model reached over the internet (OpenRouter and the like): no key and no route from here;
  `REMOTE_ENABLED` stays False.
- OpenCode, Codex, Antigravity as workers: no launcher exists, by design, until isolation and a held cost exist.
