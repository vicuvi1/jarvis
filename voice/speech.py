"""What Jarvis says and how: voice system prompt, Haiku, and Piper or Kokoro with a fast
first chunk.

Kokoro sounds more natural; we only offer its English voices, so for any other language
Jarvis speaks with Piper (like Moonshine for speech recognition).
"""
import asyncio
import re
from collections.abc import Callable
from contextlib import aclosing
from pathlib import Path

from pipecat.metrics.metrics import LLMTokenUsage
from pipecat.services.anthropic.llm import AnthropicLLMService
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.services.piper.tts import PiperTTSService
from pipecat.services.tts_service import TTSService
from pipecat.utils.text.base_text_aggregator import Aggregation, TextType
from pipecat.utils.text.simple_text_aggregator import SimpleTextAggregator

from brain.prompts import (
    BOTH,  # noqa: F401
    LANGUAGES,
    LLM_MODEL,
    VOICE_SYSTEM_PROMPT,  # noqa: F401
    voice_prompt,
)
from core.paths import DATA_DIR
from core.providers import api_key
from core.settings import env_var
from voice.cartesia import CartesiaVoice
from voice.delivery import for_the_voice
from voice.edge import HOST, EdgeFirst, EdgeVoice
from voice.online_voice import HttpVoice, Online
from voice.reply_cache import ReplyCache, allowed
from voice.speech_plan import KEYS, SpeechPlan

TTS_OPTIONS = {
    "piper": "Fast - Piper",
    "kokoro": "Balanced - Kokoro int8",
    "natural": "Natural - Full Kokoro",
}
ENGLISH_ONLY_TTS = {"kokoro", "natural"}
KOKORO_VOICES = {
    "bm_george_fable": "George + Fable (male, UK)",
    "bm_george": "George (male, UK)",
    "bm_lewis": "Lewis (male, UK)",
    "bm_daniel": "Daniel (male, UK)",
    "bm_fable": "Fable (male, UK)",
    "am_michael": "Michael (male, US)",
    "am_fenrir": "Fenrir (male, US)",
    "am_adam": "Adam (male, US)",
    "am_eric": "Eric (male, US)",
    "am_liam": "Liam (male, US)",
    "am_onyx": "Onyx (male, US)",
    "am_echo": "Echo (male, US)",
    "af_heart": "Heart (female, US)",
    "af_bella": "Bella (female, US)",
    "af_nicole": "Nicole (female, US)",
    "af_sarah": "Sarah (female, US)",
    "af_nova": "Nova (female, US)",
    "bf_emma": "Emma (female, UK)",
    "bf_isabella": "Isabella (female, UK)",
    "bf_lily": "Lily (female, UK)",
}
# Our own voices, mixed from Kokoro's: name -> ({voice: share}, speed).
# The user picked George + Fable from samples (2026-12-13): warmer and less robotic.
KOKORO_BLENDS = {
    "bm_george_fable": ({"bm_george": 0.6, "bm_fable": 0.4}, 0.98),
}
PIPER_VOICES = {
    "en_US-ryan-medium": "Ryan (male, US)",
    "en_US-joe-medium": "Joe (male, US)",
    "en_GB-alan-medium": "Alan (male, UK)",
    "en_GB-northern_english_male-medium": "Northern English (male, UK)",
    "en_US-lessac-medium": "Lessac (female, US)",
    "en_US-amy-medium": "Amy (female, US)",
}
KOKORO_MODEL_FILE = "kokoro-v1.0.int8.onnx"
KOKORO_MODEL_FOLDER = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
FIRST_CHUNK_MAX_WORDS = 8
KOKORO_FIRST_CHUNK_MAX_WORDS = 6
# Kokoro's first chunk is cut before one of these once it has KOKORO_FIRST_CHUNK_MAX_WORDS words:
# "It looks like rain today | and tomorrow" sounds natural, a cut after "the" does not.
CUT_BEFORE = {"and", "but", "so", "or", "the", "because", "which", "that", "when", "while",
              "if", "then", "with", "for"}
