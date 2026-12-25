"""A recorded voice message (Telegram's OGG/Opus, the companion page's WebM) turned into words
on the PC, with the same speech recognition the voice engine uses."""
import io
from functools import lru_cache

import av
import numpy as np

from voice.audio import apply_gain, gain_db_for
from voice.corrections import apply_corrections
from voice.custom_words import fix_words, parse_words
from voice.parakeet import transcribe, transcribe_any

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


def words(data: bytes, language: str = "en", both: bool = False,
          custom_words: str | list[str] | tuple[str, ...] = (),
          corrections: list[dict] | tuple[dict, ...] = ()) -> str:
    """What was said. Normalizes gain, uses Parakeet v2 (EN) or v3 (RO/bilingual), Whisper for
    other languages, and applies custom words and learned corrections when given."""
    if not data or len(data) > MAX_BYTES:
        return ""
    samples = decode(data)
    if len(samples) < RATE // 4:
        return ""
    samples = apply_gain(samples, gain_db_for(samples, "auto"))
    if both or language == "ro":
        text = transcribe_any(samples)
    elif language == "en":
        text = transcribe(samples)
    else:
        text = with_whisper(samples, language)
    custom = parse_words(custom_words) if isinstance(custom_words, str) else list(custom_words)
    if text and custom:
        text = fix_words(text, custom)
    if text and corrections:
        text = apply_corrections(text, list(corrections))
    return text


def with_whisper(samples: np.ndarray, language: str) -> str:
    waveform = samples.astype(np.float32) / 32768
    model = whisper()
    try:
        segments, _ = model.transcribe(
            waveform, language=language, vad_filter=True,
            condition_on_previous_text=False, no_speech_threshold=0.6,
        )
    except TypeError:
        segments, _ = model.transcribe(waveform, language=language)
    return " ".join(segment.text.strip() for segment in segments).strip()
