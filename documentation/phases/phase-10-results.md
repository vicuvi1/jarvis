# Phase 10 of 13: Make Stop, echo handling and listening reliable (results)

Date: 2026-12-15. Done in a Linux cloud session on the GitHub repository, not on the Windows PC.

## Summary

- **Five real defects found with deterministic tests and fixed** (below): a late "nothing heard"
  from an older recording could restart speech over the user's Stop; a noise while Claude was
  thinking or writing sent a second model request; a "yes" heard by voice while Jarvis was still
  speaking could approve a waiting high-impact action (it may be Jarvis's own voice); "stop the
  timer" while a yes waited was taken as "no" to that question; talking over Jarvis while a tool
  ran showed the step as "Not done" although it may have run.
- **Thresholds unchanged.** No test exposed a threshold problem and there is no real measurement,
  so `MAX_LOST_DB`, the VAD settings, `SHORT_PAUSE_SECS`, `FALSE_CUTS_ALLOWED` and the
  `interruption_stop` list are as before. The real-room matrix is prepared, blank:
  `documentation/phases/phase-10-listening/stop-matrix.md`. **No live result exists.**
- Context-only sound-alike handling is unchanged ("Okay, it's not" is a Stop only while it cuts
  Jarvis off); no global recognition rule was widened.

## Source revision

- Start: `main` at `ebf008d` (phases 08, 09 and 11 merged), clean tree, branch `phase-10`.
- Commits: regression tests first (`tests/test_stop_reliability.py` plus three superseded
  assertions), then the fix, then this report and the blank matrix. Hashes are in the hand-off.
- No Windows checkout, microphone, speakers, headphones, voice models, network voice, Claude or the
  user's talk log was used. Every sentence and audio frame is synthetic.

## 1. States and transitions

Status values the window gets are `idle`, `listening`, `thinking`, `speaking` (and `loading`).
Awaiting approval, interrupted and muted are flags beside them.

| From | Event | To | What else happens |
|---|---|---|---|
| idle | key press / name / follow-up or open-conversation voice | listening | `_begin_input`: turn number +1 |
| listening | turn ends with speech | thinking | recording number queued (`waiting_for_words`), transcript timeout armed |
| listening | turn ends too short / no words | idle, or speaking again | recovery only if the turn cut Jarvis off by voice (below) |
| thinking | instant reply / model text | speaking | `played_by` = instant / question / model |
| thinking or speaking | user talks (key, or voice with barge-in) | listening (interrupted) | interruption broadcast by whoever opened the turn; `cut` event says what was playing |
| speaking | reply played to the end | idle (+ follow-up window) | |
| any | approval opened | same status, awaiting approval | spoken question; inbox keeps it until yes/no/expiry |
| any | mute | same status, muted | gate drops all mic audio; a held turn ends |
| interrupted | words: Stop | idle | see "Stop" below |
| interrupted | words: backchannel ("mm-hmm") | speaking | the unspoken rest, or Claude asked to go on (real words) |
| interrupted | words: anything else | thinking | a new command |
| interrupted | no words (cough, door, echo that slipped through) | speaking or idle | only already-written text resumes; never a model or tool call |

Who started playback (`played_by`, sent with each `cut` event): `model`, `instant`, `question`
(the approval question), `announcement` (timer, reminder, job), `recovery` (resume after a noise or
"mm-hmm"), `replay` ("Say it again"). Phase 09's warming never plays anything.

What the room can produce, and how each is told apart:

| Sound | Where it is decided | Result |
|---|---|---|
| speaker echo of Jarvis | gate: echo canceller lost > 14 dB, VAD, profile floor | no turn opens |
| echo that still opens a turn, or background noise | STT finds no words | resume written text only (max 2 per reply) |
| echo that becomes words ("yes") | engine marks the turn `over_speech` | can stop Jarvis, can never approve |
| backchannel | `is_backchannel`, only over speech, only with no approval open | goes on |
| real Stop | `is_stop` (whole sentence), `interruption_stop` only over speech | silent, invalidates late audio |
| new command ("stop the timer") | router | normal command; a waiting yes stays open |

## 2. Reproduced behaviour (before)

New tests on the old code (with the two new constant names added so the file could load): 17
failed, 123 passed (of the four files). The defects:

1. **Stale recovery restarted speech after Stop.** A noise cut Jarvis off and its recording went
   to recognition; before the empty result came back the user started "stop". The old
   `_on_nothing_heard` resumed the unspoken rest anyway, after the Stop turn's interruption, so
   Jarvis talked over the Stop (`test_a_late_nothing_heard_from_an_older_turn_never_restarts_speech`).
2. **A noise issued a second model request.** While Claude had not written anything yet the engine
   sent `LLMRunFrame`; during the written part it sent `WRITE_AGAIN_NOTE` with `run_llm=True`.
   A second request can call a tool again (two tests, plus the superseded ones below).
3. **Echo could approve.** With "Send the email to Dana...? Say yes or no." waiting, "Yes.",
   "Yeah." or "Okay." heard by voice *over that question* ran the action. Whether it was the user or
   Jarvis's own voice cannot be told from the transcript (3 parametrized cases + 1).
4. **"Stop the timer" answered the email question.** `is_no` matches a leading "stop"/"cancel", so
   the waiting approval was declined ("Okay, I won't.") and the timer was not touched.
5. **"Not done" for a step that may have run.** Talking over Jarvis while a tool ran finished the
   work as `cancelled`, the step `stopped` ("Not done"). Pipecat cancels the tool's task on the
   interruption, but the action (an email, a timer) may already have happened.

Also missing before (new behaviour, tests fail for the missing piece): audio of a stopped reply
that arrives late was not dropped by the engine (`stopped_contexts`); the router did not interrupt
again on Stop; a failed warm-up phrase (phase 09) offered "Say it again" for the current turn; cut
events did not say what was playing.

Already right, now proved: every stop phrase in every state is silent and sends nothing to Claude;
"Okay, it's not" is a Stop only when it cuts Jarvis off (key or voice) and a normal sentence
otherwise; "still"/"stove"/"okay, stop" leave a waiting question open, a plain "Stop" is a no;
quoted or unfinished yeses ("He said yes", "Say yes or no", "Yes, but", "Okay, so", "The email says
yes, approved") never approve; a corrected transcript never approves; a cough never approves; the
replay is forgotten at Stop and "go on" gives the cut rest once; muted, the gate opens nothing;
leftover echo (30 dB lost) opens no turn while the user (4 dB) does; a slow instant reply still on
its way when the user says Stop is cancelled by the Stop turn's interruption (Pipecat cancels the
router's work in progress); false cuts stop at two per reply and the next turn resets them.

## 3. Fix

- `voice/engine.py`
  - Turn numbers: `_begin_input` counts turns (`inputs`); each recording sent to recognition
    queues its turn number (`waiting_for_words`, from `_after_turn` and `_after_dictation`;
    popped by `_on_heard` and `_on_nothing_heard`). A "nothing heard" for a recording older than
    the newest turn does nothing (`_nothing_heard` is the old body). Cleared on the transcript
    timeout and on restart, so a lost result cannot shift the queue for long; if it does, the
    safe side wins (no resume).
  - `_go_on` after a noise: speaks only the already-written unspoken rest; if Claude had not
    written yet or the written part was cut, it sends nothing and tells the window
    `NOISE_CUT_ANSWER` ("A noise cut off my answer. Please ask again."). "Mm-hmm" (real words)
    keeps both recoveries.
  - Stop: `_drop_stopped_speech` puts every speech request made so far in `stopped_contexts`;
    `_on_audio` returns False for their audio, so the tap drops late network chunks, cached clips
    and queued frames of what was stopped. Called on an `is_stop` transcript and when the router
    handled a Stop. New requests (a timer after the Stop) play.
  - `over_speech`: a transcript from a voice-opened turn that interrupted Jarvis's speech is marked;
    the router never takes it as a yes. The talk key, the window button and a yes after Jarvis
    finished still approve.
  - `_stop_work`: running steps become `unknown` and the work `uncertain` with "Interrupted while a
    step was running: it may have finished. Check before asking again." Without a running step it
    is `cancelled` as before.
  - `played_by` on the `cut` audio event; failures of warm-up contexts (`WARM_CONTEXT`) ignored.
- `brain/pipeline.py`: `interrupt_on_stop` (set by the engine) makes the router interrupt once more
  after a Stop (playback only; background jobs are not touched and no tool is called);
  `YES_OVER_SPEECH` reply ("I didn't take that as a yes because I was still talking. Say yes again,
  or press Yes."); `STOP_SOMETHING` + `words_left`: "stop/cancel <words>" while a yes waits is a
  command unless the words name what waits ("Cancel the email", "Cancel it" stay a no).
- `voice/speech.py`: `WARM_CONTEXT` for the warm-up context ids.
- `core/work.py` (docstring), `ui/web/app.js` + `ui/web/style.css`: step status `unknown` shown as
  "May have run".
- `CLAUDE.md`: noise bullet updated, one Stop bullet.

Not changed on purpose: thresholds; the `interruption_stop` list and its context rule; a plain
"Stop" still declines a waiting question (and Jarvis says "Okay, I won't."), the other stop words
leave it open; "Stop" by the talk key over speech still counts.

## Files edited

CLAUDE.md, brain/pipeline.py, core/work.py, ui/web/app.js, ui/web/style.css, voice/engine.py,
voice/speech.py; tests: new tests/test_stop_reliability.py, changed tests/test_natural_talk.py,
tests/test_replies.py, tests/test_work.py; new documentation/phases/phase-10-listening/stop-matrix.md
and this report.

Superseded assertions (replaced by stricter ones):
- `test_natural_talk.py::test_a_noise_while_claude_thinks_asks_again_but_not_while_a_tool_runs`
  expected an `LLMRunFrame`; now `..._never_asks_again_nor_while_a_tool_runs`: nothing is sent and
  the window gets `NOISE_CUT_ANSWER`.
- `test_replies.py::test_a_noise_while_writing_makes_claude_write_it_again` expected
  `WRITE_AGAIN_NOTE`; now `..._never_asks_claude_to_write_it_again`: nothing is sent, the note is
  shown, the partial written part is kept for the next question.
- `test_work.py::test_talking_over_it_stops_the_work` expected `cancelled`/`stopped` for running
  steps; now `uncertain`/`unknown`, and `cancelled` with the finished step `ok` when nothing ran.

## 4. Tests and results (Linux, Python 3.13, pipecat-ai 1.18.0)

`tests/test_stop_reliability.py` (60 tests). The matrix it covers (S = silent and nothing sent on,
M = goes to Claude as a sentence, R = only the written rest resumes, N = nothing runs):

| Said | Idle / follow-up | Over Jarvis by voice | Over Jarvis by key | Thinking | Yes waiting, said over the question | Yes waiting, Jarvis quiet |
|---|---|---|---|---|---|---|
| Stop | S | S | S | S | declined, N | declined, N |
| Okay, stop / Still / Stove | S | S | S | S | N, stays open | N, stays open |
| Okay, it's not | M | S | S | M | declined, N | M, N |
| Stop the timer | M | M | M | | N, stays open, M | N, stays open, M |
| Yes / Yeah / Okay | M | "Yes": M; "Yeah", "Okay": backchannel, goes on | | | N, asked to say it again | runs once |
| Yes with the key | | | | | runs once | runs once |
| Quoted / unfinished yes | | | | | | N |
| Cough / no words | idle | R (counts a false cut) | idle | note, N | N | N |

Plus: stale nothing-heard; late audio of a stopped reply dropped and new audio kept; extra
interruption on Stop; the slow instant reply; replay forgotten and "go on" once; warm-up failure
offers nothing; two false cuts then reset by the next turn and by the key; Stop while a tool runs
("may have run", no reply claiming it stopped) and while only talking; Stop calls no tool; cut
events name what was playing; muted gate; echo vs user at the gate; "mm-hmm" during the written
part still asks Claude (real words); "okay, thanks" drops no speech.

| Command | Result |
|---|---|
| new + superseded tests on the old code (constants added) | 17 failed, 123 passed |
| `pytest tests/test_stop_reliability.py` | 60 passed |
| phase list: `test_barge_in test_interrupt test_wake_word test_follow_up test_phase3_audio test_corrections_phase5 test_sound_profiles` + `test_stop_reliability` and the neighbours (`test_natural_talk test_work test_replies test_speech_recovery test_retention test_final_phases test_brain test_approval_paths test_speech_chunking test_engine test_first_plugins test_group_b`) | all passed |
| full suite before (`ebf008d`) | 1986 passed, 37 skipped, 1 deselected |
| full suite after | 2046 passed, 37 skipped, 1 deselected, 0 failed (4 min; +60) |
| `ruff check .` | All checks passed |
| `git diff --check` | clean |

## 5. Before / after (deterministic, faked; not room measurements)

| Case (1 run each) | Before | After |
|---|---|---|
| Noise, then Stop before the noise's result | rest of the reply spoken again | silent |
| Noise while Claude thinks | 1 new model request | 0; window note |
| Noise during the written part | 1 new model request | 0; window note |
| "Yes" by voice over the approval question | action ran (1) | 0 runs; "say yes again" |
| "Stop the timer" while a yes waits | approval declined | approval open; command goes on |
| Talked over a running tool | "Not done" | "May have run" (uncertain) |
| Audio of a stopped context arriving late | played | dropped |

## 6. Manual matrix (not run)

`documentation/phases/phase-10-listening/stop-matrix.md`: webcam mic + speakers, Bose headphones,
push-to-talk control; per setup 20 valid stops and 20 uninterrupted replies, 5 approval trials with
a harmless confirm question, checks after sleep and a device change. Expected events are written
down by the operator before Jarvis's record is read, so missed stops count. Every cell is empty.
**No real-room numbers exist; the 165-171 ms interrupt times from the audit are not reused.**

## Not run (needs the Windows PC)

1. The phase's PowerShell commands in the app's venv (same files ran here):
   `.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q tests/test_barge_in.py tests/test_interrupt.py tests/test_wake_word.py tests/test_follow_up.py tests/test_phase3_audio.py tests/test_corrections_phase5.py tests/test_sound_profiles.py tests/test_stop_reliability.py --tb=short`,
   `.\.venv\Scripts\ruff.exe check --no-cache brain core plugins voice ui tests scripts`, `git diff --check`.
2. The matrix above, with the user's go-ahead, in all three setups.
3. Real echo cancelling (livekit APM), real Silero/Smart Turn, real Parakeet timing, real Pipecat
   output-queue flushing on the PC's audio driver.
4. Seeing "May have run" and the new note in the pywebview window.

## Remaining risks

- A yes said by voice over Jarvis's own question no longer counts; users who answer before the
  question ends must say it again (Jarvis tells them) or use the key or button.
- A noise while Claude is still thinking now loses the answer (the user asks again) instead of a
  silent retry.
- The extra interruption on Stop also reaches the speech recogniser upstream: a new sentence
  already being transcribed at that instant would be cut (the same as any turn opening today).
- A lost recognition result can make the next noise recovery be skipped (safe side) until the
  transcript timeout or a restart clears the queue.
- `stopped_contexts` relies on Pipecat giving every speech request a new context id (true in
  1.18: a new id per turn context after an interruption).
- Backchannels during the written part still ask the model to go on; a misheard echo "okay"
  could do that once (no tool was running, or it would not be offered).

## Rollback

- Behaviour: push-to-talk (`listen_mode` key, barge-in off) is the fallback and needs no code.
- Code: revert the fix commit; keep the tests commit and update the three superseded assertions
  back only if the old behaviour is really wanted. Thresholds were not changed, so there is nothing
  to restore there. Approval and cancellation safeguards from phases 02 and 05 are untouched.

## Next dependency

Run the matrix on the PC before any threshold change; tune one threshold at a time only where it
shows failures. Phase 12/13 can rely on `played_by`, `NOISE_CUT_ANSWER`, `over_speech` and the
`unknown` step status.
