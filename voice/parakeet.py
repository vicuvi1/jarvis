"""NVIDIA Parakeet TDT 0.6B v2 speech-to-text on the CPU, as a Pipecat STT service.

Runs through onnx-asr (ONNX Runtime, int8). English only. In the accuracy test with the
user's webcam mic it was about as accurate as Whisper small but ~10x faster (0.2-0.4 s
per clip). The model (~650 MB) downloads from Hugging Face on first use and is cached.
"""
import asyncio
import math
import os
import re
from collections.abc import AsyncGenerator, Callable
from functools import lru_cache

import numpy as np
from pipecat.frames.frames import Frame, TranscriptionFrame
from pipecat.services.settings import STTSettings
from pipecat.services.stt_service import SegmentedSTTService
from pipecat.transcriptions.language import Language
from pipecat.utils.time import time_now_iso8601

MODEL = "nemo-parakeet-tdt-0.6b-v2"
MULTILINGUAL = "nemo-parakeet-tdt-0.6b-v3"
SURE = 0.45
SHORTEST_DOUBT = 3
SAMPLE_RATE = 16000
MOST_THREADS = 8
SILENCE_AFTER_SECS = 0.5  # Pipecat puts as much after every recording, so the last word isn't cut off
STILL_QUIET_SECS = 0.05


def thread_options():
    """At most 8 threads, and idle ones sleep. The model has three parts with threads of their own;
    while the idle ones kept spinning, they took the processor from the part (and the voice) at work."""
    import onnxruntime

    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = min(MOST_THREADS, max(2, (os.cpu_count() or 4) // 2))
    options.inter_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return options


@lru_cache(maxsize=1)
def load_parakeet():
    """The model, loaded once: the STT and the wake name share it."""
    import onnx_asr

    return onnx_asr.load_model(MODEL, quantization="int8", sess_options=thread_options())


@lru_cache(maxsize=1)
def load_multilingual():
    """Parakeet v3: 25 European languages, English and Romanian among them; it notices the
    language of each sentence by itself. As large as v2, a little less exact in English."""
    import onnx_asr

    return onnx_asr.load_model(MULTILINGUAL, quantization="int8", sess_options=thread_options())


def transcribe(samples: np.ndarray) -> str:
    """The words in 16 kHz int16 audio."""
    waveform = samples.astype(np.float32) / 32768
    return load_parakeet().recognize(waveform, sample_rate=SAMPLE_RATE).strip()


def transcribe_any(samples: np.ndarray) -> str:
    waveform = samples.astype(np.float32) / 32768
    return load_multilingual().recognize(waveform, sample_rate=SAMPLE_RATE).strip()


def with_doubts(samples: np.ndarray, model=None) -> tuple[str, list[str]]:
    """The words, and those among them the recogniser was unsure of."""
    waveform = samples.astype(np.float32) / 32768
    model = model or load_parakeet()
    try:
        found = model.with_timestamps().recognize(waveform, sample_rate=SAMPLE_RATE)
    except (AttributeError, TypeError):  # another version of onnx-asr: the words alone will do
        return model.recognize(waveform, sample_rate=SAMPLE_RATE).strip(), []
    return found.text.strip(), unsure_words(found.tokens or [], found.logprobs or [])


def unsure_words(tokens: list[str], logprobs: list[float]) -> list[str]:
    """Words with a piece the model gave less than SURE. A piece that starts a word begins with a
    space (or "▁")."""
    words: list[tuple[str, float]] = []
    for token, logprob in zip(tokens, logprobs, strict=False):
        token = token.replace("▁", " ")
        if token.startswith(" ") or not words:
            words.append((token.strip(), logprob))
        else:
            words[-1] = (words[-1][0] + token, min(words[-1][1], logprob))
    clean = [(re.sub(r"\W+$", "", word), logprob) for word, logprob in words]
    return [word for word, logprob in clean if len(word) >= SHORTEST_DOUBT and logprob < math.log(SURE)]


def nothing_more_said(early: np.ndarray, whole: np.ndarray) -> bool:
    """The whole recording is the early one, which ended in a pause, and then only silence. The two may differ
    in loudness: each has the gain that suits it."""
    start, rest = whole[:len(early)].astype(np.float32), whole[len(early):].astype(np.float32)
    before = early.astype(np.float32)
    alike = np.linalg.norm(start) * np.linalg.norm(before) if len(start) == len(before) else 0
    if not alike or np.dot(start, before) < 0.99 * alike:
        return False
    block = SAMPLE_RATE // 100
    loudness = [np.sqrt(np.mean(part[: len(part) // block * block].reshape(-1, block) ** 2, axis=1)).max(initial=0)
                for part in (rest, start[-int(STILL_QUIET_SECS * SAMPLE_RATE):], start)]
    return loudness[0] <= max(1.5 * loudness[1], 0.01 * loudness[2])


class ParakeetSTTService(SegmentedSTTService):
    """Transcribes each finished speech segment in one go with Parakeet.
    on_nothing_heard() is called when there were no words in it."""

    on_nothing_heard: Callable[[], None] | None = None
    early: tuple[np.ndarray, asyncio.Task] | None = None  # see begin

    def __init__(self, multilingual: bool = False, **kwargs):
        super().__init__(settings=STTSettings(model=MULTILINGUAL if multilingual else MODEL,
                                              language=Language.EN), ttfs_p99_latency=1.0, **kwargs)
        self.model = load_multilingual() if multilingual else load_parakeet()

    @property
    def wants_wav_segments(self) -> bool:
        return False

    @property
    def segment_sample_rate(self) -> int:
        return SAMPLE_RATE

    def can_generate_metrics(self) -> bool:
        return True

    def words_of(self, samples: np.ndarray) -> asyncio.Task:
        return asyncio.ensure_future(asyncio.to_thread(with_doubts, samples, self.model))

    def begin(self, samples: np.ndarray) -> asyncio.Task:
        """The user paused, maybe for good: begin with the words before the turn is over. The turn uses
        them when nothing was said after this."""
        silence = np.zeros(int(SILENCE_AFTER_SECS * SAMPLE_RATE), dtype=np.int16)
        self.early = samples, self.words_of(np.concatenate([samples, silence]))
        return self.early[1]

    async def run_stt(self, audio: bytes) -> AsyncGenerator[Frame | None, None]:
        await self.start_processing_metrics()
        samples = np.frombuffer(audio, dtype=np.int16)
        early, self.early = self.early, None
        words = early[1] if early and nothing_more_said(early[0], samples) else self.words_of(samples)
        text, unsure = await words
        await self.stop_processing_metrics()
        if text:
            frame = TranscriptionFrame(
                text, self._user_id, time_now_iso8601(), Language.EN, finalized=True
            )
            frame.metadata["unsure"] = unsure
            yield frame
        elif self.on_nothing_heard:
            self.on_nothing_heard()
