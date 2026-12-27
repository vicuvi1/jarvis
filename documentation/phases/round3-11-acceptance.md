# Round 3 / 11 — What is proven on the combined build

Candidate: branch `round-3` = main `7f1579a` (0.9.9) + round 3 briefs 01, 01B, 02, 03, 04, 05, 06, 07,
09, 10. Version 0.10.0. Brief 08 (the inventory) was not among the briefs handed over; its part is the
branch inventory in `round3-10-results.md`.

| | |
|---|---|
| Desktop | 0.10.0, this checkout, run from source on Windows 11 Pro 10.0.26300, Python 3.13.5 |
| Phone page | `jarvis-shell-16` (plugins/companion/web), in Microsoft Edge driven by Playwright 1.66.0 |
| Android app | source of 0.10.0: debug build, unit tests and lint with JDK + Gradle 9.9.4 + SDK 36. The app in use before this was 0.9.8 |
| Audio route | none: made-up microphones and stand-in speakers in every test |
| Features on | defaults. Off by default and left off: `voice_in_pieces`, phone feedback, `phone_own_voice`, any paid Growth model |
| Personal content | none in this report; every database was a temporary one |

Columns: **Syn** = stand-ins in Python, **Brw** = the real page in a real browser, **Emu** = Android
emulator, **Win** = this Windows PC with real hardware, **Phone** = a physical Android. A stand-in
result never fills a hardware column. Nothing ran on an emulator or a phone, and nothing used the
PC's real microphone or speakers: those columns say NOT RUN.

## Phone

| Case | Syn | Brw | Emu | Win | Phone | Measured outcome and evidence |
|---|---|---|---|---|---|---|
| P1 call from chat, minimise, return, speak, interrupt, end | PASS | PASS | NOT RUN | NOT RUN | NOT RUN | One message per request id; the PC's speaker stays silent for a phone answer; 0 live tracks after End. `test_live_call.py` (13), `test_phone_page.py::test_a_whole_call…`, `test_the_microphone_is_let_go_however_a_call_ends`, `test_call_screen.py` |
| P2 A's ticket, recorder, upload, voice held back; B unchanged; a second try in A | — | PASS | NOT RUN | — | NOT RUN | 0 stale sockets, sentences, sounds, locks; 50 call/end loops return to 0 of everything. `test_call_ownership.py` (10) |
| P3 one outage; live returns or says "Taking turns"; by-name never becomes voice messages; private; revoke A, B works | PASS | PASS | NOT RUN | — | NOT RUN | The name test's second offer is refused on purpose: 4 offers, all by name, 0 voice messages. Private: 403 and no call. A locked-out phone loses its socket, a second phone keeps its own (`test_phone_fixes.py`, `test_hub_devices.py`) |
| P4 screen off, external call, network switch, permission loss, notification Stop, swipe, reboot | PASS (rules) | PASS (page side) | NOT RUN | — | **NOT RUN** | Kotlin rules: 26 unit tests (what ended stays ended; a phone call first). The page ends with the service ("session"). Nothing here saw Android's microphone indicator |
| P5 English on Romanian-first and the reverse; MP3 failure; unknown browser voice | PASS | PASS | NOT RUN | — | NOT RUN | Andrew for English, Emil for Romanian, both ways; 0 requests to a provider the setting doesn't allow; the answer is spoken only by a voice that says it is on the phone, else shown. `test_phone_voice_rules.py` (29) |
| P6 small screen, landscape, large text, TalkBack, reduced motion, old app | — | PASS (not TalkBack) | NOT RUN | — | **NOT RUN** | 320×568, 390×844, 844×390, 200 % text: End call on the screen in every state, buttons ≥ 48 px, named. An app that knows neither "session" nor "settings" keeps working. TalkBack was not heard |

## Voice

| Case | Syn | Win | Measured outcome and evidence |
|---|---|---|---|
| V1 matched timing table, an acknowledgement before a slow tool, a cancelled answer, unknowns counted | PASS | **NOT RUN** | `python scripts/answer_bench.py`: the fixture is synthetic (see `round3-04-results.md`); 550 ms acknowledgement + 6,200 ms answer + 260 ms endpoint = 6,460 ms; cut / failed / timeout counted, never timed. **Real sample size: 0.** Phone playback: timed only for sentence calls, by the phone; live calls unknown |
| V2 identical inputs unplugged, Bluetooth switch, pause in a command, Mute during recovery | PASS | **NOT RUN** | 20 made-up reconnects: at most 1 capture, 1 answer, 0 restarts after Stop; two same-named inputs are never guessed between; Mute and Stop come first. `test_round3_microphone.py` (55). Real USB, Bluetooth and sleep: not run |
| V3 private reminder + two timers + an alarm | PASS | — | "The pasta timer has 4 minutes left; the tea timer has 7 minutes left." at the desk and for a phone question (same router; Read aloud reads that text). Routing exam: 137/137 routes, 67/67 targets, 0 false actions, same corpus as before |
| V4 interrupt a long reply, ask another question | PASS | NOT RUN | No later sound of a stopped reply, no second request to the model, a tool that was running "may have run". `test_stop_reliability.py` (existing, unchanged, green) |

## Growth