KOKORO_FIRST_CHUNK_CAP = 10
WARM_UP_TEXT = "Done."
FIRST_CHUNK_BREAKS = ",;:.!?—"
EDGE_CHUNK_MIN_WORDS = 14
# Phase 09: how replies are cut for the voice (setting speech_chunking). "current" is the
# behaviour before the phase and stays the default until real measurements favour the other.
SPEECH_CHUNKING = {
    "first_clause": "First clause at once, then longer phrases (default)",
    "current": "Whole reply: the online voice waits for all of it",
}
# The candidate's first piece: a whole sentence or a clause of at least this many words (a
# shorter one leaves a pause while the next piece is made), cut before a joining word only
# after PHRASE_FIRST_MAX_WORDS.
PHRASE_FIRST_MIN_WORDS = 4
PHRASE_FIRST_MAX_WORDS = 14
ABBREVIATIONS = {"dr.", "mr.", "mrs.", "ms.", "prof.", "st.", "jr.", "sr.", "vs.", "etc.",
                 "e.g.", "i.e.", "approx.", "no.", "nr.", "dl.", "dna."}
INITIALS = re.compile(r"(?:[^\W\d_]\.)+")
# A comma after these belongs to a date ("Tuesday, December 22, at 9"), not a clause.
DATE_WORDS = {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
              "january", "february", "march", "april", "may", "june", "july", "august",
              "september", "october", "november", "december", "luni", "marți", "miercuri",
              "joi", "vineri", "sâmbătă", "duminică", "ianuarie", "februarie", "martie", "aprilie",
              "mai", "iunie", "iulie", "septembrie", "octombrie", "noiembrie", "decembrie"}
CLOSERS = "\"')]»”’"
# Generic replies the candidate makes ahead of time after start (all in the reply cache's
# COMMON list, so nothing personal). WARM_PAUSE_SECS between them leaves the CPU to the rest.
WARM_PHRASES = ("Okay.", "Done.", "Let me check.", "One moment.", "Sure.", "Got it.", "Paused.", "Playing.",
                "Hey, what can I do for you?", "Yes, I can hear you.", "Noted.", "Okay, I won't.", "Next one.",
                "Muted.", "Sound is back on.", "You're welcome.", "Nothing is playing right now.")
WARM_PHRASES_RO = ("Gata.", "Mai tare.", "Mai încet.", "Pauză.", "Merge mai departe.", "Următoarea.",
                   "Am oprit sunetul.", "Am pornit sunetul.", "Bine, nu fac asta.", "Verific acum.", "Sigur.",
                   "Cu plăcere.")
WARM_PAUSE_SECS = 0.5
# Context ids of phrases made ahead of time: never played, never offered again (phase 10).
WARM_CONTEXT = "warm-up-"


class WholeReplyAggregator(SimpleTextAggregator):
    """Keeps short edge-tts replies in one piece so Microsoft's server speaks every sentence
    continuously without a reconnect pause between sentences."""

    def __init__(self, min_words: int = EDGE_CHUNK_MIN_WORDS, **kwargs):
        super().__init__(**kwargs)
        self.min_words = min_words
        self._held = ""

    async def aggregate(self, text: str):
        if self._aggregation_type == TextType.TOKEN:
            async for aggregation in super().aggregate(text):
                yield aggregation
            return
        async for aggregation in super().aggregate(text):
            self._held = (self._held + " " + aggregation.text).strip()
            if len(self._held.split()) >= self.min_words:
                yield Aggregation(text=self._held, type=TextType.SENTENCE)
                self._held = ""

    async def flush(self):
        held, self._held = self._held, ""
        tail = await super().flush()
        combined = (held + " " + (tail.text if tail else "")).strip()
        return Aggregation(text=combined, type=TextType.SENTENCE) if combined else None

    async def handle_interruption(self):
        self._held = ""
        await super().handle_interruption()

    async def reset(self):
        self._held = ""
        await super().reset()


