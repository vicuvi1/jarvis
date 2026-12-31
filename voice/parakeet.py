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
from loguru import logger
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


class HeardAhead:
    """The words of a recording, looked for while the gate still waits whether the user goes on talking.
    They count only when nothing but silence came after that (keep). Never shown, kept or logged before."""

    def __init__(self, hear: Callable[[np.ndarray], tuple[str, list[str]]], silence_secs: float):
        """silence_secs: what the STT adds to the end of every recording, so both hear the same."""
        self.hear = hear
        self.silence = np.zeros(int(silence_secs * SAMPLE_RATE), dtype=np.int16)
        self.task: asyncio.Task | None = None
        self.kept: tuple[bytes, asyncio.Task] | None = None

    def start(self, samples: np.ndarray) -> bool:
        """False: it is still busy with an earlier pause (a slow PC), never two at once."""
        if self.task and not self.task.done():
            return False
        self.task = asyncio.create_task(asyncio.to_thread(self._words, np.concatenate([samples, self.silence])))
        return True

    def _words(self, samples: np.ndarray) -> tuple[str, list[str]] | None:
        try:
            return self.hear(samples)
        except Exception:  # noqa: BLE001 - the whole recording is heard as usual then
            logger.exception("Hearing ahead failed")
            return None

    def keep(self, recording: bytes):
        """The turn ended, and this recording has the words of the newest look and no others."""
        if self.task:
            self.kept, self.task = (recording, self.task), None

    async def words_for(self, audio: bytes) -> tuple[str, list[str]] | None:
        """The words of this recording, None when they still have to be looked for."""
        kept, self.kept = self.kept, None
        return await kept[1] if kept and audio.startswith(kept[0]) else None


class ParakeetSTTService(SegmentedSTTService):
    """Transcribes each finished speech segment in one go with Parakeet, or takes the words that were
    found while the user was already silent (ahead). on_nothing_heard() is called when there were no words in it."""

    on_nothing_heard: Callable[[], None] | None = None

    def __init__(self, multilingual: bool = False, **kwargs):
        super().__init__(settings=STTSettings(model=MULTILINGUAL if multilingual else MODEL,
                                              language=Language.EN), ttfs_p99_latency=1.0, **kwargs)
        self.model = load_multilingual() if multilingual else load_parakeet()
        self.ahead = HeardAhead(lambda samples: with_doubts(samples, self.model), self._trailing_silence_secs)

    @property
    def wants_wav_segments(self) -> bool:
        return False

    @property
    def segment_sample_rate(self) -> int:
        return SAMPLE_RATE

    def can_generate_metrics(self) -> bool:
        return True

    async def run_stt(self, audio: bytes) -> AsyncGenerator[Frame | None, None]:
        await self.start_processing_metrics()
        text, unsure = (await self.ahead.words_for(audio)
                        or await asyncio.to_thread(with_doubts, np.frombuffer(audio, dtype=np.int16), self.model))
        await self.stop_processing_metrics()
        if text:
            frame = TranscriptionFrame(
                text, self._user_id, time_now_iso8601(), Language.EN, finalized=True
            )
            frame.metadata["unsure"] = unsure
            yield frame
        elif self.on_nothing_heard:
            self.on_nothing_heard()
