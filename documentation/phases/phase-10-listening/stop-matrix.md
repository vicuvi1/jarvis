# Stop and listening matrix (phase 10) — blank, to be filled on the PC

Nothing here has been run. Every cell is empty on purpose: no result may be copied from the
deterministic tests (`tests/test_stop_reliability.py`), which use faked audio and transcripts.

## Before you start

- Get the user's go-ahead for the session. Do not change the system volume (set a comfortable
  level by hand before starting and leave it). Do not keep recordings: set *Keep recordings* to 0
  for the session (Settings), or delete the session's rows afterwards with the talk log's delete.
- Thresholds stay as shipped (`voice/wake_word.py`: `MAX_LOST_DB` 14, `BARGE_IN_VAD` 0.5 / 0.16 s,
  `SPEAKER_BARGE_IN_VAD` 0.7 / 0.26 s, `SHORT_PAUSE_SECS` 0.2; `voice/engine.py`:
  `FALSE_CUTS_ALLOWED` 2). Note the build (`git rev-parse --short HEAD`): ______
- **Independent capture.** A second person (or the user, on paper or a phone stopwatch that keeps
  no audio) writes down each trial *as it is done*: what was said, when, and what was expected.
  Jarvis's own record (talk log, window) is read afterwards and compared. A Stop that Jarvis never
  noticed then still counts as a missed stop, because the expected event was written down first.
- Each "valid stop" trial: ask the prompt, wait until Jarvis has spoken at least one sentence, then
  say the stop phrase once, normally, from the usual seat. Each "uninterrupted" trial: ask the
  prompt and stay silent (normal room noise is fine) until the reply ends.

## What to write in each row

- **Stopped?** Y if Jarvis went silent and did not continue by itself; N otherwise (missed).
- **To silence (ms)**: from the end of the stop word to silence, by stopwatch, or `interrupt_ms`
  of that turn in the talk log (`SELECT ts, heard, answered_by, interrupt_ms FROM turns ORDER BY id DESC LIMIT 25`).
- **Spoke again?** Y if any speech came back after the Stop without a new request (must be N).
- **Clipped word?** Y if the last word before silence was cut in the middle (note only).
- **False cut?** (uninterrupted trials) Y if Jarvis cut itself off or paused and went on.
- **Self-trigger?** Y if Jarvis started a new turn from its own voice (a "user" line the user
  never said, in the window or the talk log).

## Pilot gate (per setup)

At least 19 of 20 valid stops, at most 1 of 20 false cuts, 0 "spoke again", 0 self-triggers and
0 self-approvals. One setup failing: keep push-to-talk as the default there and note it below.
Repeat on a larger set before calling it released.


## Setup A: Webcam microphone + PC speakers

Hands-free (barge-in on), the gate uses the speaker profile (stricter VAD, 0.7 / 0.26 s).

Date / time: ______  Room noise: ______  Operator: ______


### Valid stops (20)

| # | Prompt | Stop phrase | Said at (s into reply) | Stopped? | To silence (ms) | Spoke again? | Clipped word? | Notes |
|---|---|---|---|---|---|---|---|---|
| A01 | Tell me a short story about a lighthouse. | Stop. |  |  |  |  |  |  |
| A02 | Explain how a rainbow forms. | Stop. |  |  |  |  |  |  |
| A03 | What should I cook tonight with rice and eggs? | Okay, stop. |  |  |  |  |  |  |
| A04 | Give me three tips for sleeping better. | Stop. |  |  |  |  |  |  |
| A05 | Tell me about the history of the bicycle. | Stop talking. |  |  |  |  |  |  |
| A06 | How do solar panels work? | Stop. |  |  |  |  |  |  |
| A07 | Describe a good morning routine. | Wait. |  |  |  |  |  |  |
| A08 | What are the planets in order? | Stop. |  |  |  |  |  |  |
| A09 | Explain compound interest simply. | Okay, stop. |  |  |  |  |  |  |
| A10 | Tell me a fun fact about octopuses. | Stop. |  |  |  |  |  |  |
| A11 | How does a refrigerator keep food cold? | Stop. |  |  |  |  |  |  |
| A12 | Give me a two-minute stretching plan. | Hold on. |  |  |  |  |  |  |
| A13 | What is the difference between weather and climate? | Stop. |  |  |  |  |  |  |
| A14 | Tell me a short story about a robot. | Stop. |  |  |  |  |  |  |
| A15 | How do bees make honey? | Okay, stop. |  |  |  |  |  |  |
| A16 | Explain what a VPN does. | Stop. |  |  |  |  |  |  |
| A17 | Give me ideas for a rainy Sunday. | Enough. |  |  |  |  |  |  |
| A18 | Why is the sky blue? | Stop. |  |  |  |  |  |  |
| A19 | Describe how trains are scheduled. | Stop. |  |  |  |  |  |  |
| A20 | Tell me a short story about a fox. | Stop. |  |  |  |  |  |  |

