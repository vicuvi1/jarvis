"""Test phrases, WAV files, input level and gain for record.py / accuracy.py (numpy only)."""
import json
import wave
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000
VOICE_DIR = Path(__file__).parent / "my_voice"

PHRASES = [
    "What time is it?",
    "Open YouTube.",
    "Set a timer for 10 minutes.",
    "Tell me about yourself.",
    "What's the weather like tomorrow?",
    "Turn the volume up.",
    "Remind me to call my mother at six.",
    "Play some relaxing music.",
    "How many days until Christmas?",
    "Pause the music.",
    "What's on my calendar today?",
    "Stop the timer.",
    "Search the web for cheap flights to London.",
    "Add milk and eggs to my shopping list.",
    "Who won the football match last night?",
    "Open Spotify.",
    "Read my latest email.",
    "Turn off the computer.",
    "Translate good morning into Spanish.",
    "Thank you, that's all.",
]
SILENCE_TEXT = ""
SILENCE_SECONDS = 3


def save_wav(path: Path, samples: np.ndarray):
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(SAMPLE_RATE)
        f.writeframes(samples.astype(np.int16).tobytes())


def load_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as f:
        if f.getnchannels() != 1 or f.getsampwidth() != 2 or f.getframerate() != SAMPLE_RATE:
            raise ValueError(f"{path}: expected 16 kHz mono 16-bit WAV")
        return np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16)


def save_manifest(folder: Path, items: list[dict]):
    (folder / "phrases.json").write_text(json.dumps(items, indent=2))


def load_manifest(folder: Path) -> list[dict]:
    """List of {"file": "01.wav", "text": "..."}; text is "" for the silence clip."""
    return json.loads((folder / "phrases.json").read_text())


def _dbfs(value: float) -> float:
    return 20 * np.log10(max(value, 1e-9) / 32768)


def audio_level(samples: np.ndarray) -> dict:
    """Levels in dBFS (0 = loudest possible). Speech = loud 20 ms frames, noise = quiet ones."""
    frame = SAMPLE_RATE // 50
    usable = samples[: len(samples) // frame * frame].astype(np.float64)
    if len(usable) == 0:
        return {"speech": -180.0, "noise": -180.0, "snr": 0.0, "peak": -180.0}
    frame_rms = np.sqrt(np.mean(usable.reshape(-1, frame) ** 2, axis=1))
    speech = _dbfs(np.percentile(frame_rms, 90))
    noise = _dbfs(np.percentile(frame_rms, 10))
    peak = _dbfs(np.max(np.abs(usable)))
    return {"speech": speech, "noise": noise, "snr": speech - noise, "peak": peak}


def level_advice(level: dict) -> str:
    """One-line verdict on a speech recording's level."""
    problems = []
    if level["peak"] > -1:
        problems.append("clipping (too loud)")
    elif level["speech"] < -35:
        problems.append(f"quiet: try --gain {-20 - level['speech']:.0f}")
    if level["snr"] < 15:
        problems.append("noisy (speech is less than 15 dB above the background)")
    return "OK" if not problems else ", ".join(problems)


def format_level(level: dict) -> str:
    return (f"speech {level['speech']:6.1f} dBFS  noise {level['noise']:6.1f} dBFS  "
            f"SNR {level['snr']:5.1f} dB  peak {level['peak']:6.1f} dBFS")


def apply_gain(samples: np.ndarray, gain_db: float) -> np.ndarray:
    scaled = samples.astype(np.float64) * 10 ** (gain_db / 20)
    return np.clip(scaled, -32768, 32767).astype(np.int16)


def auto_gain_db(samples: np.ndarray, target_peak_dbfs: float = -3.0) -> float:
    """Gain that brings the loudest sample to target_peak_dbfs."""
    return target_peak_dbfs - audio_level(samples)["peak"]
