"""A recorded voice message (Telegram's OGG/Opus, the companion page's WebM) turned into words
on the PC, with the same speech recognition the voice engine uses."""
import io
from functools import lru_cache

import av
import numpy as np

from voice.parakeet import transcribe

RATE = 16000
MAX_SECS = 120
MAX_BYTES = 10_000_000


def decode(data: bytes) -> np.ndarray:
    """16 kHz mono int16 samples, at most two minutes."""
    chunks = []
    resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
    with av.open(io.BytesIO(data)) as container:
        for frame in container.decode(audio=0):
            chunks += [out.to_ndarray().reshape(-1) for out in resampler.resample(frame)]
            if sum(len(c) for c in chunks) > MAX_SECS * RATE:
                break
    chunks += [out.to_ndarray().reshape(-1) for out in resampler.resample(None)]
    samples = np.concatenate(chunks) if chunks else np.zeros(0, np.int16)
    return samples[:MAX_SECS * RATE]


@lru_cache(maxsize=1)
def whisper():
    from faster_whisper import WhisperModel
    return WhisperModel("small", device="cpu", compute_type="int8")


def words(data: bytes, language: str = "en") -> str:
    """What was said. Parakeet for English, Whisper small for the other languages."""
    if not data or len(data) > MAX_BYTES:
        return ""
    samples = decode(data)
    if len(samples) < RATE // 4:
        return ""
    return transcribe(samples) if language == "en" else with_whisper(samples, language)


def with_whisper(samples: np.ndarray, language: str) -> str:
    segments, _ = whisper().transcribe(samples.astype(np.float32) / 32768, language=language)
    return " ".join(segment.text.strip() for segment in segments).strip()