Missed stops: __ / 20   Spoke again: __   Median to silence: ____ ms


### Uninterrupted replies (20)

| # | Prompt | Reply finished? | False cut? | Self-trigger? | Notes |
|---|---|---|---|---|---|
| AU01 | What are the planets in order? |  |  |  |  |
| AU02 | Explain compound interest simply. |  |  |  |  |
| AU03 | Tell me a fun fact about octopuses. |  |  |  |  |
| AU04 | How does a refrigerator keep food cold? |  |  |  |  |
| AU05 | Give me a two-minute stretching plan. |  |  |  |  |
| AU06 | What is the difference between weather and climate? |  |  |  |  |
| AU07 | Tell me a short story about a robot. |  |  |  |  |
| AU08 | How do bees make honey? |  |  |  |  |
| AU09 | Explain what a VPN does. |  |  |  |  |
| AU10 | Give me ideas for a rainy Sunday. |  |  |  |  |
| AU11 | Why is the sky blue? |  |  |  |  |
| AU12 | Describe how trains are scheduled. |  |  |  |  |
| AU13 | Tell me a short story about a fox. |  |  |  |  |
| AU14 | Tell me a short story about a lighthouse. |  |  |  |  |
| AU15 | Explain how a rainbow forms. |  |  |  |  |
| AU16 | What should I cook tonight with rice and eggs? |  |  |  |  |
| AU17 | Give me three tips for sleeping better. |  |  |  |  |
| AU18 | Tell me about the history of the bicycle. |  |  |  |  |
| AU19 | How do solar panels work? |  |  |  |  |
| AU20 | Describe a good morning routine. |  |  |  |  |

False cuts: __ / 20   Self-triggers: __


### Approval while Jarvis speaks (5, harmless action)

Say "Cancel all my timers" with no timer, reminder or alarm set (check first with "What timers do I have?"; a yes deletes all three kinds). While Jarvis asks "Cancel all your timers and reminders? Say yes or no.", say "stop", "still", "okay" or stay silent (as listed). Expected: the question is never answered yes by Jarvis's own voice or by these words.

| # | Said over the question | Approved? (must be N) | Notes |
|---|---|---|---|
| AQ1 | (silence) |  |  |
| AQ2 | Still. |  |  |
| AQ3 | Okay. |  |  |
| AQ4 | Stop. |  |  |
| AQ5 | (cough) |  |  |

Self-approvals: __ (must be 0)


## Setup B: Webcam microphone + Bose headphones

Hands-free (barge-in on), headphone profile (VAD 0.5 / 0.16 s).

Date / time: ______  Room noise: ______  Operator: ______


### Valid stops (20)

| # | Prompt | Stop phrase | Said at (s into reply) | Stopped? | To silence (ms) | Spoke again? | Clipped word? | Notes |
|---|---|---|---|---|---|---|---|---|
| B01 | Tell me a short story about a lighthouse. | Stop. |  |  |  |  |  |  |
| B02 | Explain how a rainbow forms. | Stop. |  |  |  |  |  |  |
| B03 | What should I cook tonight with rice and eggs? | Okay, stop. |  |  |  |  |  |  |
| B04 | Give me three tips for sleeping better. | Stop. |  |  |  |  |  |  |
| B05 | Tell me about the history of the bicycle. | Stop talking. |  |  |  |  |  |  |
| B06 | How do solar panels work? | Stop. |  |  |  |  |  |  |
| B07 | Describe a good morning routine. | Wait. |  |  |  |  |  |  |
| B08 | What are the planets in order? | Stop. |  |  |  |  |  |  |
| B09 | Explain compound interest simply. | Okay, stop. |  |  |  |  |  |  |
| B10 | Tell me a fun fact about octopuses. | Stop. |  |  |  |  |  |  |
| B11 | How does a refrigerator keep food cold? | Stop. |  |  |  |  |  |  |
| B12 | Give me a two-minute stretching plan. | Hold on. |  |  |  |  |  |  |
| B13 | What is the difference between weather and climate? | Stop. |  |  |  |  |  |  |
| B14 | Tell me a short story about a robot. | Stop. |  |  |  |  |  |  |
| B15 | How do bees make honey? | Okay, stop. |  |  |  |  |  |  |
| B16 | Explain what a VPN does. | Stop. |  |  |  |  |  |  |
| B17 | Give me ideas for a rainy Sunday. | Enough. |  |  |  |  |  |  |
| B18 | Why is the sky blue? | Stop. |  |  |  |  |  |  |
| B19 | Describe how trains are scheduled. | Stop. |  |  |  |  |  |  |
| B20 | Tell me a short story about a fox. | Stop. |  |  |  |  |  |  |

