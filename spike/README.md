# Pipecat spike

Goal: check that Pipecat's local voice loop works and is fast enough on a CPU.

- `local_voice.py`: the real thing. Mic → Silero VAD → STT → Claude Haiku → Piper → speakers.
  Prints "end of speech → first audio" per turn and the average when you press Ctrl+C.
- `bench.py`: the same pipeline fed from generated WAV questions instead of a mic, so it can run
  headless. Measures 10 questions automatically.

## Run it on Windows

```powershell
pip install "pipecat-ai[silero,whisper,moonshine,anthropic,piper,local]>=1.18,<2"
$env:ANTHROPIC_API_KEY = "sk-ant-..."
python spike/local_voice.py                # Moonshine base (default)
python spike/local_voice.py --stt whisper  # Whisper base.en, for comparison
python spike/bench.py                      # 10 scripted questions, full pipeline, Moonshine
python spike/bench.py --stt whisper        # same with Whisper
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
