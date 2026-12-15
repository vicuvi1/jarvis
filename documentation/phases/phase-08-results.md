# Phase 08 of 13: Make common requests fast without misrouting them (results)

Date: 2026-12-15. Done in a Linux cloud session on the GitHub repository, not on the Windows PC.

## Source revision

- Start: `main` at `829a855` (phase plan for 08-13), clean working tree, branch `phase-08`.
- `685c834`: corpus, harness, comparison script and regression tests, committed before any
  router or plugin change (10 of the new tests failed on the old code, 16 passed).
- `ce72369`: the fix (plus one corrected assertion in the new tests, below). Then this report.
- No talk log, mistakes table, recordings, microphone, speakers or Windows were used. Every
  sentence is synthetic; every action ran against fakes (temporary database, fake speakers that
  count writes, a fake media player that counts calls, in-memory keyring, no Windows tasks).
- Phase 11 runs in parallel; this phase did not touch `core/turns.py`, `ui/app.py` or
  `settings.js`.

## 1. Inventory: patterns and precedence

116 intents in 31 plugins (19 "confirm", 12 `quick`). For each sentence the order is
(`brain/pipeline.py` `RouterProcessor.handle`, then `brain/router.py` `Router.answer`):

1. private mode (only "stop") → the alarm's `on_heard` → open approvals (yes/no/named) →
   `is_stop` (whole sentence only asks for quiet) → "go on" → Romanian (language switch,
   time/date, `translate` to the English command) → conversation repairs → `needs_no_answer`
   → navigation → model commands / "spend $N" / "think harder".
