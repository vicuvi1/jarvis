"""NVIDIA Parakeet TDT 0.6B v2 speech-to-text on the CPU, as a Pipecat STT service.

Runs through onnx-asr (ONNX Runtime, int8). English only. In the accuracy test with the
user's webcam mic it was about as accurate as Whisper small but ~10x faster (0.2-0.4 s
per clip). The model (~650 MB) downloads from Hugging Face on first use and is cached.
"""
import asyncio
from collections.abc import AsyncGenerator

import numpy as np
from pipecat.frames.frames import Frame, TranscriptionFrame
from pipecat.services.settings import STTSettings
from pipecat.services.stt_service import SegmentedSTTService
from pipecat.transcriptions.language import Language
from pipecat.utils.time import time_now_iso8601

MODEL = "nemo-parakeet-tdt-0.6b-v2"
SAMPLE_RATE = 16000


class ParakeetSTTService(SegmentedSTTService):
    """Transcribes each finished speech segment in one go with Parakeet."""

    def __init__(self, **kwargs):
        super().__init__(settings=STTSettings(model=MODEL, language=Language.EN), **kwargs)
        import onnx_asr

        self.model = onnx_asr.load_model(MODEL, quantization="int8")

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
        waveform = np.frombuffer(audio, dtype=np.int16).astype(np.float32) / 32768
        text = await asyncio.to_thread(self.model.recognize, waveform, sample_rate=SAMPLE_RATE)
        await self.stop_processing_metrics()
        if text.strip():
            yield TranscriptionFrame(text.strip(), self._user_id, time_now_iso8601(), Language.EN)