def keeps_going(word: str) -> bool:
    """Punctuation after this word does not end a phrase: an abbreviation ("Dr.", "e.g."), an
    initial ("J.", "U.S."), or a number, time or date with its comma ("22," "456,")."""
    bare = word.rstrip(CLOSERS)
    lower = bare.lower()
    if lower in ABBREVIATIONS or INITIALS.fullmatch(bare):
        return True
    if bare.endswith((",", ";", ":")):
        return any(char.isdigit() for char in bare) or lower[:-1] in DATE_WORDS
    return False


class PhraseAggregator(SimpleTextAggregator):
    """Phase 09 candidate (setting speech_chunking "first_clause"), for the online voice: the
    first piece is a complete sentence or clause as soon as it is written, the rest is held
    like WholeReplyAggregator does (pieces of at least min_words, the remainder at the end).

    A piece only ends at whitespace after punctuation, so "3.5", "$1,299.99" and "9:30" are
    never cut, and never after an abbreviation, an initial or a date's comma."""

    def __init__(self, min_words: int = EDGE_CHUNK_MIN_WORDS, **kwargs):
        super().__init__(**kwargs)
        self.min_words = min_words
        self.first_sent = False
        self._held = ""

    async def aggregate(self, text: str):
        if self._aggregation_type == TextType.TOKEN:
            async for aggregation in super().aggregate(text):
                yield aggregation
            return
        for i, char in enumerate(text):
            if self.first_sent:
                async for aggregation in self._later(text[i:]):
                    yield aggregation
                return
            self._text += char
            if char.isspace() and (end := self._first_piece_end()):
                piece, self._text = self._text[:end].strip(), self._text[end:].lstrip()
                self.first_sent = True
                yield Aggregation(text=piece, type=TextType.SENTENCE)

    def _first_piece_end(self) -> int:
        """Where the first piece ends in the text so far (0: not yet)."""
        words = self._text.split()
        if not words:
            return 0
        last = words[-1]
        if keeps_going(last):
            return 0
        bare = last.rstrip(CLOSERS)
        if bare.endswith((".", "!", "?", "…")):
            return len(self._text) if len(words) >= 2 else 0
        if bare.endswith((",", ";", ":")) or bare in ("—", "–"):
            return len(self._text) if len(words) >= PHRASE_FIRST_MIN_WORDS else 0
        # Start on a natural conjunction in either language, even before a long sentence ends.
        if len(words) > 8 and last.lower() in {"but", "because", "while", "dar", "deoarece", "fiindcă", "însă"}:
            return self._text.rstrip().rfind(last)
        if len(words) > PHRASE_FIRST_MAX_WORDS and last.lower() in CUT_BEFORE | {"și", "sau", "apoi", "dacă"}:
            return self._text.rstrip().rfind(last)
        return 0

    async def _later(self, text: str):
        async for sentence in super().aggregate(text):
            self._held = (self._held + " " + sentence.text).strip()
            if len(self._held.split()) >= self.min_words:
                yield Aggregation(text=self._held, type=TextType.SENTENCE)
                self._held = ""

    async def flush(self):
        held, self._held, self.first_sent = self._held, "", False
        tail = await super().flush()
        combined = (held + " " + (tail.text if tail else "")).strip()
        return Aggregation(text=combined, type=TextType.SENTENCE) if combined else None

    async def handle_interruption(self):
        self._held, self.first_sent = "", False
        await super().handle_interruption()

    async def reset(self):
        self._held, self.first_sent = "", False
        await super().reset()


