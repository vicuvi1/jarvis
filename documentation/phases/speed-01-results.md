# Speed 01 — the first useful answer sooner (2026-12-26)

Start: `a50f7c9` (v0.9.8). Everything below ran on Linux with stand-ins: no microphone, no
speakers, no model, no paid call. **How long the owner really waits on their PC is not
verified by any of this.**

## What changed

1. **Routing (the one speed change).** Two more wordings of "how long is left on my timer" are
   answered by the timers' own read-only list intent instead of the AI:
   `how (much longer|much more time|long) (does|do) (the|my) timer(s) have (left)` and
   `(how much|what) time (remains|is remaining) on (the|my) timer(s)`. Whole sentences only, same
   handler, same reply as "How much time is left?". Like that one, it also reads reminders and
   alarms when there are any: not changed here.
2. **Measurement.** `answer_output_ms`: when the useful answer's own first sound was written to
   the sound device. The turn's first write (`output_ms`) can be an acknowledgement before a
   tool. The engine gives the answer's sound a frame class of its own (`answer_audio` in
   `voice/echo.py`, the way `QuietAudio` already works), so only its pieces count: never the
   acknowledgement, a phone answer, an older answer or a cut turn. Without it (older rows, sound
   without a context) reports say so and end at "the sound was ready".
3. **A real zero stays zero**: three report lines used `output_ms or audio_ms`.
4. **"Why was this slow?"** in Settings > Speed: per route the number of timed answers, the
   median, the largest *measured* part, what could not be told apart, where the count starts,
   voice on this PC or online, cache hits, fallbacks, build, and what was cut off or failed.
   Only times, never words.

## Synthetic results

| Case | Before | After |
|---|---|---|
| Routing exam, unchanged corpus (137 sentences) | 135 correct routes, 65/67 targets, 0 false actions | 137, 67/67, 0 false actions |
| TLE01 "How much longer does the timer have?" | AI | instant, `timers.list_intent` |
| TLE04 "How much time remains on the timer?" | AI | instant, `timers.list_intent` |
| New wordings, not from the exam (7) | 0 local | 7 local, 0 timer rows changed, 0 model calls |
| New near misses (9: "How long should the timer be?", booking, download, compound, quoted…) | 9 not caught | 9 not caught, nothing changed |
| Router time per sentence (median, this machine) | 0.41 ms | about the same (0.4–0.5 ms) |

Worked example with a fake clock (ms from the release of the key; end of speech 260 before it):

| Marker | Model with a tool (before) | Instant (after) |
|---|---|---|
| transcript | 170 | 170 |
| request / tool 300 ms / first useful text | 240 / 450–750 / 900 | none |
| speech requested | 1,050 | 171 |
| answer sound ready | 1,420 | 541 |
| answer written to the device | 1,470 | 591 |
| acknowledgement written (not counted) | 400 | none |
| **end of speech to useful write** | **1,730** | **851** |

The same voice and queue times are assumed on both sides; the difference is the 660 ms model
span (300 ms of it the tool) and the 150 ms wait for a whole phrase, which an instant reply
doesn't have. These are the assignment's made-up delays, not measurements. What is certain is
one avoided model request (two with the tool round trip) per such question.

Other demo cases, all in `tests/test_useful_answer_timing.py`: a slow model (the 660 ms span is
named as the largest measured part), a tool with an acknowledgement (1,730, not 660), a cut turn
(no time recorded, counted as "cut off").

## Real results

None. Pending on the owner's PC: 30 warm turns per route (key, hands-free, typed), first turn
after start and after five idle minutes, then Settings > Speed > "Why was this slow?". The
write to the device is still not the sound from the speaker (Bluetooth adds its own delay).

## Tests

Fast suite on Linux (Python 3.13, Xvfb): 3,528 passed, 40 skipped (all Windows-only), 3
deselected; before the change 3,499 passed with the same skips. 29 tests are new.

- Two expectations in `tests/test_voice_fixes.py` changed from "the frame's class is exactly
  `TTSAudioRawFrame`" to "it is not `QuietAudio`": a heard answer's sound now has the answer's
  own class. What they check (a phone answer the user wants to hear is heard) is the same.
- `tests/test_phone_listens.py` hangs now and then when its event loop closes: 1 of 6 runs on
  the unchanged `a50f7c9`, 1 of 4 with this change. Not caused or fixed here; it was run on its
  own (5 passed).

## Not done

Recognition, model, voice and output buffering were not changed: without a measurement on the
PC there is no evidence which of them is the largest part there.

## Roll back

- Routing only: remove the two pattern lines in `plugins/timers/plugin.py` (`list_intent`).
- Measurement: revert the commit; the column `answer_output_ms` may stay (empty, ignored).
