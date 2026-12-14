# Roadmap phase 5 — Natural conversation and voice

> Read `documentation/00-overview.md` and `CLAUDE.md` first. Uses phase 1's job inbox
> (`tasks__change`) for amending running tasks. Everything else here is independent and can
> be built in parallel with phases 2–4.

## 0. Questions for the user

| When | Question | Default |
|---|---|---|
| Slice 1 | Measure first on your PC with your mic (webcam / Buds): OK to record 20 short test turns? | Yes, kept in `data/recordings` only. |
| Slice 4 | Which languages besides English? Romanian? Mixed in one sentence? | English + Romanian, one language per conversation, switch by "speak Romanian". |
| Slice 5 | Should "okay"/"mm-hmm" while Jarvis talks be ignored (Jarvis keeps talking)? | Yes. |

## 1. Goal

Talking to Jarvis feels like talking to a person: it answers fast, can be interrupted,
continues sensibly, ignores "mm-hmm", accepts corrections ("actually, Cluj"), keeps the same
conversation across typing, voice and restarts, and works in Romanian.

## 2. Current state (verified)

- **Pipeline** (`voice/engine.py` `_start` L319-432): echo-cancelling input → `WakeWordGate`
  (always; in push-to-talk `transcribe=None`) → STT → custom words/corrections →
  `DictationSwitch` → `RouterProcessor` → user aggregator → LLM → `SilentReply` →
  `WrittenPart` → TTS → output. Runner `PipelineWorker` + `WorkerRunner`; crash → `_heal`
  (L434-464). Turn strategies External, `enable_interruptions=False`
  (`brain/pipeline.py:371-379`); whoever opens the turn broadcasts the interruption.
- **Turn-taking** (`voice/wake_word.py`, 269 lines): `NORMAL_VAD stop_secs=0.2` (L55),
  `BARGE_IN_VAD` confidence 0.5, start 0.16 s (L56); Smart Turn v3 (`load_turn_model`
  L59-64) asked at each 0.2 s pause with a 1.5 s silence fallback (`turn_finished`
  L227-242) — only for hands-free turns (wake, follow-up 10 s, while thinking 20 s,
  barge-in, open conversation), **not** push-to-talk. `MAX_TURN_SECS=20` (L46) caps
  hands-free turns. Echo guard: ignore speech when the canceller removed > 14 dB (L170-181).
- **Interruption:** barge-in while bot speaks if false cuts < 2 (engine L944-950);
  `_remember_cut_off` (L615-624); `_on_nothing_heard` (L629-653) resumes after noise —
  hooked to Parakeet only (L356-357) and too-short recordings (L568-578).
- **Backchannel bug:** "okay"/"mm-hmm" during speech opens a barge-in turn →
  `_on_transcript` → `_new_reply()` (L791) clears `cut_off`, router marks it quiet
  (`pipeline.py:199-202`) → the reply is cut and **never resumes**. No "go on" intent.
- **Repairs:** `brain/conversation.py` `Conversation.repair` (L33-73) handles hesitations,
  "open the… <name>", "weather in…", "open X actually Y", a few Romanian/Spanish/Russian
  forms; everything else relies on the prompt line "Follow the final clear correction
  only" (`voice/speech.py:41-42`).
- **STT is segmented**: no interim transcripts.
- **TTS:** `FirstClauseAggregator` (`speech.py:186-260`): Piper first chunk 8 words;
  **Kokoro first chunk 16 words** (L181), waits for sentence end, a comma after ≥ 6 words,
  or 16-22 words (L224-240). CLAUDE.md says 3: out of date. `warm_up` (L415), reply cache,
  `colour.py`.
- **Languages:** `LANGUAGES` incl. `"ro": ("Romanian", "ro_RO-mihai-medium")` (L30);
  non-English → Whisper small multilingual; Kokoro and "natural" are English-only
  (`ENGLISH_ONLY_TTS`, L138). One fixed language, no detection. **Yes/no/stop are
  English-only** (`brain/confirm.py:7-45`). The wake check uses English Parakeet in every
  language.