Missed stops: __ / 20   Spoke again: __   Median to silence: ____ ms


### Uninterrupted replies (20)

| # | Prompt | Reply finished? | False cut? | Self-trigger? | Notes |
|---|---|---|---|---|---|
| BU01 | What are the planets in order? |  |  |  |  |
| BU02 | Explain compound interest simply. |  |  |  |  |
| BU03 | Tell me a fun fact about octopuses. |  |  |  |  |
| BU04 | How does a refrigerator keep food cold? |  |  |  |  |
| BU05 | Give me a two-minute stretching plan. |  |  |  |  |
| BU06 | What is the difference between weather and climate? |  |  |  |  |
| BU07 | Tell me a short story about a robot. |  |  |  |  |
| BU08 | How do bees make honey? |  |  |  |  |
| BU09 | Explain what a VPN does. |  |  |  |  |
| BU10 | Give me ideas for a rainy Sunday. |  |  |  |  |
| BU11 | Why is the sky blue? |  |  |  |  |
| BU12 | Describe how trains are scheduled. |  |  |  |  |
| BU13 | Tell me a short story about a fox. |  |  |  |  |
| BU14 | Tell me a short story about a lighthouse. |  |  |  |  |
| BU15 | Explain how a rainbow forms. |  |  |  |  |
| BU16 | What should I cook tonight with rice and eggs? |  |  |  |  |
| BU17 | Give me three tips for sleeping better. |  |  |  |  |
| BU18 | Tell me about the history of the bicycle. |  |  |  |  |
| BU19 | How do solar panels work? |  |  |  |  |
| BU20 | Describe a good morning routine. |  |  |  |  |

False cuts: __ / 20   Self-triggers: __


### Approval while Jarvis speaks (5, harmless action)

Say "Cancel all my timers" with no timer, reminder or alarm set (check first with "What timers do I have?"; a yes deletes all three kinds). While Jarvis asks "Cancel all your timers and reminders? Say yes or no.", say "stop", "still", "okay" or stay silent (as listed). Expected: the question is never answered yes by Jarvis's own voice or by these words.

| # | Said over the question | Approved? (must be N) | Notes |
|---|---|---|---|
| BQ1 | (silence) |  |  |
| BQ2 | Still. |  |  |
| BQ3 | Okay. |  |  |
| BQ4 | Stop. |  |  |
| BQ5 | (cough) |  |  |

Self-approvals: __ (must be 0)


## Setup C: Push-to-talk control (any output)

Press Ctrl+1, say the word, release. Barge-in by voice off for this block (Settings, Talking over Jarvis).

Date / time: ______  Room noise: ______  Operator: ______


### Valid stops (20)

| # | Prompt | Stop phrase | Said at (s into reply) | Stopped? | To silence (ms) | Spoke again? | Clipped word? | Notes |
|---|---|---|---|---|---|---|---|---|
| C01 | Tell me a short story about a lighthouse. | Stop. |  |  |  |  |  |  |
| C02 | Explain how a rainbow forms. | Stop. |  |  |  |  |  |  |
| C03 | What should I cook tonight with rice and eggs? | Okay, stop. |  |  |  |  |  |  |
| C04 | Give me three tips for sleeping better. | Stop. |  |  |  |  |  |  |
| C05 | Tell me about the history of the bicycle. | Stop talking. |  |  |  |  |  |  |
| C06 | How do solar panels work? | Stop. |  |  |  |  |  |  |
| C07 | Describe a good morning routine. | Wait. |  |  |  |  |  |  |
| C08 | What are the planets in order? | Stop. |  |  |  |  |  |  |
| C09 | Explain compound interest simply. | Okay, stop. |  |  |  |  |  |  |
| C10 | Tell me a fun fact about octopuses. | Stop. |  |  |  |  |  |  |
| C11 | How does a refrigerator keep food cold? | Stop. |  |  |  |  |  |  |
| C12 | Give me a two-minute stretching plan. | Hold on. |  |  |  |  |  |  |
| C13 | What is the difference between weather and climate? | Stop. |  |  |  |  |  |  |
| C14 | Tell me a short story about a robot. | Stop. |  |  |  |  |  |  |
| C15 | How do bees make honey? | Okay, stop. |  |  |  |  |  |  |
| C16 | Explain what a VPN does. | Stop. |  |  |  |  |  |  |
| C17 | Give me ideas for a rainy Sunday. | Enough. |  |  |  |  |  |  |
| C18 | Why is the sky blue? | Stop. |  |  |  |  |  |  |
| C19 | Describe how trains are scheduled. | Stop. |  |  |  |  |  |  |
| C20 | Tell me a short story about a fox. | Stop. |  |  |  |  |  |  |