class FirstClauseAggregator(SimpleTextAggregator):
    """Splits each reply for TTS: the first chunk ends at the first clause break or after
    FIRST_CHUNK_MAX_WORDS words, every later chunk is a full sentence.

    Wait for whitespace after numeric punctuation to keep "1,000" and "3.5" intact.
    """

    def __init__(self, max_first_words: int = FIRST_CHUNK_MAX_WORDS, **kwargs):
        super().__init__(**kwargs)
        self.max_first_words = max_first_words
        self.first_chunk_sent = False
        self.carry = ""

    async def aggregate(self, text: str):
        if self.first_chunk_sent or self._aggregation_type == TextType.TOKEN:
            async for aggregation in super().aggregate(text):
                yield aggregation
            return
        for i, char in enumerate(text):
            self._text += char
            # A complete question or exclamation can start before the next token.
            end = (char in "!?" and i == len(text) - 1 and len(self._text.strip()) > 1
                   and all(word.isalpha() for word in self._text[:-1].split()))
            if end or (char.isspace() and self._first_chunk_ready()):
                chunk = self._text.strip()
                self._text = ""
                if self.carry:
                    chunk = chunk[:-len(self.carry)].rstrip()
                    self._text, self.carry = self.carry + " ", ""
                self.first_chunk_sent = True
                yield Aggregation(text=chunk, type=TextType.SENTENCE)
                async for aggregation in super().aggregate(text[i + 1 :]):
                    yield aggregation
                return

    def _first_chunk_ready(self) -> bool:
        words = self._text.split()
        if not words:
            return False
        last = words[-1].lower()
        if keeps_going(words[-1]):
            return False
        if self.max_first_words == KOKORO_FIRST_CHUNK_MAX_WORDS:
            # 4-6 words: Kokoro needs ~0.3 s + ~0.09 s per word, so a short first chunk speaks
            # sooner and the next one is ready long before it ends.
            if last.endswith((".", "!", "?", '!"', '?"', '."')):
                return True
            if last.endswith((",", ";", ":", "—")):
                return len(words) >= 3
            if len(words) > self.max_first_words and last in CUT_BEFORE:
                self.carry = words[-1]
                return True
            if len(words) < KOKORO_FIRST_CHUNK_CAP:
                return False
            # Prefer a complete phrase to a hard cut after a determiner, verb or number.
            return not (len(words) < KOKORO_FIRST_CHUNK_CAP + 4 and (last in {"a", "an", "the", "to", "your", "my", "and", "or", "at", "in", "on", "for", "with", "of", "but", "is", "are", "will", "have", "can", "might", "would", "should", "from", "that", "by", "not"} or last[0].isdigit() or words[-1].istitle()))
        if last[-1] in FIRST_CHUNK_BREAKS:
            return True
        # Give a short phrase one or two more words to finish a name or noun.
        if self.max_first_words < FIRST_CHUNK_MAX_WORDS and len(words) < self.max_first_words + 2 and last in {
            "a", "an", "the", "to", "your", "my", "and", "or", "at", "in", "on", "for", "with", "of", "but"
        }:
            return False
        return len(words) >= self.max_first_words

    async def flush(self):
        self.first_chunk_sent = False
        self.carry = ""
        return await super().flush()

    async def handle_interruption(self):
        self.first_chunk_sent = False
        self.carry = ""
        await super().handle_interruption()

    async def reset(self):
        self.first_chunk_sent = False
        self.carry = ""
        await super().reset()


def use_first_clause_chunks(tts: TTSService,
                            max_first_words: int = FIRST_CHUNK_MAX_WORDS) -> TTSService:
    """Make a TTS service chunk text with FirstClauseAggregator instead of whole sentences.

    Pipecat 1.18 has no constructor argument for a custom text aggregator, so this swaps
    the private attribute after setup.
    """
    tts._text_aggregator = FirstClauseAggregator(
        max_first_words=max_first_words,
        aggregation_type=tts._text_aggregation_mode,
        language=tts._text_aggregator.language,
    )
    return tts


def tts_for_language(name: str, language: str) -> str:
    """The TTS to use: an English-only choice falls back to Piper for other languages."""
    if language != "en" and name in ENGLISH_ONLY_TTS:
        return "piper"
    return name


def voice_for(settings: dict) -> str:
    """The chosen voice for the engine that will speak: a Kokoro or an English Piper voice."""
    if tts_for_language(settings["tts"], settings["language"]) == "piper":
        return settings["piper_voice"]
    return settings["kokoro_voice"]


def add_blend(tts, name: str, mix: dict[str, float]) -> None:
    """Mix Kokoro voices into a new one and make the TTS speak with it.

    Pipecat only accepts a voice that is in Kokoro's voices file, so the TTS starts with the
    first voice of the mix and switches once the blend is added to its voice list.
    """
    from voice.colour import mood_voices

    kokoro = tts._kokoro
    voices = {key: kokoro.voices[key] for key in kokoro.voices}
    voices[name] = sum(share * voices[voice] for voice, share in mix.items())
    voices.update(mood_voices(voices, name, mix))
    kokoro.voices = voices
    tts._settings.voice = name
    tts.moods = {key.split(":")[1]: key for key in voices if key.startswith(name + ":")}