- **Context:** typed and voice share the `LLMContext` (`_send_text` L539-566). **Bug:** every
  engine restart (Save settings — even graphics-only, `ui/app.py:1167-1168` —, mic change,
  auto-heal after 8 s mic silence) builds a new context and `claude_knows` is not reset
  (`ui/app.py:423, 755-758, 817-818`) → Claude forgets silently. (Phase 1 slice 8 fixes the
  recall; if phase 1 didn't, do it here first.)
- **Background jobs** cannot be changed while running (phase 1 adds `tasks__change`).
- **Latency measurement:** `core/latency.py` (`record_latency`, `record_performance`),
  engine `_mark` (L666-668), `_on_audio` (L937-943), `_first_write` (L670-676);
  `scripts/bench_voice.py` (offline TTS only), `spike/smart_turn_bench.py`. **Not measured:**
  visual acknowledgement, interruption detection time, typed turns (`turn={}`), router
  instant replies separately.

## 3. Scope

In: latency measurement for all targets; first-word speed; backchannels; resume and "go
on"; end-of-turn for push-to-talk long pauses; longer hands-free turns; mid-sentence and
next-turn corrections incl. amending running jobs; context survives restarts; Romanian
(yes/no/stop, router basics, TTS voice, language switch); progress narration for background
jobs ("still searching, found 3 so far") without blocking conversation.

Out: streaming STT (interim words) — evaluate only (see 4.7); new TTS engines; voice
cloning (exists as scripts).

## 4. Design

### 4.1 Measure first — `core/latency.py` + `scripts/latency_report.py`
Add marks: `heard_end` (VAD stop or key release), `ack_shown` (page acknowledges: the UI
sends back `api.mark("ack")` when it draws "listening→thinking"), `router_reply`,
`llm_first_token`, `tts_first_audio`, `speaker_first_audio`, `interrupt_detected` (speech
onset while speaking → TTS stopped). Typed turns get `turn` timings too. The report script
prints p50/p90 per metric for the last N turns from the `turns` table.
Targets (measure, then improve; record numbers in PLAN.md):

| Metric | Target |
|---|---|
| visual ack after end of speech | < 150 ms |
| interruption: speech onset → TTS silent | < 250 ms |
| instant (router) reply first audio | < 500 ms |
| LLM reply first audio | < 1 s p50, < 1.5 s p90 |
| background job "started" said | < 1 s |
| first progress update of a job | < 3 s |

### 4.2 First word faster
- Kokoro first chunk: target 4–6 words: break at first comma or after 6 words when the
  next word is a function word ("and", "but", "so", "the"…). Measure that Kokoro's per-chunk
  overhead doesn't cause gaps (the second chunk must be synthesized before the first ends:
  chunk 1 of 6 words ≈ 0.3 + 0.54 s synth vs ≈ 1.8 s playback — fine).
- Keep the system prompt's "< 8-word first sentence".
- Fix CLAUDE.md numbers.

### 4.3 Backchannels and resume
- New `is_backchannel(text)` in `brain/confirm.py`: "okay", "ok", "mm-hmm", "uh-huh",
  "yeah", "right", "sure", "I see", Romanian "da", "aha", "mhm", "bine" — **only** when said
  while Jarvis speaks and alone.
- Decide before cutting: the barge-in opens a turn on speech onset (fast cut is a feature).
  So: cut as today, but if the transcript is a backchannel, **resume** from the cut point
  (`_remember_cut_off` already stores it) instead of `_new_reply()`. Test: speaking
  "mm-hmm" mid-reply → reply continues with the unspoken rest.
- "Go on" / "continue" / "what were you saying" → resume the last cut-off reply (instant
  intent).
- Count backchannels as false cuts for the existing "two false cuts → stop listening"
  rule? No: they're real speech. Keep them separate.

