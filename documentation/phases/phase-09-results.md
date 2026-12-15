# Phase 09 of 13: Benchmark faster speech and preserve natural delivery (results)

Date: 2026-12-15. Done in a Linux cloud session on the GitHub repository, not on the Windows PC.

## Summary

- **Default unchanged.** There is no real measurement from the PC, so nothing was made the
  default. The candidate ("first clause, then longer phrases" for the online voice, plus warming a
  few generic replies) is opt-in behind one setting, `speech_chunking`. Its default `"current"` is
  exactly the behaviour before this phase and is also the rollback.
- **Benchmark built and run offline** (`voice/speech_bench.py`, `scripts/speech_bench.py`): a 30-prompt
  synthetic corpus, screening of 10 prompts per variant, then 30 prompts x 5 runs with alternating
  order. **Every timing below is SIMULATED with test doubles and assumed timings: it is not real
  performance.** The text checks (what the voice is asked to say) are exact.
- **Two real defects found and fixed in the local voice's first chunk**: Kokoro's (and Piper's) first
  piece ended at an initial ("That was J." | "R. R. Tolkien") and at a weekday or date comma ("on
  Tuesday," | "December 22"). Both now continue to the next real break.
- Real turns now record which chunking spoke them (`turns.speech_chunking`), so the comparison can be
  made on the PC from the talk log (`--db`).

## Source revision

- Start: `main` at `56886ee` (phases 08 and 11 merged), clean tree, branch `phase-09`.
- Commits: `4398e0c` regression tests and corpus, `4f7968a` a second test for the local first-chunk
  defect the benchmark found (4 failed on the old code), `4b36b7f` the fix, then this report.
- No Windows checkout, microphone, speakers, voice models, network voice or the user's talk log were
  used. All text is synthetic; no listener scores were invented.

## What was inspected

`voice/speech.py` (`WholeReplyAggregator`, `FirstClauseAggregator`, `use_first_clause_chunks`,
`make_tts`, `warm_up`), `voice/edge.py`, `voice/delivery.py`, `voice/written.py`, `voice/reply_cache.py`,
`scripts/bench_voice.py`, `scripts/tts_latency.py`, `core/baseline.py`, `core/latency.py`, and the
Pipecat 1.18 text aggregation and `TTSSpeakFrame` path. Facts that shape the comparison:

- Default settings: `tts_engine` "auto", so edge-tts speaks and Kokoro ("natural") is the fallback.
  With an online voice `make_tts` replaces the first-clause aggregator by `WholeReplyAggregator`
  (40-word pieces): a reply under 40 spoken words goes to edge-tts only when the model has finished
  its spoken part (`WrittenPart` ends it early at `---`).
- Instant replies are `TTSSpeakFrame`s: spoken whole, no aggregator, so chunking cannot change them;
  only the voice and the reply cache can.
- Pipecat makes a service's pieces one after the other, so the next piece is requested when the
  previous one's audio has arrived (the benchmark models this).

## 1. Harness (extends the phase 01 baseline)

`voice/speech_bench.py` with the command `scripts/speech_bench.py`:

| Measure | How |
|---|---|
| actual provider | per answer: online, local or cache (`last_voice`, `from_cache` in real runs) |
| cold start / warm service | first voice request after a start vs later ones; real runs also time service creation + `warm_up` per voice (`cold_start_ms`) |
| cache hit / miss | whether the answer's first piece came from the reply cache |
| first complete clause | when the aggregator released the answer's first piece |
| first PCM | first audio of the turn (may be the filler before a tool) |
| useful output | first audio of the answer itself: filler is never counted |
| last frame | last audio frame of the turn |
| gaps | pauses between the answer's pieces during playback; an answer "has a gap" at 150 ms or more |
| CPU, peak memory | real runs only: process CPU time per prompt, process peak memory (Windows peak working set) |
| stages | recognising, model, tools, waiting for a phrase, making the voice (they add up to the useful time) |

- Corpus `tests/fixtures/speech_corpus.json` (`speech-corpus-1`): 30 synthetic prompts, 7 simple
  (instant) and 23 conversational, English and Romanian, with dates, times, prices, initials, URLs and
  an email address, Romanian diacritics, English names, two written parts, four tool turns with a
  filler, one cancelled answer. Each reply lists the phrases that must stay in one piece. The first
  ten are the screening set. Ten more texts are for listening.
- Text checks (`check_chunks`): the pieces go through the real `WrittenPart` and the real aggregator
  the way Pipecat feeds them. A problem is: written-only text spoken, words lost or repeated, an empty
  piece, a kept phrase split, or a number cut between two pieces.
- Simulated mode (default): the corpus replies are streamed in random 1-6 character pieces (fixed
  seeds, identical for both variants of a pair). Voices are test doubles with the assumptions printed
  under every report (e.g. online first audio 420 ms ± 120, 100 ms lead silence per online piece,
  Kokoro 300 ms + 90 ms per word, model first text 650 ms ± 150). The reply cache is kept between runs
  (it is on disk), so run 1 is a fresh install or a new voice.
- Real mode (`--real natural|kokoro|piper`, or `--real edge --allow-online`): the same scripted model,
  but every piece is synthesized by the voice service the app builds; synthesis time, CPU and peak
  memory are measured, playback is computed from the audio length. Not run here (no models, no
  authorization for the online voice).
- Real turns (`--db data\jarvis.db`): reads the talk log read-only and gives, per `speech_chunking` and
  route, n, missing, failed, median, p95 and hit rate of the first sound of the useful answer. Only
  counts and milliseconds.

## 2. Aggregation compared

Candidate `PhraseAggregator` (setting `speech_chunking` = `"first_clause"`): the first piece is a whole
sentence, or a clause of at least 4 words ending in `, ; : —`, released at the whitespace after it; the
rest is held like the current aggregator (pieces of 40+ words, the remainder at the end). A piece never
ends after an abbreviation (Dr., e.g., etc.), an initial (J., U.S., p.m.) or a comma after a number,
weekday or month (`keeps_going`), and never inside "3.5", "$1,299.99", "9:30" or a URL, because it only
ends at whitespace. After 14 words without a break it is cut before a joining word (and, but, the...).

What the voice is asked to say (one random stream; `|` separates requests):

| Reply | current (default) | first_clause (candidate) | local Kokoro, after the fix |
|---|---|---|---|
| c03 | That was J. R. R. Tolkien, in 1937. He wrote it for his children. | That was J. R. R. Tolkien, \| in 1937. He wrote it for his children. | That was J. R. R. Tolkien, \| in 1937. \| He wrote it ... |
| c07 (with a table) | Go with the ThinkPad, it's lighter and cheaper. | Go with the ThinkPad, \| it's lighter and cheaper. | same as candidate |
| c10 (45 words) | all 45 words in one request | It went really well overall. \| the other 41 words | 4 requests, one per sentence |
| c14 (Romanian) | the whole reply | Mâine ai ședința cu Ștefan la ora 10:30 și apoi plătești factura de 245,50 lei. \| Restul zilei e liber. | ...și apoi \| plătești factura de 245,50 lei. \| ... |

Verified by tests (all on the real aggregators and `WrittenPart`):
- Every conversational corpus reply, split into pieces of 1, 2, 3, 5, 8 and all characters, and 20
  random streams for the candidate: no problem for current and candidate; 10 random streams each for
  the local Kokoro and Piper first chunk after the fix.
- Punctuation split across tokens: "3" "." "5", "$1," "299.99", "December" " 22, at 9:" "30 AM",
  "J. R. R. Tolkien", "Dr. Mary-Ann O'Neil", "gov.example.org/pass" "port,", "e." "g.", "4" ".5 hours".
- Romanian diacritics and "245,50 lei" reach the voice unchanged.
- The written part (after `---`, or a table/list without it) never reaches either aggregator.
- A short reply ("Anytime.", "Sure." before a written part, "Yes, it is.") is one request, flushed
  exactly once; a second flush returns nothing. Every new reply starts with a first clause again
  (after a flush, an interruption or a reset).

## 3. Warming

`warm_phrases` (candidate only): after the engine is idle, it makes "Okay.", "Done.", "Let me check.",
"One moment.", "Sure.", "Got it." one at a time with 0.5 s between, through the running voice, so the
reply cache has them. Only phrases the reply cache allows (fixed, never personal); not in private mode;
it stops before the next phrase or the next audio frame as soon as Jarvis is listening, thinking or
speaking or the key is held (`VoiceEngine._idle_for_warming`); the voice's `last_voice`, `fallback` and
`from_cache` are put back afterwards; the task is cancelled when the engine stops. With the online voice
these six generic phrases are sent to Microsoft once (like any reply).

Comparing the warmed local voice with the online voice for real needs the models and, for the online
voice, the user's go-ahead: not done here (see "Not run").

## 4. Screening and full run (SIMULATED: test doubles, assumed timings, not real performance)

Command: `python scripts/speech_bench.py` (5 runs; identical output every time, tested).

Screening, 10 prompts x 1 run per variant:

| Variant | Samples with a text problem | Answers with a gap | Median (ms) |
|---|---|---|---|
| current | 0 | 0 % | 1662 |
| first_clause | 0 | 0 % | 1572 |
| local (before the fix) | 2 (c01 date, c03 initials) | 0 % | 1822 |
| local (after the fix) | 0 | 0 % | 1910 |

`local` is not viable for the full run in either case (before: text problems; after: slower median
under these assumptions). Viable: current and first_clause.

Full run, 30 prompts x 5 runs, alternating which variant goes first (300 samples):

| Variant | Route | n | Missing | Cancelled | Text problems | Median | p95 | Hit rate | Target | Answers with a gap | First clause median |
|---|---|---|---|---|---|---|---|---|---|---|---|
| current | simple | 35 | 0 | 0 | 0 | 729 | 901 | 46 % | 500 | 0 % | 270 |
| first_clause | simple | 35 | 0 | 0 | 0 | 683 | 901 | 49 % | 500 | 0 % | 270 |
| current | conversational | 110 | 0 | 5 | 0 | 1835 | 3294 | 0 % | 1000 | 0 % | 1268 |
| first_clause | conversational | 110 | 0 | 5 | 0 | 1658 | 3209 | 0 % | 1000 | 0 % | 1124 |

Cold start, warm service, cache (useful answer, ms): cache hits are ~285 ms for both; cache misses
1777 (current) and 1627 (candidate) median; the 5 cold-start samples are the first network request
of a run (a tool turn) at ~3.2-3.3 s. Where the conversational wait goes (medians): recognising 250,
model 694, phrase wait 330 (current) vs 218 (candidate), voice 534.

Reading (of the simulation only): the candidate removes the wait for the rest of the reply before the
first request (about 110 ms median here, more for long answers) without adding gaps under these
assumptions; the warmed phrases add one more cache hit in the fresh-install run. Neither variant meets
the 1,000 ms conversational target in the simulation, and simple replies through the online voice miss
500 ms unless cached. **Largest remaining stage: the model's first text** (then the voice). These
conclusions depend on the assumed numbers and must be checked on the PC.

Missing samples: 0. Cancellations: 5 per variant (the scripted "long story" that the user stops; left
out of the times and counted). No sample failed.

## 5. Listening

Ten pairs of synthetic text (one word to 30 words), A/B order random with a fixed seed:
`documentation/phases/phase-09-listening/listening-score-sheet.md` (blank 1-5 scores for clarity,
natural pauses, pronunciation and consistency; it does not say which version is which) and
`listening-key.md` (open after scoring). l01 ("Done.") is the same in both versions: a control. No
listening was possible here and **no scores were made up**. The audio is rendered on the PC with
`python scripts/speech_bench.py --real edge --allow-online --listen <folder>` (online voice, where the
difference matters), or `--real natural --listen <folder>` (local voice).

## 6. Targets

Real numbers are unavailable. The historical audit numbers (median 2.99 s end of speech to output,
synthesis at least 1 s in 17 of 20 rows) were not reproduced and are not attributed to a provider here.
In the simulation both variants miss the conversational target; the largest stage is the model's first
text. **Next experiment:** on the PC, measure the model's first text from the talk log (request to
`answer_text`) and check the prompt cache hit rate; in parallel run one week with `speech_chunking`
"first_clause" and compare with `--db`.

## Fix

- `voice/speech.py`: `SPEECH_CHUNKING`, `PhraseAggregator`, `keeps_going`, `make_tts(..., chunking)`
  (only the online voice's aggregator changes; local voices keep `FirstClauseAggregator` in both),
  `WARM_PHRASES` and `warm_phrases`. `FirstClauseAggregator` uses `keeps_going` (the local fix).
- `voice/engine.py`: passes the setting to `make_tts`, starts warming when the candidate is on and the
  engine is idle, cancels it on stop, records `speech_chunking` with the turn's voice details.
- `core/settings.py` (`speech_chunking`: "current"), `core/db.py` (`add_speech_chunking`, one more core
  migration: only `ADD COLUMN turns.speech_chunking`), `core/baseline.py` (fixture column),
  `ui/app.py`, `ui/web/settings.js`, `ui/web/index.html` (a "Reply pieces" select under the online
  voice; only known values are saved; changing it restarts the voice engine).
- `voice/speech_bench.py`, `scripts/speech_bench.py` (new), `voice/edge.py` (docstring), CLAUDE.md.

## Files edited

CLAUDE.md, core/baseline.py, core/db.py, core/settings.py, ui/app.py, ui/web/index.html,
ui/web/settings.js, voice/edge.py, voice/engine.py, voice/speech.py; new: voice/speech_bench.py,
scripts/speech_bench.py, tests/test_speech_chunking.py, tests/test_speech_bench.py,
tests/fixtures/speech_corpus.json, documentation/phases/phase-09-listening/ (score sheet and key),
this report.

The corpus's c01 kept phrase was narrowed in the fix commit from "Tuesday, December 22, at 9:30 AM" to
the date and the time separately: Piper's existing 8-word hard cut ("...December 22, at" | "9:30 AM.")
is enforced by an older test (`test_first_chunk_without_a_break_is_cut_after_eight_words`) and splits
neither the date nor the time.

## Commands and results (Linux, Python 3.13, pipecat-ai 1.18.0)

| Command | Result |
|---|---|
| new tests on the old code | collection error (names did not exist); the local test: 4 failed (c01, c03 for Kokoro and Piper) |
| `pytest tests/test_speech_chunking.py tests/test_speech_bench.py` | 389 passed |
| phase files: `test_edge_tts test_local_delivery test_reply_cache test_natural_talk test_voice_choice test_colour` + the two new ones | 534 passed, 3 skipped |
| full suite `xvfb-run -a pytest -q -p no:cacheprovider -m "not needs_models and not needs_hardware and not network"` | 1986 passed, 37 skipped, 1 deselected, 0 failed (4 min); 389 of them are new |
| `ruff check .` | All checks passed |
| `git diff --check` | clean |

## Not run (needs the Windows PC)

1. The phase's PowerShell commands in the app's venv (the same files ran here on Linux):
   `.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q tests/test_edge_tts.py tests/test_local_delivery.py tests/test_reply_cache.py tests/test_natural_talk.py tests/test_voice_choice.py tests/test_colour.py tests/test_speech_chunking.py tests/test_speech_bench.py --tb=short`,
   `.\.venv\Scripts\ruff.exe check --no-cache brain core plugins voice ui tests scripts`, `git diff --check`.
2. Real local voice: `.\.venv\Scripts\python.exe scripts\speech_bench.py --real natural --runs 5`
   (and `--real piper`): cold start, synthesis, CPU and peak memory per prompt.
3. Online voice, only with the user's go-ahead (sends the synthetic corpus to Microsoft):
   `scripts\speech_bench.py --real edge --allow-online --runs 5` (current vs first_clause, alternating).
4. Listening: render with `--listen`, score blind with the sheet, then read the key.
5. Real turns: use Jarvis normally with "Reply pieces" = Current for a week, then = Test for a week
   (same voice, rate, PC and microphone), then `scripts\speech_bench.py --db data\jarvis.db`.
6. Make "first_clause" the default only if, on comparable real turns, its median and p95 of the
   useful answer are lower, its gap and error rates are not higher, no pronunciation is lost and the
   listening scores are at least as good. Otherwise keep "current".

## Remaining risks

- All timings in this report are simulated; the assumed online lead silence and reconnect cost decide
  whether the candidate adds audible pauses. Only real runs can settle it.
- Warming runs Kokoro inference on the CPU in the background; it checks for activity before each phrase
  and each audio frame, but one inference already running (~0.3 s) can overlap the start of a turn.
- Warming with the online voice makes six requests to Microsoft after each start (generic phrases only).
- The new `keeps_going` rule makes the local first chunk wait longer after an initial or a date comma
  (by a few words); a reply made only of such words is spoken at the next break or at its end.
- An existing database gets one more column; old rows have it empty ("unknown" in `--db`).

## Rollback

- Behaviour: set "Reply pieces" to "Current" (setting `speech_chunking` = "current", the default). That
  restores the previous aggregation and engine selection (the engine was never changed) and stops warming.
- Code: revert the fix commit; the `turns.speech_chunking` column stays (additive, ignored by old
  code). Keep `voice/speech_bench.py`, `scripts/speech_bench.py`, the corpus and the tests.

## Next dependency

Phase 10 (Stop, echo handling and listening) can rely on the aggregators being unchanged by default.
The PC still needs the pull, then the real measurements above before any default changes.
