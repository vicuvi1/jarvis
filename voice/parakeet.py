"""NVIDIA Parakeet TDT 0.6B v2 speech-to-text on the CPU, as a Pipecat STT service.

Runs through onnx-asr (ONNX Runtime, int8). English only. In the accuracy test with the
user's webcam mic it was about as accurate as Whisper small but ~10x faster (0.2-0.4 s
per clip). The model (~650 MB) downloads from Hugging Face on first use and is cached.
"""
import asyncio
import os
from collections.abc import AsyncGenerator, Callable
from functools import lru_cache

import numpy as np
from pipecat.frames.frames import Frame, TranscriptionFrame
from pipecat.services.settings import STTSettings
from pipecat.services.stt_service import SegmentedSTTService
from pipecat.transcriptions.language import Language
from pipecat.utils.time import time_now_iso8601

MODEL = "nemo-parakeet-tdt-0.6b-v2"
SAMPLE_RATE = 16000


@lru_cache(maxsize=1)
def load_parakeet():
    """The model, loaded once: the STT and the wake name share it."""
    import onnx_asr
    import onnxruntime

    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = max(2, (os.cpu_count() or 4) // 2)
    options.inter_op_num_threads = 1
    return onnx_asr.load_model(MODEL, quantization="int8", sess_options=options)


def transcribe(samples: np.ndarray) -> str:
    """The words in 16 kHz int16 audio."""
    waveform = samples.astype(np.float32) / 32768
    return load_parakeet().recognize(waveform, sample_rate=SAMPLE_RATE).strip()


class ParakeetSTTService(SegmentedSTTService):
    """Transcribes each finished speech segment in one go with Parakeet.
    on_nothing_heard() is called when there were no words in it."""

    on_nothing_heard: Callable[[], None] | None = None

    def __init__(self, **kwargs):
        super().__init__(settings=STTSettings(model=MODEL, language=Language.EN), **kwargs)
        load_parakeet()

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
        text = await asyncio.to_thread(transcribe, np.frombuffer(audio, dtype=np.int16))
        await self.stop_processing_metrics()
        if text:
            yield TranscriptionFrame(text, self._user_id, time_now_iso8601(), Language.EN)
        elif self.on_nothing_heard:
            self.on_nothing_heard()