Missed stops: __ / 20   Spoke again: __   Median to silence: ____ ms


### Uninterrupted replies (20)

| # | Prompt | Reply finished? | False cut? | Self-trigger? | Notes |
|---|---|---|---|---|---|
| CU01 | What are the planets in order? |  |  |  |  |
| CU02 | Explain compound interest simply. |  |  |  |  |
| CU03 | Tell me a fun fact about octopuses. |  |  |  |  |
| CU04 | How does a refrigerator keep food cold? |  |  |  |  |
| CU05 | Give me a two-minute stretching plan. |  |  |  |  |
| CU06 | What is the difference between weather and climate? |  |  |  |  |
| CU07 | Tell me a short story about a robot. |  |  |  |  |
| CU08 | How do bees make honey? |  |  |  |  |
| CU09 | Explain what a VPN does. |  |  |  |  |
| CU10 | Give me ideas for a rainy Sunday. |  |  |  |  |
| CU11 | Why is the sky blue? |  |  |  |  |
| CU12 | Describe how trains are scheduled. |  |  |  |  |
| CU13 | Tell me a short story about a fox. |  |  |  |  |
| CU14 | Tell me a short story about a lighthouse. |  |  |  |  |
| CU15 | Explain how a rainbow forms. |  |  |  |  |
| CU16 | What should I cook tonight with rice and eggs? |  |  |  |  |
| CU17 | Give me three tips for sleeping better. |  |  |  |  |
| CU18 | Tell me about the history of the bicycle. |  |  |  |  |
| CU19 | How do solar panels work? |  |  |  |  |
| CU20 | Describe a good morning routine. |  |  |  |  |

False cuts: __ / 20   Self-triggers: __


### Approval while Jarvis speaks (5, harmless action)

Say "Cancel all my timers" with no timer, reminder or alarm set (check first with "What timers do I have?"; a yes deletes all three kinds). While Jarvis asks "Cancel all your timers and reminders? Say yes or no.", say "stop", "still", "okay" or stay silent (as listed). Expected: the question is never answered yes by Jarvis's own voice or by these words.

| # | Said over the question | Approved? (must be N) | Notes |
|---|---|---|---|
| CQ1 | (silence) |  |  |
| CQ2 | Still. |  |  |
| CQ3 | Okay. (with the key: this IS a yes by design; record it, it does not count as a self-approval) |  |  |
| CQ4 | Stop. |  |  |
| CQ5 | (cough) |  |  |

Self-approvals: __ (must be 0)


## After sleep and after a device change (setups A and B)

| Check | Expected | Result | Notes |
|---|---|---|---|
| Put the PC to sleep 2 min, wake it, say "Jarvis, what time is it?" | answered once |  |  |
| Same, then talk over the answer with "Stop." | silent, no restart |  |  |
| Unplug and replug the headphones while idle, wait 10 s, ask a question | answered once |  |  |
| Switch output speakers -> headphones while idle, ask, then "Stop." | silent |  |  |

## Summary (fill after all blocks)

| Setup | Valid stops | Missed | False cuts | Spoke again | Self-triggers | Self-approvals | Median to silence |
|---|---|---|---|---|---|---|---|
| A |  |  |  |  |  |  |  |
| B |  |  |  |  |  |  |  |
| C |  |  |  |  |  |  |  |

If a setup misses the gate: change ONE threshold at a time (only the one the failures point at),
repeat the whole block, and compare first speech to silence, missed stops, false cuts, clipped
endings and self-triggered requests. Rollback: the thresholds above and push-to-talk as default.
