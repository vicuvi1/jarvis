# Calls 10 — the live line, the fallback, and saying which one it is (2026-12-26)

Start: `a965787`. Chromium (Playwright 1.63.0) on Linux with a made-up microphone file and a
stand-in recogniser; aiortc 1.18.0, av 19.1.0, pipecat-ai 1.19.0, Python 3.13. No phone, no
Android device, no real microphone, no network.

## The reported failure

`tests/test_live_call.py::test_the_page_calls_talks_calls_back_and_hangs_up` was reported to
fail twice elsewhere (the page said "I couldn't make out any words", i.e. it had fallen back to
voice messages). Here it **passed 3 of 3 alone and 3 of 3 with its module** (13 tests), also
while a full suite ran beside it. Not reproduced; the cause on the other machine is unknown.
What is now certain is where it would fail: the test asserts that the call is on the live line
before it waits for the first sentence, so a fallback fails at once with "the page fell back
to voice messages instead of the live line" instead of a timeout much later.

## Changed

- `plugins/companion/web/call.js`: `call.mode` is `"live"` (the WebRTC line) or `"turns"`
  (one sentence, then its answer). When a call has to take turns the page says so once:
  "No live line to your PC right now, so this call takes turns: one sentence, then its answer."
  Before, the mode changed without a word. "Listen for Jarvis" still never takes turns.
  `sw.js` cache name bumped (the page changed).
- The fallback test (`tests/test_phone_in_app.py`) checks the sentence and the mode.

## Transports as they are (traced, unchanged)

| Path | Code | First signal |
|---|---|---|
| Browser live | `live.js` → `POST /api/call/offer` → bus `live_call` → `voice/live_call.py` | peer connection connected; `heard` over the data channel |
| Browser fallback | `call.js` `takeTurns` → socket / `/api/voice` → `plugins/companion/plugin.py` `hear` | recorder start, quiet decision, the transcript |
| Android | `in-app.js` → `Bridge.kt` → `LineService.kt`, `Line.kt` | permission, service state, connection state |
| Desktop | `voice/engine.py` `_on_live_call`, `voice/phone_tts.py` | request owner, `QuietAudio` for the PC's speakers |

`callTick` returns after the meter while the line is live, so the fix on main for a loud first
syllable (`a50f7c9`) only concerns the fallback recorder, as the assignment says.

## Acceptance

| ID | State |
|---|---|
| P01 synthetic live call, one question, audio on the phone, reconnect, peers closed | ✔ existing test, now failing explicitly on a fallback |
| P02 recorder: loud first syllable, soft ending, cough, silence | existing tests (`test_phone_turns.py`, `test_phone_fixes.py`), unchanged and passing |
| P03 forced live failure with fallback shows the changed mode | ✔ |
| P04 Stop during reconnect/permission/playback | existing tests only |
| P05 phone and desktop at once | existing tests only (`test_voice_fixes.py`) |
| P06 physical phone: screen off, battery, disconnections | **pending** |

## Not done

- A call id and stage times in a diagnostics trace; teardown bounds; a second browser build.
- Android: no JDK/Gradle/SDK in this environment, so `gradle -p android testDebugUnitTest
  lintDebug assembleDebug` was **not run**; `android/` is unchanged.
- The mobile state names ("Live call", "Voice messages", "Reconnecting") as distinct labels on
  the call screen: only the one sentence at the change of mode was added.

## Tests

No new test file; one assertion added to the live test and two to the fallback test. The phone
list (132 tests) passes.

## Roll back

Revert `call.mode` and the toast in `plugins/companion/web/call.js` and the cache name in `sw.js`.
