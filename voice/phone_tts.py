"""Synthesize MP3 speech for the phone companion app using Jarvis's real configured voice
(OpenAI gpt-4o-mini-tts or Microsoft Edge neural voices, with automatic English/Romanian
switching). No Pipecat imports so plugins stay decoupled from the voice pipeline."""
import asyncio
import io
import os

import edge_tts
import httpx
from loguru import logger

from brain.romanian import is_romanian
from core.replies import spoken_part
from core.settings import env_var
from voice.speech_plan import plan_speech

DEFAULT_EN_VOICE = "en-US-AndrewMultilingualNeural"
DEFAULT_RO_VOICE = "ro-RO-EmilNeural"
MAX_SPEAK_CHARS = 1500
TTS_TIMEOUT_SECS = 8.0
OPENAI_SPEECH_URL = "https://api.openai.com/v1/audio/speech"


def pick_edge_voice(text: str, settings: dict) -> str:
    """Choose the English or Romanian neural voice matching settings and reply language."""
    lang = str(settings.get("language") or "en")
    both = bool(settings.get("both_languages"))
    use_ro = lang == "ro" or (both and is_romanian(text))
    if use_ro:
        return str(settings.get("edge_voice_ro") or DEFAULT_RO_VOICE)
    return str(settings.get("edge_voice") or DEFAULT_EN_VOICE)


async def _openai_mp3(text: str, settings: dict) -> bytes:
    key = env_var("OPENAI_API_KEY") or os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        return b""
    voice = str(settings.get("openai_voice") or "ash")
    async with httpx.AsyncClient(timeout=TTS_TIMEOUT_SECS) as client:
        resp = await client.post(
            OPENAI_SPEECH_URL,
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": "gpt-4o-mini-tts",
                "voice": voice,
                "input": text,
                "response_format": "mp3",
            },
        )
        resp.raise_for_status()
        return resp.content


async def _edge_mp3(text: str, voice: str) -> bytes:
    communicate = edge_tts.Communicate(text, voice)
    chunks: list[bytes] = []
    async for chunk in communicate.stream():
        if chunk.get("type") == "audio":
            chunks.append(chunk["data"])
    return b"".join(chunks)


async def speak_mp3(text: str, settings: dict) -> bytes:
    """Turn a Jarvis reply into MP3 bytes for playback in the phone browser."""
    clean = spoken_part(text or "").strip()[:MAX_SPEAK_CHARS]
    if not clean:
        return b""
    places = plan_speech({"language": "en", "edge_voice": "", "edge_voice_ro": "",
                          **settings, "tts_engine": settings.get("tts_engine") or "auto"}).places
    if "openai" in places:
        try:
            return await _openai_mp3(clean, settings)
        except Exception as error:  # noqa: BLE001 - the phone's own voice speaks instead
            logger.debug(f"Phone OpenAI TTS failed ({type(error).__name__})")
            return b""
    if "edge" not in places:
        # "Local voice only", or a service without its key: nothing goes online, the phone's
        # browser speaks and Telegram gets the text.
        return b""
    voice = pick_edge_voice(clean, settings)
    try:
        return await asyncio.wait_for(_edge_mp3(clean, voice), timeout=TTS_TIMEOUT_SECS)
    except Exception:  # noqa: BLE001
        return b""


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
