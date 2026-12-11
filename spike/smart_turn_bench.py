"""Wake word mode: how fast does the turn end after you stop talking, before vs. with Smart Turn?

Feeds recorded (scaled like the "auto" gain) or Piper-made questions (followed by 3 s of silence) through the old
WakeWordGate (Silero VAD, 0.8 s pause ends the turn) and the new one (0.2 s pause, then
Smart Turn decides; a longer pause is the fallback), 20 ms at a time, and reports for each:
end of speech -> turn ended, and whether it ended in the middle of a sentence.

    git show a46c75a:voice/wake_word.py > old_wake_word.py
    python spike/smart_turn_bench.py --voice-dir spike/my_voice_quiet --piper-dir spike/models --old-gate old_wake_word.py

--voice-dir: recordings from spike/record.py. --piper-dir: folder with the en_US-ryan-medium
Piper voice. --fallback: try another FALLBACK_PAUSE_SECS. --raw: feed the recordings at the
mic's own level (the new gate applies the "auto" gain itself; the old one never did).

Time = audio time when the gate ended the turn, minus the true end of speech, plus the
time the final Smart Turn check took (the audio is fed faster than real time).
"""
import argparse
import asyncio
import importlib.util
import json
import sys
import time
import wave
from pathlib import Path

import numpy as np
from pipecat.frames.frames import InputAudioRawFrame

sys.path.insert(0, str(Path(__file__).parent.parent))
from voice import wake_word
from voice.audio import apply_gain, gain_db_for

SAMPLE_RATE = 16000
FRAME = SAMPLE_RATE // 50
TAIL_SECS = 3.0
NOISE_RMS = 30
PIPER_VOICE = "en_US-ryan-medium"
PIPER_CASES = [
    ("What time is it?", "", 0),
    ("Set a timer for ten minutes.", "", 0),
    ("Set a timer for ten minutes.", "Set a timer for", 0.6),
    ("Set a timer for ten minutes.", "Set a timer for", 1.0),
    ("Set a timer for ten minutes.", "Set a timer for", 1.5),
    ("What's the weather like in Paris tomorrow?", "What's the weather like in", 0.8),
    ("Remind me to call my mother at six.", "Remind me to", 0.7),
    ("Open Spotify and play some jazz.", "Open Spotify and", 1.0),
]


def load_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as f:
        return np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16)


