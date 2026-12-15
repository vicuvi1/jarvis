# Phase 05 of 13: Recover incomplete speech without repeating actions (results)

Date: 2026-12-15. Done in a Linux cloud session on the GitHub repository, not on the Windows PC.

## Source revision

- Start: `main` at `c021567` (Phase 04 result), clean working tree.
- Work branch `claude/project-thread-ihyd18`: `28a3c23` (regression tests), `c9d8b54` (fix),
  `b7df3bc` (import order for ruff), `9de2bcb` (inner speech streams closed on stop), then this
  report and a CLAUDE.md note; fast-forwarded to `main`.
- No Windows checkout, microphone, speakers, network voice or Victor's recordings were used.
  Everything ran on scripted edge-tts streams, stand-in local voices and the engine test fixture.

## Reproduced behaviour (before)

Read from the old code and turned into tests in `tests/test_speech_recovery.py`:

- One PCM frame, then `TimeoutError`: the phrase was cut, later phrases of the context went local,
  and nothing marked the cut phrase or offered it again; the cut phrase could still be cached as
  complete if the reply cache saw only the first frame.
- An online stream that finished with no audio was treated as spoken: silence, no fallback.
- The timeout was per chunk, so metadata messages (word boundaries) kept resetting it: a stream
  that sent only metadata never reached the first-audio deadline.
- A wait for first audio and a gap mid-phrase were one timeout with one meaning.
- When the consumer stopped the generator (Stop / interruption), the inner edge-tts stream was not
  closed explicitly; it was left to garbage collection.
- A local fallback that raised stopped the reply with an exception instead of an honest
  text-only result.

No CI run happened on `28a3c23` alone (the tests import names that did not exist before:
`FirstAudioTimeout`, `StallTimeout`, `LocalReplayFrame`, `on_speech_failed`, `replay_speech`), so
there is no "failed before" count; they could not pass on the old code.

## Fix

- `voice/edge.py` `EdgeVoice.stream`: one deadline, `FIRST_AUDIO_TIMEOUT` (4.5 s) from the request,
  reset to `GAP_TIMEOUT` (4.5 s) only by nonempty audio; metadata does not move it. The two cases
  raise `FirstAudioTimeout` or `StallTimeout`. The edge-tts stream is closed on every exit
  (`aclosing`).
- `EdgeFirst.run_tts` (automatic mode): no audio yet (timeout, error, empty stream) → the local
  voice speaks the same text once. Audio already played → nothing is repeated; the rest of that
  context stays local, one sanitized failure (`stall`, `timeout`, `no_audio`, `error`) is reported
  with `replay=True`. Forced online mode keeps its error frame (now with the category). Local
  contexts are a bounded set (last 64) instead of one id, so a later healthy context uses the online
  voice again. A failing local voice gives `local_failed`, no retry, no loop; the answer stays
  written. Logs carry the category only, never text.
- `voice/reply_cache.py`: a phrase is saved only when `phrase_complete` is true, so a cut or stopped
  phrase is in neither the memory nor the disk cache. Inner generators are closed with `aclosing`.
- `voice/engine.py`: `_on_speech_failed` keeps the cut phrase's text in memory only, for the current
  turn only, and tells the window `{"type": "speech_failed", "category", "replay"}` (no text).
  `replay_speech()` pushes a `LocalReplayFrame` (a `TTSSpeakFrame`, not added to the context): no
  transcript, no model request, no tool, no yes is sent again. A new turn, a new reply or Stop clears
  it (`replay_gone`).
- `ui/app.py` `Api.replay_speech`; `ui/web/app.js` puts a "Say it again" button (a real `<button>`,
  so Tab/Enter work) on the last answer's meta line, or "The voice failed here, so this answer is only
  written." when the local voice failed; `ui/web/style.css` styles it.
- CLAUDE.md: short note on the contract.

## Files edited

