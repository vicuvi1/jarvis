"""Shared pieces of the spike scripts: voice prompt, fast-start TTS chunking, LLM, VAD, logging."""
import os
import sys

from loguru import logger
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.processors.aggregators.llm_response_universal import LLMUserAggregatorParams
from pipecat.services.anthropic.llm import AnthropicLLMService
from pipecat.services.piper.tts import PiperTTSService
from pipecat.turns.user_stop.speech_timeout_user_turn_stop_strategy import (
    SpeechTimeoutUserTurnStopStrategy,
)
from pipecat.turns.user_turn_strategies import UserTurnStrategies
from pipecat.utils.text.base_text_aggregator import Aggregation, TextType
from pipecat.utils.text.simple_text_aggregator import SimpleTextAggregator

VOICE_SYSTEM_PROMPT = (
    "You are Jarvis, a personal voice assistant. Everything you write is spoken aloud.\n"
    "- Start with a very short first sentence, under 8 words, that gives the answer.\n"
    "- Then add one or two short sentences of detail only if they help.\n"
    "- Keep answers brief unless the user asks for more.\n"
    "- Plain spoken English only: no markdown, lists, emoji or symbols."
)
DEFAULT_VAD_STOP_SECS = 0.3
FIRST_CHUNK_MAX_WORDS = 8
FIRST_CHUNK_BREAKS = ",;:.!?—"


class FirstClauseAggregator(SimpleTextAggregator):
    """Splits each reply for TTS: the first chunk ends at the first clause break or after
    FIRST_CHUNK_MAX_WORDS words, every later chunk is a full sentence.

    Breaks are only checked when a space arrives, so "1,000" and "3.5" are never split.
    """

    def __init__(self, max_first_words: int = FIRST_CHUNK_MAX_WORDS, **kwargs):
        super().__init__(**kwargs)
        self.max_first_words = max_first_words
        self.first_chunk_sent = False

    async def aggregate(self, text: str):
        if self.first_chunk_sent or self._aggregation_type == TextType.TOKEN:
            async for aggregation in super().aggregate(text):
                yield aggregation
            return
        for i, char in enumerate(text):
            self._text += char
            if char.isspace() and self._first_chunk_ready():
                chunk = self._text.strip()
                self._text = ""
                self.first_chunk_sent = True
                yield Aggregation(text=chunk, type=TextType.SENTENCE)
                async for aggregation in super().aggregate(text[i + 1 :]):
                    yield aggregation
                return

    def _first_chunk_ready(self) -> bool:
        words = self._text.split()
        if not words:
            return False
        return words[-1][-1] in FIRST_CHUNK_BREAKS or len(words) >= self.max_first_words

    async def flush(self):
        self.first_chunk_sent = False
        return await super().flush()

    async def handle_interruption(self):
        self.first_chunk_sent = False
        await super().handle_interruption()

    async def reset(self):
        self.first_chunk_sent = False
        await super().reset()


class FastStartPiperTTS(PiperTTSService):
    """Piper TTS that uses FirstClauseAggregator instead of whole-sentence chunking.

    Pipecat 1.18 has no constructor argument for a custom text aggregator, so this swaps
    the private attribute after setup.
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._text_aggregator = FirstClauseAggregator(
            aggregation_type=self._text_aggregation_mode,
            language=self._text_aggregator.language,
        )


def make_tts(voice: str, chunking: str, download_dir=None):
    """chunking: "clause" (fast first chunk) or "sentence" (Pipecat default)."""
    tts_class = FastStartPiperTTS if chunking == "clause" else PiperTTSService
    kwargs = {"download_dir": download_dir} if download_dir else {}
    return tts_class(settings=PiperTTSService.Settings(voice=voice), **kwargs)


def make_llm():
    return AnthropicLLMService(
        api_key=os.environ["ANTHROPIC_API_KEY"],
        settings=AnthropicLLMService.Settings(
            model="claude-haiku-5-5",
            enable_prompt_caching=True,
        ),
    )


def make_user_params(vad_stop_secs: float) -> LLMUserAggregatorParams:
    return LLMUserAggregatorParams(
        vad_analyzer=SileroVADAnalyzer(params=VADParams(stop_secs=vad_stop_secs)),
        user_turn_strategies=UserTurnStrategies(
            stop=[SpeechTimeoutUserTurnStopStrategy(user_speech_timeout=0.0)]
        ),
    )


def setup_logging(debug: bool):
    """Pipecat logs at DEBUG by default; show only warnings and errors unless --debug."""
    logger.remove()
    logger.add(sys.stderr, level="DEBUG" if debug else "WARNING")
