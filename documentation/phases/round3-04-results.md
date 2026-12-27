# Round 3 / 04 — the wait for the actual answer (2026-12-27)

Start: `7f1579a` (0.9.9) plus round 3's 05, 06 and 07. Everything here ran with stand-ins: no
microphone, speakers, model, phone or paid call. **No number below says how fast Jarvis is on the
owner's PC or phone, and nothing was made faster by default.**

## The clock

One definition, `core/latency.py` `useful_result(turn)` (from 07), now used by the benchmark too:

| Asked by | Counted from | Label (`start`) |
|---|---|---|
| hands-free, end of speech known | the end of speech (`endpoint_ms` added once) | `speech_end` |
| hands-free, end of speech unknown | the end of the turn | `turn_end` |
| the talk key | releasing the key | `key` |
| typed | sending the question | `sent` |

- The end is the useful answer's first sound **written to the sound device** (`answer_output_ms`),
  else "ready" (made, write not recorded). An acknowledgement is never the answer. The write is a
  proxy: what the ear hears (Bluetooth adds its own delay) needs a physical test.
- Totals with different starts are never in one row.
- A turn without a time is counted by why: `cancelled`, `failed`, `timeout` (new: the error says
  "took too long" / "timed out"), `missing`, `invalid`, `legacy`. A real 0 stays 0, nothing is invented.
  Growth's week keeps showing a timeout under "failed".
- Spans (model, tools, phrase wait, voice, queue, not split) come from the existing `breakdown`.
- Example in `tests/test_answer_bench.py`: acknowledgement written at 550 ms, useful answer at
  6,200 ms, end of speech 260 ms before the turn → **6,460 ms**, first sound 810 ms.

### The phone

- **Taking turns** (sentence calls): the page times each sentence on its own monotonic clock
  (`plugins/companion/web/timing.js`), from the end of speech it detected: `stop` (recording ended),
  `sent`, `heard` (the PC's transcript), `text` (the answer's words), `audio` (its sound arrived),
  `play` (the player moved). When the turn is over it posts those numbers with a random turn id to
  `POST /api/call/timing`. PC and phone clocks are never subtracted.
- The PC checks every field (`latency.note_phone_timing`), keeps the newest 200 **in memory only**,
  takes a turn id once, and takes nothing in private chat. No words, sound, device or address.
- Growth's week: `week["phone"]` now has `timed`, `p50`, `p90`, `largest`, `paths`, `not_timed` from
  those reports (`latency.phone_answers`). After a restart they are gone.
- **Live calls: not measured.** RTP packets, silence or state messages don't prove that an answer's
  own sound played, and nothing on that path marks it. Reported as unknown, not as a proxy.
- The page's hooks are wired in `call.js` (done with briefs 01–03 of this round): every sentence call
  reports its marks once, and a turn that is no longer the current one reports nothing.

## One command

```
python scripts/answer_bench.py                       # offline fixture, the same every run (SYNTHETIC)
python scripts/answer_bench.py --db data/jarvis.db   # real turns from the talk log, read only
python scripts/answer_bench.py --db data/jarvis.db --split speech_chunking   # A/B by a recorded detail
```

Rows: kind of reply × way of asking × language × warm / first after five quiet minutes. Columns:
timed, p50, p90, "ready only", what was not timed and why, dollars. `--split` (speech_chunking,
build, tts_engine) gives each value its own rows and, with two values, a verdict per row
(`latency.better`): p90 at least 15 % lower, p50 at most 5 % higher, no more failures, cuts,
missing times or cost, 30 timed answers a side. Otherwise "does not replace".

### Offline fixture (SYNTHETIC: made-up delays, warm rows, English; Romanian rows are alike)

