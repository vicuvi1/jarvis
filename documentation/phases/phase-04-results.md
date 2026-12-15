# Phase 04 of 13: Make every latency measurement explainable (results)

Date: 2026-12-15. Done in a Linux cloud session on the GitHub repository, not on the Windows PC.

## Source revision

- Start: `main` at `163802b` (Phase 03 result), clean working tree.
- Work branch `claude/project-thread-3bydif`: `fa75967` (regression tests), `8861feb` (fix),
  `f7c62df` (fixture columns, one clock reading per audio frame), then this report; fast-forwarded
  to `main`.
- No Windows checkout, microphone, speakers or Victor's talk log were used. Everything ran on
  temporary databases, stand-in TTS services and synthetic turns.

## Clock map (what every marker means)

All markers are milliseconds on `time.perf_counter()` since the start of the turn: the talk key's
release, the end of a hands-free turn (gate), or sending a typed question. Only the first event of
each kind counts. Definitions live in `core/latency.py` `MARKERS`.

| Marker | Event |
|---|---|
| endpoint | silence before the start (end of speech → turn end), counted backwards; unknown on some hands-free turns |
| ack | the window first showed it heard you |
| stt | the transcript arrived |
| router | the instant reply was found (no model) |
| request | the context was sent to the model (first time) |
| llm | the model's first text, acknowledgement or not (kept for old reports) |
| tool / tool_done | first tool call started / last tool result came back |
| answer_text | first text of the useful answer (instant reply, or model text not followed by a tool) |
| synthesis | first speech request for this turn |
| answer_synthesis | first speech request made after the answer's text existed |
| audio | first speech audio of the turn (may be an acknowledgement) |
| filler | first sound of an acknowledgement that came before a tool |
| answer | first sound of the useful answer |
| output | first write of that turn's audio to the device (not "heard") |
| interrupt | talking over Jarvis until it is silent (from the cut) |

## Reproduced behaviour (before)

- The audit's instant example (283 ms recognition, no model marker, 1,845 ms audio) was read by the
  old `slow_reason` as `(llm or audio) - stt`: about 1.6 s "working out the answer", although no
  model ran. Reproduced from the old code path; the new test
  `test_the_historical_instant_example_has_no_invented_model_time` checks the replacement.
- Acknowledgements ("Let me check.") finished the timer: `audio_ms` was the first sound of any
  speech, so a tool turn looked fast.
- Turn identity was the engine's current dict only: speech audio of an earlier turn arriving after
  a new turn started was timed as the new turn's first sound. The first-write callback was already
  bound to its turn (Phase 01), the window's "ack" callback was not.
- `record_performance` clamped negative durations to 0 (out-of-order markers became "0 ms").
- The latency report had p50/p90 only, no sample sizes, no missing counts, one total basis.
- Performance rows could not be tied to their talk-log row.

The regression tests were committed first (`fa75967`). Their CI run on the old code was cancelled
by the next push (run 49597761710), so there is no "failed before" count this time; the new tests
import functions that did not exist before (`breakdown`, `add_timing_details`), so they could not
pass on the old code.

## Fix

- `voice/engine.py`: every turn gets its own dict with a sequence number; TTS context ids are bound
  to the turn that requested them (last 64 kept), so late audio of an older context is ignored; the
  ack callback carries its turn; the first write is counted once. New markers: request, tool,
  tool_done, answer_text, answer_synthesis, filler, answer, output. A tool call moves anything
  marked as the answer to `filler`. Each audio frame reads the clock once. Details saved per turn:
  route (instant, confirm, model, model+tools), build, language, voice (`edge`, `kokoro`, `piper`…),
  cache hit and fallback category (offline, timeout, error, earlier_failure). No text, device or
  hardware ids. Latency and performance events are marked private in private mode (the app already
  stores nothing then; the private TurnLog is disabled).
- `voice/edge.py`, `voice/reply_cache.py`: expose which voice spoke the last piece, why the local
  voice took over, and whether it came from the reply cache.
- `core/build.py` (new): build id from `JARVIS_BUILD`, a `BUILD` file, or the git commit; else
  "unknown".
- `core/db.py` `add_timing_details` (core migration step 5): only `ADD COLUMN` on `turns`
  (marker columns + details) and `performance` (`turn_id`, `route`, `total_basis`, `invalid`).
  Old rows keep their values; new columns are empty for them.
- `core/latency.py`: `record_performance` stores a duration only when both markers exist and are in
  order (missing → empty, zero stays 0, out of order → empty and named in `invalid`); `total_ms`
  keeps its historical definition (first device write + end-of-speech wait when known), and
  `total_basis` says `speech_end_to_write` or `release_to_write`. `breakdown()` splits a turn by
  route: recognising, instant lookup or model hand-off, waiting for the model's text (tools apart),
  waiting for a whole phrase, making the voice, sending to the speakers. Time between markers that
  were not recorded is labelled "not split: …", never given to the model. Old rows use `llm` and
  `audio` as stand-ins only where that is honest.
