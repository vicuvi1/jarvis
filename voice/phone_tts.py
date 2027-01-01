"""Synthesize MP3 speech for the phone companion app using Jarvis's real configured voice
(Cartesia, OpenAI gpt-4o-mini-tts or Microsoft Edge neural voices in the user's order, with automatic
English/Romanian switching). No Pipecat imports so plugins stay decoupled from the voice pipeline."""
import asyncio
import io
import re
from dataclasses import dataclass

import edge_tts
import httpx
from loguru import logger

from brain.romanian import language_of
from core.replies import spoken_part
from voice import cartesia, room
from voice.delivery import for_the_voice
from voice.services import SERVICES
from voice.speech_plan import edge_voice_for, plan_speech, voice_key

MAX_SPEAK_CHARS = 1500
TTS_TIMEOUT_SECS = 8.0
OPENAI_SPEECH_URL = "https://api.openai.com/v1/audio/speech"


RATE = re.compile(r"[+-][0-9]{1,3}%")
PITCH = re.compile(r"[+-][0-9]{1,3}Hz")
SILENCE_SECS = 0.3


@dataclass(frozen=True)
class Spoken:
    """An answer for the phone. audio: MP3 made for this PC's own choice of voice, b"" when none
    may be made; language: the one the answer is in; voice: "pc" with audio, else "text": nothing
    speaks it (the companion makes that "phone" when the user allowed the phone's own voice)."""

    audio: bytes
    language: str
    voice: str


def spoken_language(text: str, settings: dict, known: str = "") -> str:
    """The language this answer is spoken in. With one language: that one. With English and
    Romanian together: the one the answer itself is in, either way round; a number, a name or a
    few unclear words take the language of the answer before (known), else the main language.
    The whole answer gets one voice here; at the desk each phrase gets its own."""
    main = str(settings.get("language") or "en")
    if not settings.get("both_languages") or main not in ("en", "ro"):
        return main
    return language_of(text) or (known if known in ("en", "ro") else main)


def pick_edge_voice(text: str, settings: dict, known: str = "") -> str | None:
    """The chosen Microsoft voice for the answer's language (the usual one when the saved name
    isn't one of them), or None for a language without one."""
    return edge_voice_for({"edge_voice": "", "edge_voice_ro": "", **settings,
                           "language": spoken_language(text, settings, known)})


def whole_sentences(text: str, longest: int) -> str:
    """At most this many letters, ending with a sentence, else with a word."""
    if len(text) <= longest:
        return text
    ends = [found.end() for found in re.finditer(r"[.!?…](?=\s)", text[:longest + 1])]
    return text[:ends[-1]] if ends and ends[-1] > longest // 2 else text[:longest].rsplit(None, 1)[0]


async def _openai_mp3(text: str, settings: dict) -> bytes:
    key = voice_key("openai")
    if not key:
        return b""
    knobs = room.knobs(settings, "openai")
    async with httpx.AsyncClient(timeout=TTS_TIMEOUT_SECS) as client:
        resp = await client.post(
            OPENAI_SPEECH_URL,
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": "gpt-4o-mini-tts",
                "voice": knobs["voice"],
                "input": text,
                "response_format": "mp3",
            } | ({"instructions": knobs["how"]} if knobs["how"] else {}),
        )
        resp.raise_for_status()
        return resp.content


async def _edge_mp3(text: str, voice: str, rate: str = "+0%", pitch: str = "+0Hz") -> bytes:
    communicate = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
    chunks: list[bytes] = []
    async for chunk in communicate.stream():
        if chunk.get("type") == "audio":
            chunks.append(chunk["data"])
    return b"".join(chunks)


async def _service_mp3(voice, text: str) -> bytes:
    """A whole answer from one of the services with the user's own key, b"" when it has no voice for the language."""
    try:
        if not voice.can_say(text):
            return b""
        pcm = b"".join([piece async for piece in voice.stream(text)])
    finally:
        await voice.aclose()
    return await asyncio.to_thread(to_mp3, pcm)


async def _place_mp3(place: str, text: str, settings: dict, language: str) -> bytes:
    """The answer as MP3 from one of the online voices (voice/speech_plan.py PLACE_NAMES)."""
    if place == "openai":
        return await _openai_mp3(text, settings)
    if place == "cartesia":
        voice = settings.get("cartesia_voice") or ""
        if language == "ro":
            voice = settings.get("cartesia_voice_ro") or voice
        return await cartesia.speak_mp3(text, voice_key(place), voice, language, TTS_TIMEOUT_SECS, room.knobs(settings, place))
    if place in SERVICES:
        return await _service_mp3(SERVICES[place](voice_key(place), room.knobs(settings, place), language), text)
    voice = pick_edge_voice(text, {**settings, "language": language, "both_languages": False})
    if not voice:
        return b""
    rate, pitch = str(settings.get("edge_rate") or ""), str(settings.get("edge_pitch") or "")
    tuned = {name: value for name, value, fits in (("rate", rate, RATE), ("pitch", pitch, PITCH))
             if fits.fullmatch(value) and int(value[1:].rstrip("%Hz"))}  # the user's own speed and pitch
    return await _edge_mp3(text, voice, **tuned)


