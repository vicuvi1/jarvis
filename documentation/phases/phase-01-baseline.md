# Jarvis baseline

- Source: fixture (timings simulated)
- Turns read: 14 (13 asked by the user, 1 started by Jarvis itself, left out below)
- Columns this database lacks: none
- Percentiles: nearest rank, the ceil(p x n)-th smallest value. Median: the conventional one (mean of the two middle values for an even n).

## How turns ended

Denominator: 13 user turns.

| Outcome | Turns | Share |
|---|---|---|
| Instant reply (no AI) | 2 | 15 % |
| AI reply, no tool | 3 | 23 % |
| AI reply with a tool | 1 | 8 % |
| Answer to a yes/no question | 1 | 8 % |
| Intentional silence | 1 | 8 % |
| Cancelled or talked over | 2 | 15 % |
| Reply without any audio | 1 | 8 % |
| Failed request | 1 | 8 % |
| No answer at all | 1 | 8 % |

## Time to first sound (ms, from the end of speech)

| Measure | n | Missing (left out) | p50 | p90 | p95 | Median |
|---|---|---|---|---|---|---|
| Instant reply (no AI) | 2 | 0 | 340 | 600 | 600 | 470 |
| AI reply, no tool | 3 | 0 | 1150 | 1740 | 1740 | 1150 |
| AI reply with a tool | 1 | 0 | 3150 | 3150 | 3150 | 3150 |

A reply with no audio at all is counted under "Reply without any audio" and left out of these times.

## Steps (ms)

| Measure | n | Missing (left out) | p50 | p90 | p95 | Median |
|---|---|---|---|---|---|---|
| Speech recognition (spoken turns) | 12 | 0 | 170 | 210 | 220 | 175 |
| AI first token (AI replies) | 4 | 0 | 650 | 2400 | 2400 | 675 |
| Waiting for the end of a hands-free turn | 3 | 0 | 400 | 450 | 450 | 400 |

## Performance table (ms)

| Measure | n | Missing (left out) | p50 | p90 | p95 | Median |
|---|---|---|---|---|---|---|
| endpoint_ms | 2 | 2 | 300 | 450 | 450 | 375 |
| stt_ms | 4 | 0 | 170 | 200 | 200 | 175 |
| model_ms | 2 | 2 | 450 | 530 | 530 | 490 |
| tts_ms | 3 | 1 | 120 | 450 | 450 | 120 |
| output_ms | 4 | 0 | 30 | 50 | 50 | 35 |
| total_ms | 4 | 0 | 600 | 1740 | 1740 | 875 |

## Inputs

- Fixture: baseline-fixture-1
- Corpus: baseline-corpus-1, local (en): 7, local (ro): 3, model (en): 8, model (ro): 2, tool (en): 8, tool (ro): 2
