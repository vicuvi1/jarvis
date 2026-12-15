# Final review of phases 08-13

Reviewer: a separate agent that wrote none of the phase code. Date: 2026-12-15.

## Scope

Every change on `main` from `829a855` (the commit before Phase 08) to `e1ffcc1` (Phase 13 merged):
`git diff 829a855 e1ffcc1`, 96 files, merged in the order 11, 08, 09, 10, 12, 13 (one merge commit
each). Code, tests, CLAUDE.md, the data map and the six phase reports. The screenshots were not
re-judged.

## Method

- Read the plan's text for phases 08-13 (`documentation/phases/plan/ALL-PHASES.md`) and checked the
  code against its acceptance criteria instead of the reports.
- Read the whole code diff: `brain/pipeline.py`, `brain/router.py`, `brain/romanian.py`,
  `core/{approvals,baseline,build,db,failures,numbers,retention,settings,turns,work}.py`, the clock,
  system and timers plugins, `voice/{engine,errors,speech,edge}.py`, `ui/app.py`, `jarvis.spec` and the
  JS/HTML/CSS (`app.js`, `stage.js`, `activity.js`, `settings.js`, `index.html`, `style.css`,
  `signal.css`), plus the new and changed tests.
- Probed suspicious paths directly (the confirm words in `brain/confirm.py`, spoken numbers, the
  phrase aggregator with prices, initials, dates and Romanian text, the Romanian patterns, Pipecat
  1.18's TTS context ids) and wrote a failing test before each fix.
- Linux container only: no Windows, microphone, speakers, Chromium-in-pywebview, accounts or real
  talk log.

## Findings fixed

### 1. A spoken decline was no longer a "no" while an approval waited (High)

- Where: `brain/pipeline.py` `answer_waiting` / `words_left` (Phase 10 added `STOP_SOMETHING`).
- Scenario: Jarvis asks "Send the email to Dana? Say yes or no." The user says "Cancel, I changed
  my mind" (or "Cancel the whole thing", "Cancel everything", "Stop, forget it", "Stop, never do
  that", "Cancel, not now"). Phase 10 made "stop/cancel + words" pass the approval by so that "stop
  the timer" works as a command; these declining sentences also passed by. They went to Claude, the
  approval stayed open, nothing called `declined`, and Claude could answer "Okay, cancelled" while
  the send still waited. A bare "yes" in the next 60 s (to anything) would then have sent the email.
  Before Phase 10 all of them were a "no" (`is_no`).
- Fix: `DECLINING` (mind, never, not, don't, forget, everything, whole, nothing, or "all"/"it all"
  alone) makes `words_left` false, so these stay a no. "Stop the timer" and "Cancel all the timers"
  are still commands that leave the email waiting.
- Tests: `tests/test_stop_reliability.py` `test_a_stop_or_cancel_that_declines_is_still_a_no`
  (7 sentences, failed 6/6 on `e1ffcc1` before "Cancel it all" was added) and
  `test_stop_all_the_timers_is_still_a_command_while_a_yes_waits`; the Phase 10 tests for
  "Stop the timer." and "Cancel it." / "Cancel the email." still pass.
- Commits: `a4b1734` (failing test), `310f43c` (fix), `2822e79` ("all the timers" stays a command).
  CLAUDE.md's Stop paragraph names the rule.

## Checked and found fine

- Approval paths: the Phase 08 politeness pass (`without_courtesy`) can reach a "confirm" intent,
  but `Router.answer` still asks for it (volume, mute, stop the timer); `answer_several` still joins
  only safe intents; negated and compound volume sentences ask nothing (tests in
  `test_routing_phase08.py`). Spoken numbers (`NUMBER_WORDS`) always parse (`spoken_number`
  never returns None for a matched word, 0-99). Timer lengths in the wrong order return None before
  a timer starts.
- Echo / quoted yes: a voice-opened turn over Jarvis's speech carries `over_speech` and can never
  approve; the key and the button still can; a "no" over speech still declines (safe direction).
  `over_speech` is reset on every transcript frame and `RouterProcessor.handle` has no other caller.
- Stop: `stopped_contexts` snapshots Pipecat context ids, which are fresh UUIDs per LLM turn and per
  `TTSSpeakFrame` in Pipecat 1.18 (`create_context_id`), so later replies are not dropped; the
  "Okay, I won't." after a declined approval gets a new context and still plays. A tool that was
  running when the user talked over Jarvis becomes "unknown" / work "uncertain", never "not done".
- Noise recovery never sends a second model request (`_go_on`); stale "nothing heard" results are
  ignored by turn number; a missing transcript still ends in the 'Didn't catch that' timeout.
- Retention: a new profile records nothing (no settings row is written before `settle_recordings`
  runs: `connect()` and the migrations never touch `settings`); upgrades keep explicit choices and
  absent = on + asked. Switches never delete; deletion is planned with a token (count + newest) and
  refused when anything changed; the recordings scope only unlinks `<digits>.wav` files and never
  symlinks; the text scope keeps recordings, timings and `history`. The core connection is in
  autocommit, so `PRAGMA wal_checkpoint(TRUNCATE)` after the update is not inside a transaction.
- Private mode: `remember()` and the TurnLog skip private turns; the rest, replay and reply are
  cleared on both switches; warming never runs in private.
- Merge points: `CORE_STEPS` ends `add_tool_call_reasons, add_text_kept, add_speech_chunking`
  (the order main applied them, 11 before 09); `core/baseline.py` fixtures know both new columns;
  `DEFAULTS` has `speech_chunking`, `keep_recordings` (False), `recordings_asked`, `keep_history`;
  `speech_chunking` is not in `NO_RESTART`/`LIVE`, so changing it rebuilds the voice as it must;
  `keep_history`/`keep_recordings` are set through their own API calls, not `save_settings`. The JS
  files edited by 09, 11 and 12 contain all three phases' handlers; app.js declares its new globals
  before any top-level code calls `refreshStageActivity` (no TDZ error; the desktop tests listen for
  page errors), and none of them is a pywebview global name. No new endless animation (page rests).
- Plugins still never import Pipecat. Romanian patterns catch none of the English corpus (Phase 08
  test) and the new `TELL` prefix is Romanian only.
- `jarvis.spec` imports `core.build`: works because `build.ps1` runs `python -m PyInstaller` from
  the project folder and the release workflow installs the project editable; the BUILD file lands in
  `_MEIPASS`, which `build_id()` reads first.
- `PhraseAggregator` (opt-in): no cut inside "$1,299.99", "9:30", "J. R. R.", "Tuesday,
  December 22," or Romanian diacritics; a short reply is flushed once.
- Existing tests changed by the phases (`test_natural_talk`, `test_replies`, `test_work`,
  `test_engine`, `test_offline`, `check_signal`) were replaced with stricter checks of the new
  contract, not loosened.

## Found but not fixed (low severity)

- "Ask again" after a failed **safe write** (`google__gmail_draft` on a timeout or a dropped
  connection, reason `timeout`/`offline`) resends the request, which can make a second draft. The
  window only offers it when no step succeeded or asked for a yes, and confirm tools always ask, so
  the worst case is a duplicate draft. A fix needs a "this tool writes" flag the window doesn't have.
- "Delete talk log text" while a turn is still open: the TurnLog writes that one turn's words back
  when it saves (it keeps them in memory). Deleting while talking is unlikely; left as is.
- `warm_phrases` (opt-in candidate only) restores `from_cache`/`fallback` on the TTS when it stops;
  if a real turn started in the same moment its latency details could be the warm-up's.
- `documentation/phases/phase-09-listening/listening-key.md` sits next to the blind score sheet.
  It says "open only after scoring"; move it away before a real listening test.
- Any engine error event that is not a turn's (a plugin problem) sets the window's outcome to
  "Something went wrong" until the next turn begins.

## Tests

- Before (`e1ffcc1`): 2110 passed, 37 skipped, 1 deselected.
- After (this review): 2118 passed, 37 skipped, 1 deselected (+8: the seven declining sentences and "cancel all the timers").
- `ruff check .`: all checks passed. `git diff --check`: clean.

## Only checkable on Victor's Windows PC

- Everything with real sound: the Stop matrix (webcam mic + speakers, Bose headphones,
  push-to-talk; 20 stops and 20 uninterrupted answers each), echo never approving with real
  speakers, late edge-tts chunks after Stop, and hands-free after sleep or a device change.
- Whether "cancel, I changed my mind" and the other declining sentences are heard as written by
  Parakeet on the webcam mic.
- The opt-in `first_clause` chunking with real edge-tts timings and the blind listening sheet.
- The desktop states in the real pywebview window at 125 % / 150 % scale, keyboard focus with
  native controls, screen-reader announcements and idle CPU.
- The recordings question and both delete buttons against a copy of the real profile (never the
  real one), and the upgrade of the real `jarvis.db`.
- Building `Jarvis.exe` with `build.ps1`, checking its BUILD file and running it beside the
  installed app without replacing it.