| Reply | Asked by | Counted from | Timed | p50 ms | p90 ms | Not timed |
|---|---|---|---|---|---|---|
| instant | key | releasing the key | 30 | 627 | 727 | - |
| instant | typed | sending the question | 30 | 619 | 718 | - |
| instant | voice | the end of your speech | 31 | 897 | 974 | - |
| model | key | releasing the key | 60 | 1830 | 2757 | - |
| model | typed | sending the question | 60 | 1836 | 2800 | - |
| model | voice | the end of your speech | 60 | 2042 | 3045 | 1 cut, 1 failed, 1 timed out |
| model+tools | key | releasing the key | 30 | 6892 | 7524 | - |
| model+tools | typed | sending the question | 30 | 6463 | 7564 | - |
| model+tools | voice | the end of your speech | 30 | 7055 | 7746 | - |

Sentence calls (synthetic): 30 timed, p50 3,694 ms, p90 4,257 ms, most in "the PC's answer".

Trace of the slowest case (model+tools, hands-free, first after a pause, 10,180 ms): end of
sentence 260, recognising 272, to the model 112, **using tools 6,960**, model's text 1,296, whole
phrase 320, making the voice 800, to the speakers 160.

Against the goals (instant p50 500, model p50 1,000, proposed model p90 1,500): the made-up rows miss
all of them. That says nothing about the PC.

## Real procedure (opt-in, on the owner's equipment, no paid call just to fill a row)

1. Keep microphone, AI, voice, privacy mode, language and spending as they are for the whole run.
2. Per way of asking you really use (first hands-free, then key, typed): ask the same four prompts
   30 times warm — a simple local question ("What time is it?"), an explanation, a read-only tool
   that gets an acknowledgement, a long reply — in English and in Romanian. For an A/B change the
   setting halfway and run the second half in the other order (A then B, B then A).
3. Separately: the first answer after starting Jarvis, and the first after five quiet minutes.
4. `python scripts/answer_bench.py --db <data folder>\jarvis.db --last 600` and, for an A/B,
   `--split <detail>`. Settings > Speed > "Why was this slow?" names the largest part per route.
5. Phone, Taking turns: 30 sentences in one call, then Growth's week (`phone`) before Jarvis is
   closed. Live: only by ear and a stopwatch for now.
6. What the ear hears: record the room with a second device once per output (speakers, Bluetooth).

## The one change: an experiment that is off

Without a real measurement nothing was promoted. The fixture's largest parts are tools and the
model, which can't be shortened safely without evidence, and the desk's phrase cut
(`speech_chunking`) is already a setting of its own. What had no experiment yet is the sentence
call, where the phone waits for the whole answer's sound before it plays anything:

- Setting `voice_in_pieces` of the phone app plugin, **default off**
  (`plugins/companion/call_speed.py`). On, and only for a page that sent
  `{"type": "can", "pieces": true}` on the call's socket: the first whole sentence is made into sound
  and sent before the rest. Every piece is spoken in the answer's one language.
- The cut never falls after an initial, an abbreviation or a number, never inside a sentence
  (negation stays with its clause), and a first sentence under three words waits for the rest.
- A first piece without sound falls back to the whole answer as one sound. An interrupt between
  two pieces sends nothing more.
- **Rollback:** switch the setting off (tested: the same socket gets the whole answer again). No
  shipped page asks for pieces, so today the experiment changes nothing for any phone.
- To try it: the page needs a queue that plays two sounds one after the other (not in this change),
  then compare `phone_answers` with `pieces` on and off, 30 a side, with the rule above.

## Tests

`tests/test_answer_bench.py` (26, new). Run with them: `test_useful_answer_timing`,
`test_latency_markers`, `test_latency_report`, `test_speech_chunking`, `test_speech_recovery`,
`test_growth`, `test_growth_useful`, `test_companion`, `test_phone_fixes`,
`test_voice_destinations`, `test_inbound_calls`: all pass. Ruff clean on the changed files.

## Unknown

- Every real number: endpoint, model, tools, voice, queue, cold start, phone upload and playback.
- Live call timing (no answer-associated playout marker).
- The acoustic delay after the write to the sound device.
- Whether pieces help at all: two requests to the voice service may cost more than they save.
- Phone timings don't survive a restart; there is no opt-in table for them.