voice/edge.py, voice/engine.py, voice/reply_cache.py, ui/app.py, ui/web/app.js, ui/web/style.css,
CLAUDE.md; new tests/test_speech_recovery.py. No existing test was changed or removed
(`tests/test_edge_tts.py`'s "a failure after audio does not repeat the sentence" still passes).

## Tests and results

New `tests/test_speech_recovery.py` (24 tests): one frame then timeout (no repeat, one failure,
next phrase local), timeout / error / empty stream before audio (local once, right category),
normal completion, forced online partial and before-audio errors, failed local fallback (text only,
no loop), healthy next reply goes online again, Stop before audio (no fallback, stream closed),
stop after the first frame (stream closed, not complete), cut and stopped common phrases kept out
of both caches and cached again when healthy, replay frame spoken locally only, stream-level checks
with a fake edge-tts (metadata does not hold off the first-audio deadline, gap after audio,
empty stream), engine: offer event without text, replay twice → one local frame and no new
transcript/model/tool request, a new turn or Stop clears it, a failure from an older turn offers
nothing, window code has the handlers and `Api.replay_speech` exists.

CI (GitHub Actions, Ubuntu, Python 3.13, `ruff check .` + whole suite including slow tests):
- run 49603796603 on `c9d8b54`: ruff 2 errors in the new test file (import order, `isinstance`
  merge); tests did not run.
- run 49604326595 on `b7df3bc`: ruff "All checks passed!"; 1 failed, 1466 passed: the stop test
  showed the inner edge stream was not closed through the reply cache's pass-through. Fixed in
  `9de2bcb`.
- run 49605592873 on `9de2bcb`: ruff "All checks passed!"; pytest 1467 passed, 37 skipped,
  1 deselected, 0 failed (Phase 04 ended at 1443; +24 from the new file).

Locally only `py_compile` and `git diff --check`; the project's packages are not installed in this
cloud session.

## Before / after (scripted streams, not Victor's data; 1 run each)

| Case | Before | After |
|---|---|---|
| One frame, then timeout | phrase cut, nothing offered, could be cached | 1 failure `stall`, "Say it again" offered, not cached, later phrases local |
| Empty stream | silence | local voice speaks it once (`no_audio`) |
| Metadata only | timeout never reached | `FirstAudioTimeout` at the deadline, local once |
| Stop after first frame | inner stream left open | stream closed (count 1), phrase not complete |
| Replay pressed twice | — | one local phrase, 0 new model/tool/transcript frames |
| Local voice fails too | exception | text only, `local_failed`, 1 report |

## Not run (needs the Windows PC)

- The phase's PowerShell commands: `pytest tests/test_edge_tts.py tests/test_reply_cache.py
  tests/test_interrupt.py tests/test_local_delivery.py tests/test_whole_engine.py`,
  `ruff check --no-cache brain core plugins voice ui tests scripts`, `git diff --check`. The same
  files (plus the new one) ran in CI on Linux; `git diff --check` ran here.
- Real edge-tts over the network, real Kokoro/Piper fallback timing, and pressing "Say it again" in
  the pywebview window on Windows.
- Updating the app on Victor's desktop: the desktop is not connected to this project.

## Remaining risks

- After a cut, Pipecat may still count the cut phrase's text as spoken (its `TTSTextFrame` follows
  the audio), so the assistant context and "words spoken" can include words that were not heard.
- The replayed text goes through the text transforms again; they look idempotent, not proven.
- Speech of an announcement during a turn maps to the current turn, so its failure could offer a
  replay on that turn.
- The 4.5 s deadlines are carried over, not tuned on the real PC.

## Rollback

Revert `9de2bcb`, `b7df3bc`, `c9d8b54` (and `28a3c23` for the tests) on `main`. To keep only the
safe part: in `ui/web/app.js` drop the `speech_failed` handler (no button), which leaves the
pre-audio fallback and the no-repeat behaviour as they are.

## Next dependency

Phase 06 (bounded voice caching) can rely on `phrase_complete` as the only "safe to cache" signal
and on `aclosing` in the reply cache. Victor's desktop still needs the pull/update after the phases.