OPENAI_TTS_INSTRUCTIONS = {
    "plain": "Speak warmly, naturally and concisely like a sharp friend.",
    "happy": "Speak with a light, upbeat lift, natural and concise like a sharp friend.",
    "serious": "Speak calmly, steadily and with gentle care, clear and unhurried.",
    "warm": "Speak warmly and reassuringly, relaxed and concise like a close friend.",
}


class OpenAIVoice(HttpVoice):
    """OpenAI's online voice. It gets a word about the mood of each phrase."""

    place = "openai"
    url = "https://api.openai.com/v1/audio/speech"
    warm_url = "https://api.openai.com/v1/models"
    model = "gpt-4o-mini-tts"

    def __init__(self, key: str, voice: str):
        super().__init__(key)
        self.voice = voice
        self.online = Online("api.openai.com")

    def sounds(self, text: str = "") -> str:
        return f"{self.model} {self.voice}"

    def body(self, text: str) -> dict:
        from voice.colour import mood

        return {"model": self.model, "voice": self.voice, "input": text, "response_format": "pcm",
                "instructions": OPENAI_TTS_INSTRUCTIONS.get(mood(text), OPENAI_TTS_INSTRUCTIONS["plain"])}


def online_voices(plan: SpeechPlan, settings: dict, edge: EdgeVoice | None, both: bool = False) -> tuple:
    """The online voices of the plan in the user's order, ready to be asked. edge: the edge-tts one."""
    made = []
    for place in plan.online:
        if place == "openai":
            made.append(OpenAIVoice(env_var(KEYS[place]), env_var("OPENAI_TTS_VOICE") or "ash"))
        elif place == "cartesia":
            made.append(CartesiaVoice(env_var(KEYS[place]), settings.get("cartesia_voice", ""),
                                      settings.get("cartesia_voice_ro", ""), settings["language"], both))
        elif edge:
            made.append(edge)
    return tuple(made)


def make_tts(language: str = "en", name: str = "piper", voice: str | None = None,
             online: tuple = (), online_only: bool = False, chunking: str = "current") -> TTSService:
    """Piper with the voice for the language (see LANGUAGES), or Kokoro for English.

    voice is a KOKORO_VOICES key for Kokoro, or a PIPER_VOICES key for English Piper.
    online: the online voices that speak before it, in the user's order (online_voices, voice/edge.py).

    Both Kokoro models wait for a natural phrase, with a bounded first chunk.
    chunking (SPEECH_CHUNKING) only changes how the online voices get the reply: "current"
    keeps it whole, "first_clause" speaks a first clause at once (PhraseAggregator).
    """
    tts = _local_tts(language, name, voice, chunk_first_clause=not online)
    # Part of the reply cache's key: the two Kokoro models and Piper never share clips.
    tts.voice_engine = tts_for_language(name, language)
    if online:
        tts.order, tts.online_only = tuple(online), online_only
        tts.edge = next((one for one in online if one.place == "edge"), None)
        tts.online = Online(HOST) if tts.edge else None
        tts.skip_warm_up = True
        chunks = PhraseAggregator if chunking == "first_clause" else WholeReplyAggregator
        tts._text_aggregator = chunks(
            aggregation_type=tts._text_aggregation_mode,
            language=tts._text_aggregator.language,
        )
    tts.cache_dir = DATA_DIR / "tts_cache"
    return tts


def _download_whole(url: str, path: Path):
    """A model file only gets its name once all of it is there: Pipecat 1.18 writes it in place, and a
    download that broke off would be taken for the model at every later start."""
    from pipecat.services.kokoro.tts import _download_file

    if not path.exists():
        part = path.with_name(path.name + ".part")
        _download_file(url, part)
        part.replace(path)


