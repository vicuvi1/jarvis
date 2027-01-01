"""Supertonic 3: a local voice that speaks English and Romanian (and 29 more languages), on the processor.

Measured on 2027-01-01 against Kokoro on four cores: the first sound of a short sentence after 0.5 s in place of
1.0 s, and Parakeet hears every word of both (of Piper's Romanian it doesn't). The model (about 400 MB, OpenRAIL-M)
is downloaded once. The `supertonic` package does the work; Pipecat has no service for it.
"""
import asyncio
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from loguru import logger
from pipecat.frames.frames import ErrorFrame, TTSAudioRawFrame
from pipecat.services.settings import TTSSettings
from pipecat.services.tts_service import TTSService

from brain.romanian import language_of
from core.paths import DATA_DIR
from voice.colour import pieces
from voice.parakeet import thread_options

FOLDER = DATA_DIR / "supertonic"
SLOWEST, FASTEST = 0.7, 2.0  # the package refuses to speak outside of these
VOICES = {"M1": "Max (male)", "M2": "Marcus (male, deep)", "M3": "Miles (male, calm)", "M4": "Mark (male, warm)", "M5": "Matt (male, bright)",
          "F1": "Fay (female)", "F2": "Flora (female, warm)", "F3": "Faith (female, calm)", "F4": "Freya (female, bright)", "F5": "Fiona (female, soft)"}
STEPS, CAREFUL_STEPS = 5, 10  # how often it goes over the sound: more is a little finer and takes longer


@lru_cache(maxsize=1)
def load():
    """The model, downloaded the first time; the voice and a preview share it."""
    from supertonic import TTS

    return TTS(model_dir=FOLDER, intra_op_num_threads=thread_options().intra_op_num_threads, inter_op_num_threads=1)


@dataclass
class SupertonicSettings(TTSSettings):
    """speed: 1.0 is normal (voice/reply_cache.py sets it for each phrase)."""

    speed: float = 1.0


class SupertonicService(TTSService):
    """Pipecat's side of it. language: what it speaks; both: English and Romanian, each phrase in its own."""

    speaks_both = True
    pause_scale = 1.0

    def __init__(self, voice: str, language: str = "en", both: bool = False, careful: bool = False, model=None, **kwargs):
        super().__init__(push_start_frame=True, push_stop_frames=True,
                         settings=SupertonicSettings(model="supertonic-3", voice=voice, language=language), **kwargs)
        self.model = model or load()
        self.language, self.both = language, both
        self.use(voice, careful)

    def use(self, voice: str, careful: bool):
        """Speak with this voice from now on. careful: finer, and slower to start."""
        self._settings.voice = voice
        self.look = self.model.get_voice_style(voice)
        self.steps = CAREFUL_STEPS if careful else STEPS
        self.voice_engine = f"supertonic-{self.steps}"

    def can_generate_metrics(self) -> bool:
        return True

    def language_for(self, text: str) -> str:
        return (language_of(text) if self.both else "") or self.language

    def make(self, text: str, language: str, speed: float) -> bytes:
        sound, _ = self.model.synthesize(text, voice_style=self.look, lang=language, total_steps=self.steps,
                                         speed=min(FASTEST, max(SLOWEST, 1.05 * speed)))
        return (np.clip(np.asarray(sound).reshape(-1), -1, 1) * 32767).astype(np.int16).tobytes()

    async def run_tts(self, text: str, context_id: str):
        speed, language, rate = self._settings.speed, self.language_for(text), self.model.sample_rate
        try:
            await self.start_tts_usage_metrics(text)
            for piece, pause in pieces(text):
                pcm = await asyncio.to_thread(self.make, piece, language, speed)
                await self.stop_ttfb_metrics()
                pcm += bytes(2 * int(rate * pause * self.pause_scale))
                step = 2 * (rate // 25)
                for start in range(0, len(pcm), step):
                    yield TTSAudioRawFrame(audio=pcm[start:start + step], sample_rate=rate, num_channels=1, context_id=context_id)
        except Exception as error:  # noqa: BLE001 - the answer stays written
            logger.warning(f"Supertonic couldn't speak ({type(error).__name__})")
            yield ErrorFrame(error="The voice on this PC failed.")