| Case | Syn | Brw | Measured outcome and evidence |
|---|---|---|---|
| G1 three 6,460 ms answers behind an 810 ms first sound | PASS | PASS | 3 Slow, 0 clean, useful p50 = p90 = 6,460, first sound 810, one grouped idea ("using tools", 4,350 ms). Speed and Growth share `latency.useful_result`. `test_growth_useful.py` (21) |
| G2 undo, duplicates, consent, device separation, Never after rename, off, private, expiry, deletion with the room open | PASS | PASS | `test_phone_feedback.py` (5), `test_growth_issues.py` (10) |
| G3 6/24 then 3/8 | PASS | — | "Collecting evidence: 24 and 8 replies so far, 30 are needed on each build"; no improvement is claimed. 12/60 then 4/60: "12 of 60 (20%) before, 4 of 60 (7%) after. This is what was measured, not why." |
| G4 local, free online, paid, unknown price; retry, crash, two jobs at once; conversation model unchanged | PASS | PASS | $0.12 left and two $0.08 jobs: one starts; $0.05 settles and $0.03 is free once; a crash keeps what may have been charged. Real cost: **$0.00**, no provider was asked. `test_growth_models.py` (26) |
| G5 the Workshop | — | — | **Workshop unavailable on main.** It exists only on the unmerged branches `feature/growth-phase-3` … `7a` (22 commits behind main, never verified against 0.9.9). Not ported, nothing relaxed. Part C of brief 10: BLOCKED |

## Final checks

| Check | Command | Result |
|---|---|---|
| Lint | `python -m ruff check .` | All checks passed |
| Version | `pyproject.toml` 0.10.0, the installed metadata of the test environment 0.10.0, `plugins/updates/notes.py` has its entry (`tests/test_release_evidence.py`, `tests/test_updates.py`) | PASS |
| Whole offline suite (the weekly CI command; the push's fast suite is part of it) | `python -m pytest -q -p no:cacheprovider -m "not needs_models and not needs_hardware and not network"` | 3,895 passed, 1 failed, 1 deselected, 0 skipped, in 33 min 48 s. The one failure, `tests/test_undo.py::test_replaced_text_is_undone_with_ctrl_z_in_the_same_window_once`, fails the same way on the untouched 0.9.9 code on this PC: its helper read the PC's real clipboard, which held a password manager's private copy. The helper no longer touches the real clipboard and the test passes (rerun with the other selection tests: 10 passed). Unresolved failures: 0 |
| The two browser tests of 01B, alone | `python -m pytest -vv -s tests/test_phone_listens.py::test_the_page_listens_until_it_is_switched_off` and `…tests/test_live_call.py::test_the_page_calls_talks_calls_back_and_hangs_up` | 6 of 6 each, 18–37 s (`round3-01b-results.md`) |
| Routing exam | `python scripts/routing_compare.py --failures` | 137/137 routes, 67/67 targets, 0 false actions |
| Android | `gradle testDebugUnitTest lintDebug assembleDebug` in `android/` | 26 tests pass, lint 0 errors / 7 warnings, the debug app builds |
| Rollback in a disposable profile | `tests/test_updates.py` (the real helper: the old version comes back unless the new one runs), `tests/test_housekeeping.py` (backup and restore) with temporary folders | PASS in tests. A real update on a second Windows: **NOT RUN** |

The suite ran on Windows with a throwaway environment that installs this checkout as 0.10.0 beside the
project's own packages; the owner's data, settings and pairing were not touched. Linux (what GitHub
runs) was not run here.

## Decisions

Nothing found blocks by the brief's own list (a call's sound reaching another call, capture nobody
asked for, a stale action, spending without a limit, a privacy step back, failed isolation).

| Area | Decision | Why |
|---|---|---|
| Desktop | **Ship.** | Suite green; timer answers, the microphone check and recovery, Growth's count of the wait are covered by tests. Real microphones, Bluetooth and sleep/wake are unverified, and recovery is the more careful of the two behaviours (it waits, three tries a minute) |
| Phone (page) | **Ship.** | Ownership of a call, the voice rules and the screen are covered in a real browser. A real phone has not run them |
| Phone (Android app 0.10.0) | **Ship with the release, check on the phone first if you can.** | Rules and build are verified; the device list in `round3-02-results.md` is unverified. An older app keeps working with the new page, so staying on 0.9.8 for a while is safe |
| Voice speed | **No claim.** Instrumentation ships; `voice_in_pieces` stays off | No real measurement exists yet |
| Phone feedback, the phone's own voice | **Off by default**, the owner's switch | Optional by design |
| Growth: models and spending | **Ship, online runs stay off** (`REMOTE_ENABLED = False`) | Decisions and the money rules are tested with pretend money only |
| Workshop | **Not available. Do not enable.** | It is not on main; isolation, stop, cleanup, local verification and withdrawal have no evidence here |

## The three largest things still open for the user

1. **Nobody has measured how long a spoken answer really takes on this PC.** The first complaint is
   still unanswered by numbers. Next: use Jarvis for a day, then run
   `python scripts/answer_bench.py --db <your jarvis.db>` and read the largest part.
2. **The phone was not in the room.** Screen-off listening, an incoming call, a network change,
   TalkBack and the battery are unverified. Next: install the 0.10.0 app and walk the list in
   `round3-02-results.md` (about 20 minutes plus the two half-hour battery checks).
3. **With "Local voice only", the phone shows answers but can't speak them**, because the voice on
   the PC can't be sent to the phone yet. Next: render the PC's local voice to MP3 for
   `/api/speak` (one engine hook), or switch on "Let the phone use its own voice".