- `core/turns.py` `slow_reason`: built on `breakdown`, names the basis, route and target.
- Report (`turn_report`, `scripts/latency_report.py`): p50, p90 and p95, sample count, missing,
  errors, hands-free turns counted from release, share under the p50 target, unit "ms"; separate
  rows and targets for instant replies (500 ms) and model replies (1,000 / 1,500 ms), new rows for
  the useful answer, model text wait, tools, phrase wait, voice making and device write.
- `core/baseline.py`: the synthetic fixture has the new columns (the previous-schema fixture
  doesn't). `ui/web/settings.js`: the Performance summary says how many rows are counted from the
  end of the turn.

## Files edited

core/build.py (new), core/baseline.py, core/db.py, core/latency.py, core/turns.py, voice/engine.py,
voice/edge.py, voice/reply_cache.py, scripts/latency_report.py, ui/web/settings.js; tests: new
tests/test_latency_markers.py, tests/test_turns.py, tests/test_security_performance.py.

Superseded assertions, replaced by stricter ones: `tests/test_turns.py` expected the Slow text
"3.2 s until the first word, 2.8 s of it working out the answer." (now the split by route, with the
unrecorded parts named); `tests/test_security_performance.py` compared the performance row exactly
and now also checks its `basis`.

## Tests and results

New `tests/test_latency_markers.py` (18 tests): migration runs twice with identical schema and data
and old rows still readable; a pre-phase database still gives a report; missing, zero and
out-of-order durations; the historical instant example; synthetic markers rebuild the total with no
double counting (tools subtracted once, filler's device write not counted); device write counted
only for the useful answer; missing output and out-of-order markers; report units, counts, p95,
met %, missing and errors; engine fixtures: two interleaved turns with late audio from the first,
late window sign, instant reply with no model (cache hit, voice, build, language), acknowledgement
before a tool (both orders), no answer (timeout), typed input, private turn, first write once, and
a spoken tool turn saved through the real talk log.

CI (GitHub Actions, Ubuntu, Python 3.13, `ruff check .` + whole suite including slow tests):
- run 49597884256 on `8861feb`: ruff "All checks passed!"; 2 failed, 1441 passed (the fixture's
  column list, and a 1 ms difference from two clock readings for one frame). Both fixed in `f7c62df`.
- run 49599351204 on `f7c62df`: ruff "All checks passed!"; pytest 1443 passed, 37 skipped,
  1 deselected, 0 failed (Phase 03 ended at 1425; +18 from the new file).

Locally only `py_compile`, `git diff --check`, and the pure functions (`breakdown`, `slow_reason`)
on the synthetic rows above; the project's packages are not installed in this cloud session.

## Before / after (synthetic rows, not Victor's data)

| Case | Before | After |
|---|---|---|
| Instant: stt 283, audio 1,845, no model (1 row) | ~1.6 s "working out the answer" | recognising 0.3 s; not split: instant lookup, waiting and voice 1.6 s |
| Tool turn: "Let me check." at 1,000 ms, answer at 2,700 ms, endpoint 300 (1 row) | first sound 1.3 s | useful answer 3.0 s from end of speech: tools 1.2 s, model text 0.87 s, phrase 0.1 s, voice 0.3 s; parts sum to the total |
| Markers out of order (1 row) | duration 0 ms | empty, named in `invalid`, time "not split" |

Real before/after numbers need Victor's own talk log on the PC (`python scripts/latency_report.py
--last 300`); not run here.

## Not run (needs the Windows PC)

- The phase's PowerShell commands: `pytest tests/test_latency_report.py tests/test_turns.py
  tests/test_mistakes.py tests/test_engine.py tests/test_shared_connection.py`,
  `ruff check --no-cache brain core plugins voice ui tests scripts`, `git diff --check`. The same
  files ran in CI on Linux; `git diff --check` ran here.
- A real voice turn through Pipecat on Windows (order of `on_tts_request` against the first audio
  frame, Kokoro/Piper/edge voices), and the report on Victor's real database.
- Updating the app on Victor's desktop: the desktop is not connected to this project.

## Remaining risks

- Pipecat runs the `on_tts_request` handler as a task: if a speech request's audio arrives before
  the handler ran, that frame falls back to the current turn (correct turn, but the answer marker
  may land one phrase later).
- An announcement spoken during a turn (timer) can count as that turn's sound, as before.
- The device-write marker is the useful answer's only when the answer is the turn's first sound;
  after an acknowledgement the report leaves "sending to the speakers" out rather than guess.
- Voice, cache and fallback details describe the speech request that made the answer's first sound
  as far as the TTS service knows it (last request); with two requests in flight they can be off.
- Build id is "unknown" in a packaged app without a `BUILD` file or `JARVIS_BUILD`.

## Rollback

Revert `f7c62df` and `8861feb` on `main`. The new columns stay (additive, empty for old rows) and
old code ignores them; no table is dropped and no historical row is rewritten.

## Next dependency

Phase 05 can rely on `turns.route`, the answer/filler markers and `turn_report`'s p95/counts.
Victor's desktop still needs the pull/update after the phases.
