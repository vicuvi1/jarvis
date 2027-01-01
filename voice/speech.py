"""What Jarvis says and how: voice system prompt, Haiku, and Piper or Kokoro with a fast
first chunk.

Kokoro sounds more natural; we only offer its English voices, so for any other language
Jarvis speaks with Piper (like Moonshine for speech recognition).
"""
import asyncio
import re
import time
from collections.abc import Callable
from contextlib import aclosing
from pathlib import Path

import anthropic
import httpx2
from loguru import logger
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
from core.loops import spawn
from core.paths import DATA_DIR
from core.providers import api_key
from core.writing import Writing
from voice import room
from voice.cartesia import CartesiaVoice
from voice.delivery import for_the_voice
from voice.edge import HOST, EdgeFirst, EdgeVoice
from voice.online_voice import HttpVoice, Online
from voice.reply_cache import ReplyCache, allowed
from voice.services import SERVICES
from voice.speech_plan import SpeechPlan, plan_speech, voice_key

TTS_OPTIONS = {
    "piper": "Fast - Piper",
    "kokoro": "Balanced - Kokoro int8",
    "natural": "Natural - Full Kokoro",
    "supertonic": "Quick and clear - Supertonic 3 (also Romanian, 400 MB once)",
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
    room.OWN_MIX: "My own mix",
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


def use_mix(tts, name: str, mix: dict[str, float]):
    """Speak with one Kokoro voice, or with two mixed."""
    if len(mix) == 2:
        add_blend(tts, name, mix)
    else:
        tts._settings.voice, tts.moods = name, None


def own_mix(local: dict) -> tuple:
    """(name, {voice: share}, accent) of the two Kokoro voices mixed in the voice room. The bigger share gives the accent."""
    from pipecat.transcriptions.language import Language

    real = [name for name in KOKORO_VOICES if name != room.OWN_MIX and name not in KOKORO_BLENDS]
    first, second = (local[name] if local[name] in real else usual for name, usual in (("first", "bm_george"), ("second", "af_heart")))
    share = local["share"] / 100
    leading = first if share >= 0.5 else second
    accent = Language.EN_GB if leading.startswith("b") else Language.EN_US
    mix = {first: 1.0} if first == second else {first: share, second: 1 - share}
    return f"mix-{first}-{second}-{local['share']}" if len(mix) == 2 else first, mix, accent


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

    def __init__(self, key: str, voice: str, how: str = ""):
        super().__init__(key)
        self.voice, self.how = voice, how  # how: the user's own words about how it should speak
        self.online = Online("api.openai.com")

    def sounds(self, text: str = "") -> str:
        return f"{self.model} {self.voice} {self.how}".strip()

    def body(self, text: str) -> dict:
        from voice.colour import mood

        return {"model": self.model, "voice": self.voice, "input": text, "response_format": "pcm",
                "instructions": self.how or OPENAI_TTS_INSTRUCTIONS.get(mood(text), OPENAI_TTS_INSTRUCTIONS["plain"])}


def online_voices(plan: SpeechPlan, settings: dict, edge: EdgeVoice | None, both: bool = False) -> tuple:
    """The online voices of the plan in the user's order, ready to be asked. edge: the edge-tts one."""
    made = []
    for place in plan.online:
        if place == "openai":
            knobs = room.knobs(settings, place)
            made.append(OpenAIVoice(voice_key(place), knobs["voice"], knobs["how"]))
        elif place == "cartesia":
            made.append(CartesiaVoice(voice_key(place), settings.get("cartesia_voice", ""), settings.get("cartesia_voice_ro", ""),
                                      settings["language"], both, room.knobs(settings, place)))
        elif place in SERVICES:
            made.append(SERVICES[place](voice_key(place), room.knobs(settings, place), settings["language"], both))
        elif edge:
            made.append(edge)
    return tuple(made)


def make_tts(language: str = "en", name: str = "piper", voice: str | None = None, online: tuple = (),
             online_only: bool = False, chunking: str = "current", local: dict | None = None, both: bool = False) -> TTSService:
    """Piper with the voice for the language (see LANGUAGES), or Kokoro for English.

    voice is a KOKORO_VOICES key for Kokoro, or a PIPER_VOICES key for English Piper.
    online: the online voices that speak before it, in the user's order (online_voices, voice/edge.py).

    Both Kokoro models wait for a natural phrase, with a bounded first chunk.
    chunking (SPEECH_CHUNKING) only changes how the online voices get the reply: "current"
    keeps it whole, "first_clause" speaks a first clause at once (PhraseAggregator).
    local: how the voice on this PC is set in the voice room (room.knobs). both: English and Romanian together.
    """
    local = local or room.knobs({}, "local")
    tts = _local_tts(language, name, voice, local, both, chunk_first_clause=not online)
    # Part of the reply cache's key: the two Kokoro models and Piper never share clips.
    tts.voice_engine = getattr(tts, "voice_engine", None) or tts_for_language(name, language)
    tts.voice_model = (name, voice)
    tts.local_speed, tts.pause_scale = local["speed"] / 100, local["pauses"] / 100
    if online:
        give_online(tts, online, online_only)
        tts.skip_warm_up = True
        chunks = PhraseAggregator if chunking == "first_clause" else WholeReplyAggregator
        tts._text_aggregator = chunks(
            aggregation_type=tts._text_aggregation_mode,
            language=tts._text_aggregator.language,
        )
    tts.cache_dir = DATA_DIR / "tts_cache"
    return tts


def give_online(tts, online: tuple, online_only: bool = False):
    """Let these online voices speak before the voice on this PC."""
    tts.order, tts.online_only = tuple(online), online_only
    tts.edge = next((one for one in online if one.place == "edge"), None)
    tts.online = Online(HOST) if tts.edge else None


def online_for(settings: dict, both: bool = False) -> tuple[SpeechPlan, tuple]:
    """The plan for these settings and its online voices."""
    plan = plan_speech(settings, both)
    edge = EdgeVoice(plan.voice, settings["edge_rate"], settings["edge_pitch"]) if plan.voice else None
    return plan, online_voices(plan, settings, edge, both)


def takes_voice(tts, settings: dict, both: bool = False) -> bool:
    """Whether change_voice is enough for these settings: the same model on this PC, and an online voice before
    it as there was before (the pieces a reply comes in depend on that)."""
    return (getattr(tts, "voice_model", None) == (settings["tts"], voice_for(settings))
            and bool(plan_speech(settings, both).online) == bool(tts.order))


def change_voice(tts, settings: dict, both: bool = False) -> tuple:
    """The voice room's settings for a voice that is there already, so no model is loaded again. Gives back the online
    voices it had before; whoever calls closes them."""
    local = room.knobs(settings, "local")
    plan, online = online_for(settings, both)
    before = tuple(getattr(tts, "order", ()))
    give_online(tts, online, plan.online_only)
    tts.local_speed, tts.pause_scale = local["speed"] / 100, local["pauses"] / 100
    if settings["tts"] == "supertonic":
        tts.use(local["voice"], local["careful"])
    elif hasattr(tts, "use_polish"):
        tts.use_polish = local["warm"]
        if settings["kokoro_voice"] == room.OWN_MIX:
            name, mix, accent = own_mix(local)
            tts._settings.language = tts.language_to_service_language(accent)
            use_mix(tts, name, mix)
    return before


def _download_whole(url: str, path: Path):
    """A model file only gets its name once all of it is there: Pipecat 1.18 writes it in place, and a
    download that broke off would be taken for the model at every later start."""
    from pipecat.services.kokoro.tts import _download_file

    if not path.exists():
        part = path.with_name(path.name + ".part")
        _download_file(url, part)
        part.replace(path)


def _local_tts(language: str, name: str, voice: str | None, local: dict, both: bool,
               chunk_first_clause: bool = True) -> TTSService:
    if name == "supertonic":
        from voice.supertonic import SupertonicService

        class CachedSupertonic(ReplyCache, EdgeFirst, SupertonicService):
            pass

        tts = CachedSupertonic(voice=local["voice"], language=language, both=both, careful=local["careful"])
        tts.english_delivery = language == "en"
        return use_first_clause_chunks(tts, KOKORO_FIRST_CHUNK_MAX_WORDS) if chunk_first_clause else tts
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
        if voice == room.OWN_MIX:
            selected, mix, accent = own_mix(local)
        tts = CachedKokoro(
            model_path=str(model_path) if name == "kokoro" else None,
            settings=KokoroTTSService.Settings(voice=next(iter(mix)), language=accent),
        )
        tts.blend_speed = speed
        if len(mix) == 2:
            add_blend(tts, selected, mix)
        tts.use_polish = local["warm"]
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
# The connection to Claude: how long it is kept without a question, for how long after its last use it
# surely still works, and how long opening it may take.
KEEP_LINE_SECS = 300
LINE_SURE_SECS = 60
OPEN_LINE_SECS = 5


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
    """The Claude service with usage counting. on_writing hears what Claude is writing in a long tool call."""

    on_writing: Callable[[dict | None], None] | None = None
    opening: asyncio.Task | None = None
    used_at = float("-inf")

    def prepare(self):
        """Open the connection to Claude while the user still talks, so the question doesn't wait for it."""
        opening = self.opening and not self.opening.done()
        if not opening and time.monotonic() - self.used_at > LINE_SURE_SECS:
            self.opening = spawn(self._open_line(), "the connection to Claude")

    async def _open_line(self):
        """Looks the model up: free, and nothing of the user goes along."""
        try:
            await self._client.models.retrieve(LLM_MODEL, timeout=OPEN_LINE_SECS)
            self.used_at = time.monotonic()
        except Exception as error:  # noqa: BLE001 - the question itself says what is wrong
            logger.debug(f"No connection to Claude ahead of time ({type(error).__name__})")

    async def _create_message_stream(self, api_call, params):
        answer = await super()._create_message_stream(api_call, params)
        self.used_at = time.monotonic()
        return self.watched(answer) if self.on_writing else answer

    async def watched(self, answer):
        writing = Writing(self.on_writing)
        try:
            async for event in answer:
                writing.on_event(event)
                yield event
        finally:
            writing.over()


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


def claude_line(key: str) -> anthropic.AsyncAnthropic:
    """A client that keeps its connection between two questions. The library alone closes it after
    5 quiet seconds, and then each question opens a new one first."""
    limits = httpx2.Limits(max_connections=20, max_keepalive_connections=5, keepalive_expiry=KEEP_LINE_SECS)
    return anthropic.AsyncAnthropic(api_key=key, http_client=anthropic.DefaultAsyncHttpxClient(limits=limits))


def make_llm(api_key: str, language: str = "en", both: bool = False) -> CountingLLM:
    return CountingLLM(
        api_key=api_key,
        client=claude_line(api_key),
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
