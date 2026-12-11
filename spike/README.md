# Pipecat spike

Goal: check that Pipecat's local voice loop works and is fast enough on a CPU.

- `local_voice.py`: the real thing. Mic → Silero VAD → STT → Claude Haiku → Piper → speakers.
  Prints "end of speech → first audio" per turn and the average when you press Ctrl+C.
- `bench.py`: the same pipeline fed from generated WAV questions instead of a mic, so it can run
  headless. Measures 10 questions automatically, per stage (transcript, LLM first token, first audio).
- `record.py`: records you reading 20 typical assistant phrases + 3 s of silence into
  `spike/my_voice/` (gitignored), printing the input level after each take.
- `accuracy.py`: runs every STT option on those recordings; prints WER, words invented on the
  silence clip, and transcription time. `--gain 12` / `--gain auto` boosts the audio first.
- `smart_turn_bench.py`: wake word mode end of turn, old 0.8 s VAD vs. Smart Turn, on those
  recordings and on Piper questions with a pause inside the sentence (results in PLAN.md).
- `audio_utils.py`: phrase list, WAV read/write, level (speech / noise / SNR / peak) and gain.
- `voice_common.py`: shared voice system prompt, fast-start TTS chunking (`FirstClauseAggregator`),
  LLM with prompt caching, VAD settings, logging (`--debug` to see Pipecat's DEBUG logs).

## Run it on Windows

```powershell
# once: create .venv and install (see the main README)
.\.venv\Scripts\python spike/local_voice.py                 # Moonshine, voice prompt, clause chunking
.\.venv\Scripts\python spike/local_voice.py --vad-stop 0.2  # shorter end-of-turn silence
.\.venv\Scripts\python spike/bench.py --baseline            # before: original spike settings
.\.venv\Scripts\python spike/bench.py                       # after: voice prompt + clause chunking + caching
.\.venv\Scripts\python spike/bench.py --vad-stop 0.2        # after, with 200 ms VAD stop
```

Models (Whisper, Moonshine, Piper voices) download on first run.

## Results so far (2026-12-10, Linux cloud container, 4 vCPU, no GPU)

Measured with `bench.py --no-llm`, 10 questions, average clip 1.6 s, VAD stop_secs = 0.3 s.
"End of speech → transcript" includes the 300 ms of silence that VAD waits for.

| STT (CPU)                    | end of speech → transcript | accuracy (10 questions) |
|------------------------------|---------------------------:|-------------------------|
| Whisper base.en int8         | 917 ms                     | 10/10                   |
| Whisper tiny.en int8         | 691 ms                     | 10/10                   |
| **Moonshine base**           | **464 ms**                 | 10/10                   |
| Moonshine small-streaming    | 571 ms                     | 10/10                   |

Piper (`en_US-lessac-medium`) time to first audio for a first sentence: **~90 ms**.

Whisper alone (no pipeline, direct faster-whisper): tiny.en 300–380 ms, base.en 490–580 ms,
small.en 1.2–1.4 s per 1.6 s clip. Whisper always encodes a 30 s window, so short clips are
not much cheaper. That fixed cost is the bottleneck, not Pipecat.

**Not measured yet:** the Haiku leg (no API key in the cloud session) and Windows audio
devices (the container has no mic/speakers). Both need a run of `local_voice.py` / `bench.py`
on the real PC.

Budget for < 1 s to first spoken word with Moonshine: 1000 − 464 − 90 ≈ **450 ms left for
Haiku's first sentence** (network + time to first token + first sentence). With Whisper base
there is ~0 ms left.

## Optimization round 1 (2026-12-10)

Windows PC baseline (user's run, Moonshine): end of speech → first audio **avg 1305 ms**
(min 1030, max 1698). Slow turns: Haiku ~750 ms to finish a long first sentence, then Piper
~430 ms to synthesize it.

Changes:
1. **Clause chunking** (`FirstClauseAggregator`): the first TTS chunk ends at the first
   `, ; : . ! ? —` or after 8 words; later chunks are full sentences. Checked only when a space
   arrives, so "1,000" and "3.5" never split. Known quirk: "Dr. Smith" sends "Dr." alone.
2. **Voice system prompt**: very short first sentence (< 8 words), then details, brief by default.
3. **Prompt caching** on (`enable_prompt_caching=True`). Haiku 5.5 only caches prefixes of
   ≥ 512 tokens; our system prompt is ~90 tokens, so **nothing is cached yet**. It starts to
   matter once plugin tool schemas are added (tools + system count together).
4. **VAD stop configurable**: `--vad-stop` (default stays 0.3 s, see below).
5. Fixed: `bench.py` transcripts were empty (the user aggregator consumes `TranscriptionFrame`;
   the probe now sits before it). Replies are printed too.
6. DEBUG logs off by default; `--debug` turns them on.

Already in place: Pipecat sends `effort: low` for `claude-haiku-5-5` by default (fastest setting).

### Before / after, local legs (cloud 4 vCPU, `bench.py --no-llm`)

| | end of speech → transcript | Piper first audio of first chunk |
|---|---:|---:|
| Before: sentence chunking, VAD 0.3 s | 483 ms | 137 ms |
| Clause chunking, VAD 0.3 s | 475 ms | 90 ms |
| Clause chunking, VAD 0.2 s | 372 ms | 67 ms * |

\* Same chunks as the row above; the difference is CPU noise. Clause chunking cuts Piper's first
chunk time by ~35–50 %. Real Pipecat TTS check (streamed tokens → Piper): first audio 250 → 189 ms
after the first token. On the Windows PC Piper took ~430 ms for a long sentence, so the saving
there should be larger. The Haiku leg needs `bench.py` vs `bench.py --baseline` on the PC.

### VAD 0.2 s vs 0.3 s: does 200 ms cut words off?

No words are cut off, but **the turn ends at any mid-sentence pause longer than the VAD stop
time**, so the question is split in two and Haiku answers the first half. Test: two phrases
with a gap inserted ("Set a timer for … ten minutes"), 4 phrases per gap, Moonshine:

| pause inside the sentence | VAD 0.2 s | VAD 0.3 s |
|---|---|---|
| 150 ms | 0/4 split | 0/4 split |
| 250 ms | **4/4 split** | 0/4 split |
| 350 ms | 4/4 split | 4/4 split |
| 500 ms | 4/4 split | 4/4 split |

All 10 benchmark questions transcribed correctly at both settings (they have no long pauses).
0.2 s saves ~100 ms per turn but splits sentences at normal "thinking" pauses (250–300 ms).
Default stays 0.3 s. Better fix for Phase 3: with push-to-talk, **releasing the key ends the
turn**, so no VAD silence wait at all (saves the full 300 ms) and pauses never split a question.

## Spike result on Windows (user's PC)

`bench.py --baseline` 1240 ms → `bench.py` 1071 ms average end of speech → first audio.
Live with the webcam mic: ~860–1200 ms, ~1.0 s average. **Speed goal met.**

## Accuracy test (webcam mic)

Problem: the webcam mic gives errors like "Tell me about yourself" → "Turned me about
yourself", and invented phrases from noise ("The cake of him").

```powershell
.\.venv\Scripts\python spike/record.py --list-devices      # find the webcam mic's number
.\.venv\Scripts\python spike/record.py --device 3          # read 20 phrases; Enter to start/stop each
.\.venv\Scripts\python spike/accuracy.py                   # WER table for all STT options
.\.venv\Scripts\python spike/accuracy.py --gain auto       # same, with each clip boosted to -3 dBFS peak
.\.venv\Scripts\python spike/accuracy.py --details         # every transcript, to see the kind of errors
$env:DEEPGRAM_API_KEY = "..."              # optional: adds Deepgram to the table
```

Level guide (printed by both scripts): speech below about -35 dBFS is quiet (try the suggested
`--gain`), a peak above -1 dBFS is clipping, SNR below 15 dB means background noise is close to
your voice level, and gain won't fix that (gain boosts noise too).

Cloud check on synthetic "bad mic" clips (Piper voice at -38 dBFS + rumbly noise; NOT your
voice, only proves the scripts work):

| option | WER, no gain | WER, `--gain auto` | silence words | avg ms |
|---|---:|---:|---:|---:|
| moonshine-base | 4.2 % | 0.0 % | 0 | ~130 |
| whisper-base.en | 2.1 % | 0.0 % | 0 | ~630–970 |
| whisper-small.en | 0.0 % | 0.0 % | 0 | ~1200 |
| moonshine-small | 16.8 % | 14.7 % | 1 | ~280 |

Moonshine small added "Yeah" before most phrases when there was noise before the speech.
Whisper base had one 10 s outlier (decoder fallback on a noisy clip).

## Accuracy results with the user's voice (2026-12-10)

Same 20 phrases, `--gain auto`, WER (lower is better). Three recordings: webcam mic at the old
Windows level (speech -48 dBFS), webcam mic at 100 % (-34 dBFS), Galaxy Buds3 Pro over Bluetooth.

| STT | webcam quiet | webcam 100 % | Buds | avg ms |
|---|---:|---:|---:|---:|
| whisper-small.en | **7.4 %** | 24.2 % | 26.3 % | 1400–2300 |
| whisper-small.en-fast (beam 1, 8 threads) | 12.6 % | 22.1 % | 28.4 % | 1370–2000 |
| whisper-distil-small.en-fast | 13.7 % | 37.9 % | 25.3 % | 1300–1700 |
| whisper-distil-medium.en-fast | 14.7 % | 32.6 % | 26.3 % | ~3700 |
| whisper-large-v3-turbo-fast | 9.5 % | 26.3 % | 17.9 % | ~7000 |
| whisper-base.en | 21.1 % | 40.0 % | 28.4 % | 650–1300 |
| moonshine-base | 38.9 % | 60.0 % | 41.1 % | ~90 |

Webcam 100 % and Buds each have clips with no speech in them (recording stopped too early), which
adds ~6–15 % to every option there. Findings: louder input didn't help (the webcam mic's sound is
muffled, not just quiet); the Buds run as a Bluetooth phone-call mic on Windows (narrow band,
heavy noise suppression); greedy decoding / more threads saves ~25 % time but costs a little
accuracy, so the app uses Pipecat's default Whisper settings. Moonshine needs a better mic.