async def speak_for_phone(text: str, settings: dict, known: str = "") -> Spoken:
    """A Jarvis reply as MP3 for the phone, with the voices the settings chose, in the user's order, and
    nothing else: the plan (voice/speech_plan.py) says where the words may go before any connection
    is opened. known: the language of the answer before, for a reply too short to tell."""
    clean = whole_sentences(for_the_voice(spoken_part(text or "")).strip(), MAX_SPEAK_CHARS)
    if not clean:
        return Spoken(b"", "", "text")
    settings = {"language": "en", "edge_voice": "", "edge_voice_ro": "", **settings,
                "tts_engine": settings.get("tts_engine") or "auto"}
    language = spoken_language(clean, settings, known)
    audio = b""
    places = plan_speech(settings).online
    loop = asyncio.get_running_loop()
    deadline = loop.time() + TTS_TIMEOUT_SECS
    for index, place in enumerate(places):
        remaining = deadline - loop.time()
        if remaining <= 0:
            break
        # Reserve time for the next allowed provider. Never race two paid requests.
        timeout = remaining / (len(places) - index)
        try:
            # HTTP read timeouts restart on each chunk. Bound the whole attempt as well.
            audio = await asyncio.wait_for(_place_mp3(place, clean, settings, language), timeout)
        except Exception as error:  # noqa: BLE001 - then the next voice, or it is only shown
            logger.debug(f"Phone voice {place} failed ({type(error).__name__})")
        if audio:
            break
    # Else "Local voice only", or a service without its key: nothing goes online. The voice on
    # this PC can't be sent to the phone yet, so the answer is only shown there.
    return Spoken(audio, language, "pc" if audio else "text")


async def speak_mp3(text: str, settings: dict) -> bytes:
    """Turn a Jarvis reply into MP3 bytes (Telegram, calls, the phone); b"" when none may be made."""
    return (await speak_for_phone(text, settings)).audio


def to_mp3(pcm: bytes, rate: int = 24000) -> bytes:
    """16-bit mono samples as MP3."""
    if not pcm:
        return b""
    import av

    out = io.BytesIO()
    with av.open(out, "w", format="mp3") as file:
        stream = file.add_stream("mp3", rate=rate, layout="mono")
        frame = av.AudioFrame(format="s16", layout="mono", samples=len(pcm) // 2)
        frame.planes[0].update(pcm)
        frame.sample_rate = rate
        resampler = av.AudioResampler(format=stream.format.name, layout="mono", rate=rate, frame_size=stream.frame_size)
        for part in [*resampler.resample(frame), *resampler.resample(None)]:
            file.mux(stream.encode(part))
        file.mux(stream.encode(None))
    return out.getvalue()


_silence: bytes | None = None


def silent_mp3() -> bytes:
    """A moment of silence as MP3: what a phone page from before the voice rules gets in place of
    "no sound", which it would read out with whatever voice its browser has."""
    global _silence
    if _silence is None:
        try:
            import av

            out = io.BytesIO()
            with av.open(out, "w", format="mp3") as file:
                stream = file.add_stream("mp3", rate=24000, layout="mono")
                frame = av.AudioFrame(format="s16", layout="mono", samples=int(24000 * SILENCE_SECS))
                frame.planes[0].update(bytes(frame.samples * 2))
                frame.sample_rate = 24000
                for packet in [*stream.encode(frame), *stream.encode(None)]:
                    file.mux(packet)
            _silence = out.getvalue()
        except Exception as error:  # noqa: BLE001
            logger.warning(f"No silent MP3 for older phone pages ({type(error).__name__})")
            _silence = b""
    return _silence


def mp3_to_ogg_opus(mp3_bytes: bytes) -> bytes:
    """Transcode MP3 bytes into OGG/Opus bytes in memory for native Telegram voice bubbles."""
    if not mp3_bytes:
        return b""
    try:
        import av

        out_buf = io.BytesIO()
        with (
            av.open(io.BytesIO(mp3_bytes), mode="r") as inp,
            av.open(out_buf, mode="w", format="ogg") as out,
        ):
            ostream = out.add_stream("libopus", rate=48000, layout="mono")
            resampler = av.AudioResampler(format="s16", layout="mono", rate=48000)
            for frame in inp.decode(audio=0):
                for rframe in resampler.resample(frame):
                    for packet in ostream.encode(rframe):
                        out.mux(packet)
            for rframe in resampler.resample(None):
                for packet in ostream.encode(rframe):
                    out.mux(packet)
            for packet in ostream.encode(None):
                out.mux(packet)
        return out_buf.getvalue()
    except Exception as error:  # noqa: BLE001 - callers fall back to MP3 sendAudio
        logger.debug(f"MP3->OGG/Opus transcode failed ({type(error).__name__}), falling back to MP3")
        return b""


async def speak_ogg_opus(text: str, settings: dict) -> tuple[bytes, str]:
    """Return (audio_bytes, 'ogg'|'mp3') for Telegram voice replies, or (b'', '') on failure."""
    mp3 = await speak_mp3(text, settings)
    if not mp3:
        return b"", ""
    ogg = await asyncio.to_thread(mp3_to_ogg_opus, mp3)
    if ogg:
        return ogg, "ogg"
    return mp3, "mp3"