def speech_end(samples: np.ndarray) -> float:
    """Seconds where the last loud 20 ms frame ends (loud = at most 20 dB under the loudest)."""
    frames = samples[: len(samples) // FRAME * FRAME].astype(np.float64).reshape(-1, FRAME)
    rms = np.sqrt(np.mean(frames**2, axis=1))
    loud = np.nonzero(rms > rms.max() * 0.1)[0]
    return (loud[-1] + 1) * FRAME / SAMPLE_RATE


def recorded_clips(folder: Path, raw: bool) -> list[dict]:
    items = json.loads((folder / "phrases.json").read_text())
    clips = []
    for item in items:
        if item["text"]:
            samples = load_wav(folder / item["file"])
            if not raw:
                samples = apply_gain(samples, gain_db_for(samples, "auto"))
            clips.append({"name": item["text"], "audio": samples, "end": speech_end(samples),
                          "room": quietest_part(samples)})
    return clips


def piper_clips(models_dir: Path) -> list[dict]:
    from piper import PiperVoice

    voice = PiperVoice.load(models_dir / f"{PIPER_VOICE}.onnx")

    def say(text):
        audio = np.concatenate([c.audio_int16_array for c in voice.synthesize(text)])
        n = int(len(audio) * SAMPLE_RATE / voice.config.sample_rate)
        resampled = np.interp(np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio)
        return resampled.astype(np.int16)

    clips = []
    for sentence, before_pause, pause in PIPER_CASES:
        audio = say(sentence)
        name = sentence
        if pause:
            prefix = say(before_pause)
            split = quietest_frame_near(audio, int(speech_end(prefix) * SAMPLE_RATE))
            silence = np.zeros(int(pause * SAMPLE_RATE), dtype=np.int16)
            audio = np.concatenate([audio[:split], silence, audio[split:]])
            name = f"{before_pause} ... ({pause} s) ..."
        audio = (audio + noise(len(audio))).astype(np.int16)
        clips.append({"name": "piper: " + name, "audio": audio, "end": speech_end(audio),
                      "room": noise(SAMPLE_RATE).astype(np.int16)})
    return clips


def quietest_part(samples: np.ndarray) -> np.ndarray:
    """The quietest 0.3 s of a recording: its room noise, to continue it after the clip."""
    size = int(0.3 * SAMPLE_RATE)
    starts = range(0, len(samples) - size, FRAME)
    best = min(starts, key=lambda i: np.abs(samples[i:i + size].astype(np.float64)).mean())
    return samples[best:best + size]


def noise(samples: int) -> np.ndarray:
    """A quiet room through a mic (about -60 dBFS): digital silence confuses Smart Turn."""
    return np.random.default_rng(samples).normal(0, NOISE_RMS, samples)


def quietest_frame_near(audio: np.ndarray, around: int) -> int:
    """The gap between two words: the quietest 20 ms near `around` samples.

    The pause goes inside the whole spoken sentence, so the words before it keep the
    intonation of an unfinished sentence (Piper says a fragment like a finished one).
    """
    start = max(0, around - int(0.15 * SAMPLE_RATE))
    best = min(range(start, around + int(0.1 * SAMPLE_RATE), FRAME // 2),
               key=lambda i: np.abs(audio[i:i + FRAME].astype(np.float64)).mean())
    return best + FRAME // 2


class TimedTurnModel:
    """Wraps the real Smart Turn analyzer and times every check."""

    def __init__(self, model):
        self.model = model
        self.check_ms: list[float] = []

    def __getattr__(self, name):
        return getattr(self.model, name)

    async def analyze_end_of_turn(self):
        start = time.perf_counter()
        result = await self.model.analyze_end_of_turn()
        self.check_ms.append((time.perf_counter() - start) * 1000)
        return result


async def run_clip(make_gate, clip: dict) -> tuple[float | None, float]:
    """Returns (seconds into the audio when the turn ended, ms of the last check)."""
    ended = []
    gate, turn_model = make_gate(lambda had_speech: ended.append(had_speech))

    async def push_frame(frame, direction=None):
        pass

    gate.push_frame = push_frame
    gate.recent = clip["audio"]
    await gate.start_wake_turn()
    tail = np.resize(clip["room"], int(TAIL_SECS * SAMPLE_RATE))
    audio = np.concatenate([clip["audio"], tail])
    for i in range(0, len(audio) - FRAME + 1, FRAME):
        checks_before = len(turn_model.check_ms) if turn_model else 0
        frame = InputAudioRawFrame(audio=audio[i:i + FRAME].tobytes(), sample_rate=SAMPLE_RATE,
                                   num_channels=1)
        await gate.process_frame(frame, None)
        if ended:
            last_ms = turn_model.check_ms[-1] if turn_model and \
                len(turn_model.check_ms) > checks_before else 0.0
            return (i + FRAME) / SAMPLE_RATE, last_ms
    if gate.turn_task:
        gate.turn_task.cancel()
    return None, 0.0


def load_old_module(path: Path):
    spec = importlib.util.spec_from_file_location("old_wake_word", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--voice-dir", type=Path)
    parser.add_argument("--piper-dir", type=Path)
    parser.add_argument("--old-gate", type=Path, help="copy of the old voice/wake_word.py")
    parser.add_argument("--raw", action="store_true")
    parser.add_argument("--fallback", type=float, default=wake_word.FALLBACK_PAUSE_SECS)
    args = parser.parse_args()
    wake_word.FALLBACK_PAUSE_SECS = args.fallback

    clips = []
    if args.voice_dir:
        clips += recorded_clips(args.voice_dir, args.raw)
    if args.piper_dir:
        clips += piper_clips(args.piper_dir)
    smart_turn = TimedTurnModel(wake_word.load_turn_model())

    def new_gate(on_end):
        return wake_word.WakeWordGate("auto", FakeWakeModel(), smart_turn,
                                      lambda: None, on_end), smart_turn

    gates = [("Smart Turn", new_gate)]
    if args.old_gate:
        old = load_old_module(args.old_gate)
        gates.insert(0, ("old 0.8 s VAD", lambda on_end: (
            old.WakeWordGate("off", FakeWakeModel(), lambda: None, on_end), None)))

    results = {name: [] for name, _ in gates}
    print(f"{'clip':58} " + " ".join(f"{name:>16}" for name, _ in gates))
    for clip in clips:
        row = []
        for name, make_gate in gates:
            ended_at, last_ms = await run_clip(make_gate, clip)
            if ended_at is None:
                row.append("never")
                continue
            delay = (ended_at - clip["end"]) * 1000 + last_ms
            cut = " CUT" if delay < -50 else ""
            results[name].append(delay)
            row.append(f"{delay:7.0f} ms{cut}")
        print(f"{clip['name'][:58]:58} " + " ".join(f"{r:>16}" for r in row))

    for name, delays in results.items():
        ok = [d for d in delays if d >= -50]
        if not ok:
            print(f"{name}: never ended a turn")
            continue
        print(f"{name}: median {np.median(ok):.0f} ms, mean {np.mean(ok):.0f} ms, "
              f"cut off {len(delays) - len(ok)} of {len(delays)}")
    checks = smart_turn.check_ms[1:]
    print(f"Smart Turn check: median {np.median(checks):.0f} ms, "
          f"p90 {np.percentile(checks, 90):.0f} ms over {len(checks)} checks")


class FakeWakeModel:
    def reset(self):
        pass


if __name__ == "__main__":
    asyncio.run(main())