### 4.4 End of turn
- Push-to-talk: unchanged (key release).
- Hands-free: raise `MAX_TURN_SECS` to 45 s; when the user pauses mid-thought ("hmm",
  "let me think", Romanian "stai să mă gândesc"), Smart Turn usually says incomplete; add
  the explicit hesitation words to extend the silence fallback to 3 s once.

### 4.5 Corrections
- Within one turn: extend `Conversation.repair` with the most common forms from the talk log
  (`scripts/mistakes.py` and `turns` table: grep for "actually", "I mean", "no,", "sorry,").
  Keep it rule-based; anything else goes to Claude with the existing prompt line.
- Next turn about a running job: "Actually make it Cluj, under €100" → Claude sees the list
  of running jobs in `prompt_context` (tasks plugin already contributes) and calls
  `tasks__change` (phase 1). Add 6 scripted-Claude tests for routing to the right job (two
  jobs running, ambiguous → Claude asks which).
- Correction of the last instant command: "no, the other window" after `switch` → re-run
  with the alternative (router keeps the last instant command's candidates).

### 4.6 Context across restarts and channels
- Make engine restarts rare: Save settings restarts only for settings in `NEEDS_RESTART`
  (stt, tts, voice, language, mic, speaker, brain…), not graphics/UI ones.
- After any restart, the next turn recalls the open conversation (set `claude_knows = None`).
- Typed while speaking: typing interrupts the voice reply (as today) and is the same
  conversation (keep).

### 4.7 Romanian
- `brain/confirm.py`: add Romanian yes ("da", "sigur", "da, trimite"), no ("nu", "las-o",
  "nu trimite"), stop ("stop", "gata", "oprește", "taci", "stai"). Tests both languages.
- Router: Romanian patterns for the 15 most-used instant intents (time, timers, volume,
  music, open app, weather) — get the list from the `turns` table counts.
- Wake word in Romanian mode: run the name check on the Whisper transcript's first words
  (Parakeet is English-only) or keep Parakeet just for the name; measure both.
- "Speak Romanian" / "vorbește în engleză" switch language for the conversation (restart
  STT/TTS once; recall context).
- Evaluate (spike only, write results in PLAN.md): Whisper `small` vs `medium` int8 for
  Romanian on 20 of the user's recordings (accuracy and time).

### 4.8 Background progress narration
- The tasks plugin publishes progress lines on `"work"` already; add at most one spoken
  update per job per 60 s, only when the user isn't talking and Jarvis isn't speaking, only
  if the job runs > 20 s: "Still on the hotels: three found so far." Setting
  `spoken_progress` (on). Never during private mode or do-not-disturb.

## 5. Slices

1. Measurement marks + report + baseline numbers (with the user's recordings if allowed).
2. Kokoro first chunk + restart reduction + recall after restart.
3. Backchannels + resume + "go on".
4. Turn length + hesitation handling.
5. Corrections (repair forms from real data; job amendment routing tests).
6. Romanian (confirm words, router intents, wake check, switch, STT spike).
7. Progress narration. Re-measure; update PLAN.md with before/after table.

## 6. Acceptance

- Latency table before/after in PLAN.md; first audio p50 < 1 s for LLM replies on this PC
  (if not reached, write why and what would be needed).
- Recorded-audio tests (like `tests/test_natural_talk.py`): "mm-hmm" mid-reply → resume;
  "stop" in English and "gata" in Romanian → stops; "da" accepts a pending approval.
- Scenario test with scripted Claude: "research hotels in Bucharest" → job starts; "actually
  make it Cluj, under €100" → `tasks__change` on that job; "what time is it?" → instant
  answer, job continues; "how's the hotel search?" → status from the same job.
- Changing the graphics setting no longer restarts the engine; changing the mic does, and
  the next question still knows the previous one.

## 7. Risks

- Echo: the barge-in relies on the 14 dB rule; any change to VAD params must re-run the
  self-interruption simulation the user's recordings were used for (51 trials, 0
  self-interruptions) — find it in tests/spike and keep it passing.
- Smart Turn is CPU: don't call it more often.
- Romanian router patterns must not catch English sentences (tests both ways).