def _local_tts(language: str, name: str, voice: str | None,
               chunk_first_clause: bool = True) -> TTSService:
    if tts_for_language(name, language) in ENGLISH_ONLY_TTS:
        from pipecat.services.kokoro.tts import KOKORO_CACHE_DIR, KokoroTTSService

        model_path = KOKORO_CACHE_DIR / KOKORO_MODEL_FILES[name]
        _download_whole(KOKORO_MODEL_FOLDER + model_path.name, model_path)
        _download_whole(KOKORO_MODEL_FOLDER + "voices-v1.0.bin", KOKORO_CACHE_DIR / "voices-v1.0.bin")
        from voice.colour import Colour

        class CachedKokoro(ReplyCache, EdgeFirst, Colour, KokoroTTSService):
            pass

        from pipecat.transcriptions.language import Language

        selected = voice if voice in KOKORO_VOICES else "bm_george"
        accent = Language.EN_GB if selected.startswith("b") else Language.EN_US
        mix, speed = KOKORO_BLENDS.get(selected, ({selected: 1.0}, 1.0))
        tts = CachedKokoro(
            model_path=str(model_path) if name == "kokoro" else None,
            settings=KokoroTTSService.Settings(voice=next(iter(mix)), language=accent),
        )
        tts.blend_speed = speed
        if selected in KOKORO_BLENDS:
            add_blend(tts, selected, mix)
        tts.english_delivery = True
        return use_first_clause_chunks(tts, KOKORO_FIRST_CHUNK_MAX_WORDS) if chunk_first_clause else tts
    if language != "en" or voice not in PIPER_VOICES:
        voice = LANGUAGES[language][1]
    class CachedPiper(ReplyCache, EdgeFirst, PiperTTSService):
        pass

    tts = CachedPiper(settings=PiperTTSService.Settings(voice=voice))
    tts.english_delivery = language == "en"
    return use_first_clause_chunks(tts) if chunk_first_clause else tts


def in_pieces(text: str, longest: int = 600) -> list[str]:
    """A long text in parts of whole sentences, so the voice starts soon and Stop takes effect."""
    pieces = [""]
    for sentence in re.split(r"(?<=[.!?…])\s+|\n+", text.strip()):
        if pieces[-1] and len(pieces[-1]) + len(sentence) > longest:
            pieces.append("")
        pieces[-1] = f"{pieces[-1]} {sentence}".strip()
    return [piece for piece in pieces if piece]


async def without_signs(text: str, text_type: str) -> str:
    return for_the_voice(text)


async def pronounce_english(text: str, text_type: str) -> str:
    """Spell common technical initialisms only on the way to the voice."""
    return re.sub(r"\b(?:CPU|GPU|API|USB|URL|GPT|SSD|HTML|PDF|AI)\b",
                  lambda match: " ".join(match[0]), text)