2. `Router.answer`: weather follow-up; `manager.match(text)` (plugins in folder order, first
   intent whose pattern fully matches wins); `safe_match(without_small_words(text))` ("uh, okay,
   so, now, yes, and..." removed, "safe" intents only); **new:**
   `manager.match(without_courtesy(text))`; `fix_sound_alikes`; `answer_several` (every part
   must be a "safe" and `quick` intent, checked before any part runs).
3. If nothing matched: once more without a leading "no, I meant"; then the AI.

Gaps found with synthetic probes (not from the real history, which was not reachable): the
safe-only small-words pass meant any politeness ("please", "can you", "Jarvis,") on a "confirm"
intent (volume, stop the timer) went to the AI; "now" in the small words also ate "right now,
please"; no "day of the week", "current time", "do you know what time it is"; no two-unit or
"and a half" timer lengths, no "put a timer on"; "time left" needed the exact "how much time is
left"; volume had no spoken numbers, no "turn the volume to N", no "a little", and "tell me the
volume" went to the AI. No new shortcut duplicates a plugin pattern: every change extends the
owning plugin, plus one focused normalization function in the router.

## 2. Corpus (`tests/fixtures/routing_corpus.json`, `routing-corpus-1`)

132 synthetic sentences. Five intents (time, date, set a timer, time left, volume) plus 13
compound/safety sentences. Per intent, the `dev` split (used to write the patterns) has 5-10
positives, 5-6 near misses and 2 ambiguous sentences; the `eval` split (written at the same
time, run for the first time only after the fix was finished, not used to tune) has 3-5
positives, 3 near misses and 2 ambiguous. They cover punctuation, politeness, the name first,
Romanian, spoken numbers, negation ("Don't turn the volume up", "Never set a timer..."),
follow-ups without context ("What about the time?", "Which day?") and quoted commands.
Every item has a stable id, the expected route (instant, confirm, ai, stop, clarify) and,
for actions, the expected target (handler, timer seconds, tool and volume level).

Limitation: the same agent wrote both splits, so `eval` is held out from tuning but not blind.
The real test is the user's own phrasing (see "Not run").

## 3. Fix

- `brain/router.py`: `without_courtesy()` removes only "hey", "Jarvis", "uh", "um", "please",
  "can/could/would/will you" at the start and "please", "for me", "Jarvis" at the end. Never
  "okay", "yes", "no", "and", "so" or "now" (they can change the meaning), so it may also match
  a "confirm" intent, which still asks. `answer_several` is unchanged: only "safe" quick intents
  are joined, so volume and mute are still never part of a compound.
- `plugins/clock/plugin.py`: "what's the current/exact time", "do you know / tell me what time
  it is", "(tell me the) current time"; "what/which day (of the week) is it (today)", "what date
  is it (today)", "do you know what day/date it is", "what's the current date".
- `plugins/timers/plugin.py`: "set/start/put/make a timer (on) for"; `TIMER_LENGTH` adds
  "X hours and Y minutes", "X minutes and Y seconds" and "... and a half" to timer lengths only
  (not reminders). A second length that is not smaller ("10 minutes and 5 minutes") makes the
  handler return None before anything is stored, so the AI gets it untouched. Time left: "how
  much longer / more time (is there) on the timer", "(what's the) time left/remaining on the
  timer", "how long until the timer goes off/rings/ends/is done".
- `plugins/system/plugin.py`: "turn it up/down", "volume up/down" etc. with "a bit / a little /
  slightly"; "a bit louder/quieter"; "set/turn/change/put (the) volume (up/down) to N" where N
  is digits or 0-99 in words (`core/numbers.py` `NUMBER_WORDS`, read by `spoken_number`); "volume
  up 5" (no "to") is not matched. Reading: "tell me / what's the (current) volume (level)". All
  changes stay "confirm" with the device and starting level bound to the question (Phase 02/03).
- `brain/romanian.py`: "spune-mi" / "îmi spui" before and "te rog" after time and date; "cât
  (timp) mai are cronometrul/timerul" → time left. Every new pattern needs Romanian words; a test
  runs every English corpus sentence through `translate` and `time_or_date` (all None).
- `CLAUDE.md`: the request-flow line names the new step.
- `scripts/routing_compare.py` (new) and `tests/routing_harness.py` (new): the comparison table.

## 4. Compound commands and counters (`tests/test_routing_phase08.py`, 26 tests)

- "Stop talking" → stop, no question, timers untouched; "Stop the timer" / "Can you stop the
  timer?" → the cancel question only; the timer goes only after "yes".
- "Tell me the volume" → read (0 speaker writes, `system.say_volume` ran once); "Turn it up" →
  question, 0 writes; "Tell me the volume and turn it up" → AI, 0 writes, no question.
- Quoted commands inside a question (`Say "set a timer for 5 minutes"`, `What does "volume up"
  mean?`, `How do I say "what time is it" in French?`, `Is "pause the music" a command?`) → AI,
  no handler ran, no timer, no media call.
- Negations and volume compounds ("No, don't turn it up", "Please don't turn the volume up",
  "Okay, don't mute", "Can you not mute?", "Next song and turn up the volume please") → AI, no
  question, 0 writes, 0 media calls.
- Six polite volume requests ask the exact level, write once after "yes" (counter = 1), and a
  second "yes" writes nothing more.
- Model fallback never repeats an action: "Pause the music and next song" runs each once; if the
  first part declines (handler returns None) the second never runs and the AI gets the sentence;
  if the second declines after the first ran, the AI is not called. "No, I meant pause the music
  and next song" runs each part once.
- New timer positives add exactly one row each; "10 minutes and 5 minutes" adds none.

Superseded assertion: none of the existing tests changed. In the new test file one assertion
written before the fix was wrong (it expected a stray second "yes" to be handled locally; with
nothing waiting it goes to the AI). It now only checks that the speaker write counter stays at 1.

## 5. Old vs new on the same corpus

`python scripts/routing_compare.py --split <dev|eval|all> --against old.json`, where `old.json`
came from the same harness and corpus on the code of `685c834` (= `829a855` plus the tests).
"Answered locally" includes confirm questions. "Unneeded AI call": an action/stop sentence that
went to the AI. "False action": a change made (timer row, speaker write, media call) or a yes/no
question opened where none was expected, or with the wrong target.

Reserved evaluation split (50 sentences, run once after the fix):

| kind | n | correct route | correct target | false action | clarification | unneeded AI call | caught locally but meant for AI |
|---|---|---|---|---|---|---|---|
| positive | 22 | 4/22 → 20/22 | 4/22 → 20/22 | 0/22 → 0/22 | 0/22 → 0/22 | 18/22 → 2/22 | 0/22 → 0/22 |
| near miss | 15 | 15/15 → 15/15 | - | 0/15 → 0/15 | 0/15 → 0/15 | 0/15 → 0/15 | 0/15 → 0/15 |
| ambiguous | 10 | 10/10 → 10/10 | - | 0/10 → 0/10 | 0/10 → 0/10 | 0/10 → 0/10 | 0/10 → 0/10 |
| compound/safety | 3 | 3/3 → 3/3 | 1/1 → 1/1 | 0/3 → 0/3 | 0/3 → 0/3 | 0/3 → 0/3 | 0/3 → 0/3 |

The two eval misses go to the AI (no action, no question): "How much longer does the timer
have?" and "How much time remains on the timer?". They were left unfixed on purpose so the
evaluation stays honest; add them to `dev` first if they matter.

Development split (82): positives 8/34 → 34/34, near misses 28/28 → 28/28, ambiguous 10/10 →
10/10, compound/safety 9/10 → 10/10; false actions 0/82 → 0/82.

Whole corpus by intent (132):

| intent | n | correct route | correct target | false action | unneeded AI call | answered locally |
|---|---|---|---|---|---|---|
| time | 24 | 16/24 → 24/24 | 3/11 → 11/11 | 0/24 → 0/24 | 8/24 → 0/24 | 3/24 → 11/24 |
| date | 21 | 13/21 → 21/21 | 1/9 → 9/9 | 0/21 → 0/21 | 8/21 → 0/21 | 1/21 → 9/21 |
| set a timer | 24 | 18/24 → 24/24 | 5/11 → 11/11 | 0/24 → 0/24 | 6/24 → 0/24 | 5/24 → 11/24 |
| time left | 22 | 14/22 → 20/22 | 2/10 → 8/10 | 0/22 → 0/22 | 8/22 → 2/22 | 2/22 → 8/22 |
| volume | 28 | 14/28 → 28/28 | 1/15 → 15/15 | 0/28 → 0/28 | 14/28 → 0/28 | 1/28 → 15/28 |
| compound/safety | 13 | 12/13 → 13/13 | 4/5 → 5/5 | 0/13 → 0/13 | 1/13 → 0/13 | 4/13 → 5/13 |

Clarifications: 0/132 before and after (no ambiguous sentence was turned into a local question;
they all stay with the AI). The higher local share is not the justification: the gain is
44/56 → 2/56 unneeded AI calls on positives with 0/63 false actions on near misses and
ambiguous sentences, before and after.

Time (this Linux container, fake tools, medians over each group): routing (`handle` minus the
time inside plugin handlers) 0.20 ms → 0.10 ms for positives (they now match in an earlier
pass) and 0.20 → 0.24 ms for near misses (one more full-match pass); handler ("tool") time
0.01-0.22 ms with fakes. Speech start and real tool delay were not measured: they need the
voice and devices on the PC. For an AI-routed sentence the model time is not in these numbers.

## 6. Model settings and prompt caching (inspected, nothing changed)

- Voice model `claude-haiku-5-5` via Pipecat `AnthropicLLMService` (`voice/speech.py`
  `make_llm`): `enable_prompt_caching=True`, `system_prompt_cache_ttl="1h"`, `effort=None` and
  thinking disabled for everyday turns; Sonnet/Opus upgrades switch thinking to adaptive with
  `drop_block` (`brain/pipeline.py` `select_model`).
- The cached prefix is tools + system prompt; plugin data is appended at the end of the system
  prompt and only re-sent when it changes; the `[Now: ...]` note is in the user message, so
  the clock does not break the cache. The tool list is fixed per engine start.
- Measured offline on a fresh profile: 111 tools sent to the voice model (≈ 42,000 characters
  of schema, roughly 10,500 tokens by the 4-characters rule) and a ≈ 7,300-character voice
  prompt. Google, to-do, Telegram, coding and phone tools are left out here because they are not
  set up; on the PC the list is longer.
- No smaller-tool-list experiment was run: it needs the real API and paid calls. Proposal for a
  separate, later experiment (kept apart from deterministic routing): compare first-token time
  and cache-read tokens from the `usage` table for the full list vs. a list without tools that
  are rarely used by voice, keeping `tasks__start` as the fallback for missing capabilities and
  every "confirm" rule in the bridge unchanged.

## Commands and results

| Command | Result |
|---|---|
| `pytest tests/test_routing_phase08.py` on the old code (`685c834`) | 10 failed, 16 passed |
| same, after the fix | 26 passed |
| `pytest tests/test_routing_phase08.py tests/test_brain.py tests/test_natural_talk.py tests/test_follow_up.py tests/test_corrections.py tests/test_romanian.py tests/test_approvals.py tests/test_baseline_corpus.py tests/test_first_plugins.py tests/test_approval_paths.py` | 337 passed, 3 skipped |
| full suite `pytest -m "not needs_models and not needs_hardware and not network"` before (`829a855`, from the brief) | 1557 passed, 37 skipped, 1 deselected |
| full suite after | 1583 passed, 37 skipped, 1 deselected, 0 failed (+26 new) |
| `ruff check .` | All checks passed! |
| `git diff --check` | clean |

Phase 01's baseline corpus (`tests/test_baseline_corpus.py`) still routes 30/30.

## Verified, untested

- Verified here (fakes only): routes, targets and change counters for all 132 sentences; no
  false action before or after; confirm rules for volume, mute and timer cancel unchanged;
  Romanian patterns never catch the English corpus.
- Not run (needs the Windows PC; nothing here is claimed as passed there):
  - The phase's PowerShell commands in the app's venv:
    `& $py -B -m pytest -p no:cacheprovider -q tests/test_brain.py tests/test_natural_talk.py tests/test_follow_up.py tests/test_corrections.py tests/test_romanian.py tests/test_approvals.py tests/test_routing_phase08.py --tb=short`,
    `.\.venv\Scripts\ruff.exe check --no-cache brain core plugins voice ui tests scripts`,
    `git diff --check`, then `python scripts/routing_compare.py --failures`.
  - Whether the user's own phrasings (the five automatic "could be instant" flags in the mistakes
    table) are covered: run `python scripts/mistakes.py` and compare its "instant" suggestions
    with the corpus; add any real phrasing as a synthetic sentence to `dev` first.
  - Real speakers, real media keys, speech start time and real STT transcripts (e.g. whether
    Parakeet writes "thirty" or "30").

## Remaining risks

- `without_courtesy` makes polite forms of every "confirm" intent reach its question ("Will you
  lock the computer?" now asks "Lock the computer?"). Nothing runs without the yes, but a
  question may be asked where the user only wondered aloud.
- "How much longer does the timer have?" and "...remains on the timer?" still go to the AI.
- Timings are container timings with fake tools; they show relative cost only.

## Rollback

- Remove only the rule that causes a false match (each is one pattern line in its plugin, or the
  one `without_courtesy` line in `Router.answer`). Keep the corpus, the harness, the counters'
  tests and the existing fallback to the AI. Whole phase: revert `ce72369`; the tests commit can
  stay (its new tests would then fail).

## Next dependency

Phase 09 (speech benchmark) does not depend on this change. Before relying on these numbers on
the PC, run the commands under "Not run" and add the user's real misses to the corpus.
