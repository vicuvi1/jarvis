# Jarvis baseline

- Times: **SIMULATED, fixed numbers; not the speed of this PC**
- Fixture version 1, at most the newest 100 rows
- Source: 413b11f with uncommitted changes
- Windows 11, Python 3.13.15, Pipecat 1.18.0
- Median: the conventional one. p50, p90, p95: nearest rank, rank = ceil(p x n). Missing measurements are left out and counted.

## Made-up turns

13 turns of the user, plus 1 that Jarvis began (not counted below).

| How it ended | Turns | Share |
|---|---|---|
| instant reply | 2 of 13 | 15 % |
| model reply | 3 of 13 | 23 % |
| reply with a tool | 1 of 13 | 8 % |
| silent on purpose | 2 of 13 | 15 % |
| yes or no | 1 of 13 | 8 % |
| replied, no sound measured | 1 of 13 | 8 % |
| no reply (cancelled or lost) | 1 of 13 | 8 % |
| nothing understood | 1 of 13 | 8 % |
| failed | 1 of 13 | 8 % |

From the talk log (`turns`):

| Time (ms) | Applies to | Measured | Missing | Median | p50 | p90 | p95 |
|---|---|---|---|---|---|---|---|
| Window shows it heard you | 12 | 12 | 0 | 42 | 40 | 350 | 440 |
| Talking over Jarvis until it is silent | 1 | 1 | 0 | 210 | 210 | 210 | 210 |
| Instant reply, first sound | 2 | 2 | 0 | 610 | 420 | 800 | 800 |
| Claude reply, first sound | 6 | 3 | 3 | 1960 | 1960 | 5500 | 5500 |
| Typed question, first sound | 1 | 1 | 0 | 1500 | 1500 | 1500 | 1500 |
| Waiting for the end of a hands-free turn | 5 | 5 | 0 | 300 | 300 | 400 | 400 |
| Speech recognition | 12 | 11 | 1 | 200 | 200 | 220 | 240 |
| Claude's first word (from the end of the turn) | 8 | 6 | 2 | 975 | 950 | 4600 | 4600 |

Spoken turns with sound (`performance`):

| Time (ms) | Applies to | Measured | Missing | Median | p50 | p90 | p95 |
|---|---|---|---|---|---|---|---|
| Waiting for the end of speech | 5 | 3 | 2 | 300 | 300 | 300 | 300 |
| Speech recognition | 5 | 5 | 0 | 210 | 210 | 240 | 240 |
| Model's first word | 5 | 3 | 2 | 860 | 860 | 4390 | 4390 |
| Voice synthesis | 5 | 4 | 1 | 320 | 240 | 500 | 500 |
| Reaching the speakers | 5 | 5 | 0 | 60 | 60 | 80 | 80 |
| Total | 5 | 5 | 0 | 1360 | 1360 | 5500 | 5500 |

## Made-up turns in an older database

3 turns of the user, plus 0 that Jarvis began (not counted below).

| How it ended | Turns | Share |
|---|---|---|
| instant reply | 1 of 3 | 33 % |
| model reply | 2 of 3 | 67 % |
| reply with a tool | 0 of 3 | 0 % |
| silent on purpose | 0 of 3 | 0 % |
| yes or no | 0 of 3 | 0 % |
| replied, no sound measured | 0 of 3 | 0 % |
| no reply (cancelled or lost) | 0 of 3 | 0 % |
| nothing understood | 0 of 3 | 0 % |
| failed | 0 of 3 | 0 % |

From the talk log (`turns`):

| Time (ms) | Applies to | Measured | Missing | Median | p50 | p90 | p95 |
|---|---|---|---|---|---|---|---|
| Window shows it heard you | 2 | 0 | 2 | - | - | - | - |
| Talking over Jarvis until it is silent | 0 | 0 | 0 | - | - | - | - |
| Instant reply, first sound | 1 | 1 | 0 | 300 | 300 | 300 | 300 |
| Claude reply, first sound | 1 | 1 | 0 | 1500 | 1500 | 1500 | 1500 |
| Typed question, first sound | 1 | 1 | 0 | 1200 | 1200 | 1200 | 1200 |
| Waiting for the end of a hands-free turn | 0 | 0 | 0 | - | - | - | - |
| Speech recognition | 2 | 2 | 0 | 225 | 200 | 250 | 250 |
| Claude's first word (from the end of the turn) | 2 | 2 | 0 | 900 | 800 | 1000 | 1000 |

Spoken turns with sound (`performance`):

| Time (ms) | Applies to | Measured | Missing | Median | p50 | p90 | p95 |
|---|---|---|---|---|---|---|---|
| Waiting for the end of speech | 0 | 0 | 0 | - | - | - | - |
| Speech recognition | 0 | 0 | 0 | - | - | - | - |
| Model's first word | 0 | 0 | 0 | - | - | - | - |
| Voice synthesis | 0 | 0 | 0 | - | - | - | - |
| Reaching the speakers | 0 | 0 | 0 | - | - | - | - |
| Total | 0 | 0 | 0 | - | - | - | - |

## Benchmark sentences (corpus v1, fake commands)

| Group | Passed |
|---|---|
| local | 10 of 10 |
| model | 10 of 10 |
| tool | 10 of 10 |

| Id | Expected | Got | Result |
|---|---|---|---|
| L01 | instant | instant | pass |
| L02 | instant | instant | pass |
| L03 | instant | instant | pass |
| L04 | instant | instant | pass |
| L05 | instant | instant | pass |
| L06 | asks_first | asks_first | pass |
| L07 | instant | instant | pass |
| L08 | instant | instant | pass |
| L09 | instant | instant | pass |
| L10 | instant | instant | pass |
| M01 | model | model | pass |
| M02 | model | model | pass |
| M03 | model | model | pass |
| M04 | model | model | pass |
| M05 | model | model | pass |
| M06 | model | model | pass |
| M07 | model | model | pass |
| M08 | model | model | pass |
| M09 | model | model | pass |
| M10 | model | model | pass |
| T01 | model | model | pass |
| T02 | model | model | pass |
| T03 | model | model | pass |
| T04 | model | model | pass |
| T05 | model | model | pass |
| T06 | model | model | pass |
| T07 | model | model | pass |
| T08 | model | model | pass |
| T09 | model | model | pass |
| T10 | model | model | pass |