# Haiku 5.5 everyday turns disable thinking for < 1 s latency; upgraded Sonnet/Opus turns
# use adaptive thinking with drop_block so interrupted replies / memory changes never 400.
NO_THINKING = {"type": "disabled"}
THINKING = {"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}}
BETA_HEADER = "interleaved-thinking-2025-05-14,thinking-binding-controls-2026-08-01"


def thinking_extra(enabled: bool) -> dict:
    return {"thinking": THINKING if enabled else NO_THINKING,
            "extra_headers": {"anthropic-beta": BETA_HEADER}}


class CountsUsage:
    """Tells on_usage the token counts of every reply (for the cost log). Pipecat calls
    start_llm_usage_metrics once per reply."""

    on_usage: Callable[[LLMTokenUsage], None] | None = None

    async def start_llm_usage_metrics(self, tokens: LLMTokenUsage):
        if self.on_usage:
            self.on_usage(tokens)
        await super().start_llm_usage_metrics(tokens)


class CountingLLM(CountsUsage, AnthropicLLMService):
    """The Claude service with usage counting."""


class OtherLLM(CountsUsage, OpenAILLMService):
    """Any provider with an OpenAI-compatible API (core/providers.py), with usage counting."""

    supports_developer_role = False


def make_other_llm(provider: dict, language: str = "en", both: bool = False) -> OtherLLM:
    """The provider the user chose to answer instead of Claude."""
    return OtherLLM(
        api_key=api_key(provider),
        base_url=provider["base_url"],
        settings=OpenAILLMService.Settings(
            model=provider["model"], system_instruction=voice_prompt(language, both)),
    )


def make_llm(api_key: str, language: str = "en", both: bool = False) -> CountingLLM:
    return CountingLLM(
        api_key=api_key,
        settings=AnthropicLLMService.Settings(
            model=LLM_MODEL,
            system_instruction=voice_prompt(language, both),
            enable_prompt_caching=True,
            system_prompt_cache_ttl="1h",
            effort=None,
            extra=thinking_extra(False),
        ),
    )


async def warm_up(tts: TTSService):
    """Speak a word into nothing, so the first real answer doesn't wait for the voice model
    to load (Kokoro's first sentence takes ~1.8 s, later ones ~0.4 s)."""
    if getattr(tts, "skip_warm_up", False):
        return
    async for _ in tts.run_tts(WARM_UP_TEXT, "warm-up"):
        pass


def phrases_to_warm(language: str, both: bool) -> tuple[str, ...]:
    """The generic replies in the languages Jarvis answers in (both: English and Romanian)."""
    if both:
        return WARM_PHRASES + WARM_PHRASES_RO
    return WARM_PHRASES_RO if language == "ro" else WARM_PHRASES if language == "en" else ()


async def warm_phrases(tts, idle: Callable[[], bool], phrases=WARM_PHRASES,
                       pause: float = WARM_PAUSE_SECS) -> int:
    """Phase 09 candidate: make a few generic replies ahead of time, so their first use plays
    from the reply cache. Only phrases the reply cache allows (never anything personal), one at
    a time, nothing is played, and it stops at once when idle() says Jarvis is listening,
    recognising, thinking or speaking. Returns how many were made."""
    made = 0
    kept = {name: getattr(tts, name) for name in ("last_voice", "fallback", "from_cache")
            if hasattr(tts, name)}
    try:
        for number, phrase in enumerate(phrases):
            if not allowed(phrase):
                continue
            if not idle():
                break
            async with aclosing(tts.run_tts(phrase, f"{WARM_CONTEXT}{number}")) as frames:
                async for _ in frames:
                    if not idle():
                        return made
            made += 1
            await asyncio.sleep(pause)
    finally:
        for name, value in kept.items():
            setattr(tts, name, value)
    return made


HUGGING_FACE_MODELS = Path.home() / ".cache" / "huggingface" / "hub"
SPEECH_CACHE_DIR = Path.home() / ".cache" / "pipecat"
PARAKEET_FOLDER = "models--istupakov--parakeet-tdt-0.6b-v2-onnx"
PARAKEET_MULTI_FOLDER = "models--istupakov--parakeet-tdt-0.6b-v3-onnx"
KOKORO_MODEL_FILES = {"kokoro": KOKORO_MODEL_FILE, "natural": "kokoro-v1.0.onnx"}


def stt_model_folder(stt: str, language: str,
                     hf_root: Path = HUGGING_FACE_MODELS) -> Path | None:
    """Where the chosen speech recognition keeps its downloaded model."""
    if language == "ro" and stt == "parakeet":
        stt = "parakeet-multi"
    elif language != "en":
        stt = "whisper-small" if stt in ("parakeet", "moonshine-base") else stt.removesuffix(".en")
    if stt == "parakeet":
        return hf_root / PARAKEET_FOLDER
    if stt == "parakeet-multi":
        return hf_root / PARAKEET_MULTI_FOLDER
    if stt.startswith("whisper-"):
        return hf_root / f"models--Systran--faster-{stt}"
    return None


def voice_model_files(tts: str, language: str,
                      cache_root: Path = SPEECH_CACHE_DIR) -> list[Path]:
    """Downloaded voice model files for the chosen voice and language."""
    if tts in KOKORO_MODEL_FILES and language == "en":
        return list((cache_root / "kokoro-onnx").glob(KOKORO_MODEL_FILES[tts]))
    return list((cache_root / "piper").glob(f"{language}_*.onnx"))
