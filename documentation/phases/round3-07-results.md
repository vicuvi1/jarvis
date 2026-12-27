# Round 3 / 07: Growth counts the wait the user experienced

Base: main `7f1579a` (desktop 0.9.9), branch `round-3`. Every time below is invented; none of
it is the owner's latency. No provider calls, no production database touched.

## The mismatch, reproduced

`tests/test_growth_useful.py::test_three_slow_answers_behind_a_quick_acknowledgement` writes
three settled voice turns into a temporary database: end-of-speech wait 260 ms, first sound
(an acknowledgement) at 500, first write 550, a tool from 400 to 4,750, the useful answer's
sound at 6,100 and its first write at 6,200.

| | Before | After |
|---|---|---|
| Growth, first sound median | 810 ms | 810 ms (now the second line) |
| Growth, useful answer p50 / p90 | not shown | 6,460 / 6,460 ms, 3 measured, 0 missing |
| "Slow" flags | 0 | 3 |
| Problem-free turns | 3 of 3 | 0 of 3 |
| Ideas | none | one: "Reduce time spent using tools", 3 cases |
| Speed ("Why was this slow?") | 6,460 ms, using tools 4,350 ms | the same |

Before the change the test failed at `assert {} == {'Slow': 3}`.

## What changed

- `core/latency.py` `useful_result(turn)`: the one definition. Returns `ms` (end-of-speech wait
  added once when known, else None), `start` (`speech_end`, `turn_end`, `key`, `sent`,
  `turn_start`; words in `STARTS`), `end` (`written` to the sound device, `ready`, or
  `first sound` for rows from before the answer markers), `route`, `outcome` (`timed`, `legacy`,
  `invalid`, `cancelled`, `failed`, `no_answer`, `missing`) and `first_sound`. An acknowledgement
  alone is never an answer; a missing time is never 0; 0 is a real time.
- `core/turns.py` `is_slow`: strictly more than `SLOW_MS` (2,500) of the timed useful wait; a row
  without it goes by `audio_ms`, as before. Both paths of `find_problems` use it (rows without
  words keep their local "Slow"; Growth still leaves those rows out). `slow_reason` no longer
  formats a missing `audio_ms`.
- `plugins/growth/report.py` `week`: `useful` (p50, p90, n, written/ready, legacy, missing,
  invalid, cancelled, failed, starts, the most common route, the largest median step, marked
  `unknown` when the unsplit time is larger), `timings` (first sound, as before), `phone`
  (turns counted, `timed` 0: the PC's sound is never used for the phone) and `metric`.
- `plugins/growth/ideas.py`: the ranking reads `answer_output_ms`, so the slow part is named
  from the same breakdown as Speed.
- `ui/web/growth.js`: "Useful answer 6.46 s · 3 measured." first, "First sound 0.81 s · 3 voice
  timings, acknowledgements included · Most of the wait: using tools, 4.35 s." second, the
  window ("Seven days up to two minutes ago"), and "Why was this slow?", which opens
  Settings › Speed with its diagnosis.

Screenshot: `round3-07/growth-useful-answer.png` (1024x768, the three invented turns).

## Older turns (`mistakes_seen`)

`collect()` never looks again at a turn it passed. Policy: one bounded, versioned recheck.

- `mistakes.recheck_slow(db, now)` looks at the turns of the last 14 days (the two weeks the
  room compares) that `collect()` already passed and adds the missing "Slow" entry.
- Idempotent: a turn that has a "Slow" entry is skipped, so a second run adds 0.
- A turn the user already closed gets its entry closed with the same time: nothing reopens.
  Never/Later keys are unchanged (same category and title). Turns without words are skipped.
- Turns older than 14 days keep what they had; they are outside both weeks shown.
- The Growth store keeps `metric(version, since)`. The watcher runs the recheck while the
  version is below `report.METRIC` (2) and writes the version last, so closing Jarvis in the
  middle only runs it again (tested with a recheck that raises after its work).
- Rows from builds without answer markers are counted as `legacy` and stay out of p50/p90, so a
  week of old rows shows "—" and "N from older builds, first sound only" instead of a
  comparison across two meanings.
- Reviewing everything leaves the week's figures as they were (tested).

## Tests

```
python -m pytest tests/test_growth_useful.py tests/test_growth.py tests/test_retention.py \
  tests/test_useful_answer_timing.py tests/test_latency_report.py tests/test_latency_markers.py \
  tests/test_mistakes.py tests/test_turns.py tests/test_talk_log.py tests/test_talk_table.py \
  tests/test_all_turns.py tests/test_next_step.py tests/test_baseline.py tests/test_design.py \
  tests/test_pages.py -q
363 passed
```

New, in `tests/test_growth_useful.py` (21 cases): the three slow answers; one definition
(2,500 against 2,501, filler only, instant with equal first and useful write, zeroes, ready
only, negative interval, negative endpoint, legacy, interrupted, failed tool, nothing); the
start is named and the endpoint added once; strictly more than the limit and no "None";
what was not timed is counted and the phone kept apart (also the two sides of the two-minute
settling); older turns checked once and reviews kept; an interrupted recheck; an old database;
the page.

## Left open

- The talk log's "Slow" filter and cell colour (`core/talk_log.py` line 145, `ui/web/talk.js`)
  still go by `audio_ms`; they were outside this brief's files. The "Slow" problem on the row
  itself follows the new rule.
- Phone playback has no time yet (`week["phone"]["timed"]` is 0 until brief 04 measures it).
- Rollback: reverting the page keeps every row; the added "Slow" entries are ordinary entries
  and nothing is deleted.
