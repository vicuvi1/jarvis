"""edge-tts (Microsoft Edge's online voices) speaks first; the local voice takes over when it fails.

edge-tts sends MP3 in small pieces. We decode each piece as it arrives (PyAV), so the first
words play while the rest of the sentence is still on its way. The reply is already cut into
a short first piece and whole sentences by FirstClauseAggregator, and Pipecat plays each one
while Claude writes the next, so talking over Jarvis works like with Kokoro.
"""
import asyncio
import os
import re
import socket
import time

import aiohttp
import av
import edge_tts
from loguru import logger
from pipecat.frames.frames import ErrorFrame, TTSAudioRawFrame

from core.settings import env_var

TTS_ENGINES = {
    "auto": "Online voice, Kokoro when offline",
    "edge": "Online voice only (edge-tts)",
    "openai": "Fast natural voice (OpenAI gpt-4o-mini-tts)",
    "cartesia": "Ultra-fast voice (Cartesia Sonic)",
    "kokoro": "Local voice only",
}
EDGE_VOICES = {
    "en-GB-RyanNeural": "Ryan (male, UK)",
    "en-GB-ThomasNeural": "Thomas (male, UK)",
    "en-GB-SoniaNeural": "Sonia (female, UK)",
    "en-GB-LibbyNeural": "Libby (female, UK)",
    "en-US-BrianMultilingualNeural": "Brian (male, US, multilingual)",
    "en-US-AndrewMultilingualNeural": "Andrew (male, US, multilingual)",
    "en-US-AvaMultilingualNeural": "Ava (female, US, multilingual)",
    "en-US-EmmaMultilingualNeural": "Emma (female, US, multilingual)",
    "en-AU-WilliamMultilingualNeural": "William (male, AU, multilingual)",
    "en-US-AndrewNeural": "Andrew (male, US)",
    "en-US-GuyNeural": "Guy (male, US)",
    "en-US-AvaNeural": "Ava (female, US)",
    "en-US-EmmaNeural": "Emma (female, US)",
}
EDGE_VOICES_RO = {
    "ro-RO-EmilNeural": "Emil (male)",
    "ro-RO-AlinaNeural": "Alina (female)",
}
RATE = re.compile(r"[+-][0-9]{1,3}%")
PITCH = re.compile(r"[+-][0-9]{1,3}Hz")
SAMPLE_RATE = 24000
# No audio this long after asking (or between two pieces) and the local voice speaks instead.
FIRST_AUDIO_TIMEOUT = 4.5
HOST = "speech.platform.bing.com"
CHECK_EVERY = 30


def available_tts_engines() -> dict:
    """TTS engines to show in settings: cloud APIs only when their keys are set."""
    engines = dict(TTS_ENGINES)
    if not env_var("OPENAI_API_KEY"):
        engines.pop("openai", None)
    if not env_var("CARTESIA_API_KEY"):
        engines.pop("cartesia", None)
    return engines


def engine_choice(setting: str) -> str:
    """auto, edge, openai or kokoro: the environment variable TTS_ENGINE wins over the setting."""
    forced = (os.environ.get("TTS_ENGINE") or "").strip().lower()
    if forced in TTS_ENGINES:
        return forced
    return setting if setting in TTS_ENGINES else "auto"


def edge_voice_for(settings: dict) -> str | None:
    """The edge-tts voice for the language, or None for a language it isn't set up for."""
    if settings["language"] == "ro":
        return settings["edge_voice_ro"] if settings["edge_voice_ro"] in EDGE_VOICES_RO else "ro-RO-EmilNeural"
    if settings["language"] == "en":
        return settings["edge_voice"] if settings["edge_voice"] in EDGE_VOICES else "en-GB-RyanNeural"
    return None


def edge_for(settings: dict) -> tuple["EdgeVoice | None", str]:
    """The edge-tts voice to speak with first (None: local, OpenAI, or Cartesia) and the mode."""
    mode = engine_choice(settings["tts_engine"])
    if mode == "openai":
        if env_var("OPENAI_API_KEY"):
            return None, "openai"
        mode = "auto"
    if mode == "cartesia":
        if env_var("CARTESIA_API_KEY"):
            return None, "cartesia"
        mode = "auto"
    voice = edge_voice_for(settings)
    if mode == "kokoro" or voice is None:
        return None, mode
    return EdgeVoice(voice, settings["edge_rate"], settings["edge_pitch"]), mode


class Mp3Decoder:
    """MP3 bytes in, 16-bit mono PCM at 24 kHz out, piece by piece."""

    def __init__(self):
        self.codec = av.CodecContext.create("mp3", "r")
        self.resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)

    def feed(self, data: bytes | None) -> bytes:
        pcm = []
        for packet in self.codec.parse(data):
            for frame in self.codec.decode(packet):
                pcm += [part.to_ndarray().tobytes() for part in self.resampler.resample(frame)]
        if data is None:
            for frame in self.codec.decode(None):
                pcm += [part.to_ndarray().tobytes() for part in self.resampler.resample(frame)]
        return b"".join(pcm)


class EdgeVoice:
    """One edge-tts voice with its rate ("+10%") and pitch ("-5Hz")."""

    def __init__(self, voice: str, rate: str = "+0%", pitch: str = "+0Hz"):
        self.voice = voice
        self.rate = rate if RATE.fullmatch(rate or "") else "+0%"
        self.pitch = pitch if PITCH.fullmatch(pitch or "") else "+0Hz"
        self._connector: aiohttp.TCPConnector | None = None

    def _get_connector(self) -> aiohttp.TCPConnector:
        if self._connector is None or self._connector.closed:
            self._connector = aiohttp.TCPConnector(limit=4, ttl_dns_cache=300, keepalive_timeout=60)
        return self._connector

    async def stream(self, text: str):
        """Yield PCM pieces (16-bit mono, SAMPLE_RATE) as they arrive. Raises TimeoutError when
        nothing comes for FIRST_AUDIO_TIMEOUT seconds, and edge-tts's own errors."""
        communicate = edge_tts.Communicate(
            text, self.voice, rate=self.rate, pitch=self.pitch,
            connector=self._get_connector(),
            connect_timeout=int(FIRST_AUDIO_TIMEOUT), receive_timeout=int(FIRST_AUDIO_TIMEOUT),
            max_retries=0,
        )
        decoder = Mp3Decoder()
        chunks = communicate.stream()
        try:
            while True:
                try:
                    chunk = await asyncio.wait_for(anext(chunks), FIRST_AUDIO_TIMEOUT)
                except StopAsyncIteration:
                    break
                if chunk["type"] == "audio" and (pcm := decoder.feed(chunk["data"])):
                    yield pcm
            if pcm := decoder.feed(None):
                yield pcm
        finally:
            await chunks.aclose()

    async def speak(self, text: str):
        """Play the text on the default speakers (for scripts; the app plays through Pipecat)."""
        import sounddevice

        with sounddevice.RawOutputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16") as out:
            async for pcm in self.stream(text):
                await asyncio.to_thread(out.write, pcm)


class Online:
    """Remembers whether Microsoft's speech server can be reached, checked in the background at
    most every CHECK_EVERY seconds, so an offline PC goes straight to the local voice."""

    def __init__(self):
        self.ok = True
        self.checked = 0.0
        self.task = None

    def reachable(self) -> bool:
        if time.monotonic() - self.checked > CHECK_EVERY:
            self.check()
        return self.ok

    def check(self):
        if self.task is None or self.task.done():
            self.checked = time.monotonic()
            self.task = asyncio.get_running_loop().create_task(asyncio.to_thread(self._probe))

    def _probe(self):
        try:
            socket.create_connection((HOST, 443), timeout=0.5).close()
            self.ok = True
        except OSError:
            self.ok = False


class EdgeFirst:
    """Mixin before a local TTS service (Kokoro or Piper): edge-tts speaks each piece first.

    "auto": when edge-tts fails, is slow or the PC is offline, the local voice speaks the rest
    of that reply and the next reply tries edge-tts again. "edge": no local voice, a failure is
    an error. Without an EdgeVoice the local voice speaks, unchanged.
    """

    edge: EdgeVoice | None = None
    edge_mode = "auto"
    online: Online | None = None
    local_reply = None
    # For the timing log: who spoke the last piece ("edge", or None for the local voice) and
    # why the local voice spoke instead (offline, timeout, error, earlier_failure; "" if not).
    last_voice: str | None = None
    fallback = ""

    def why_local(self, context_id: str) -> str:
        """Why the local voice speaks a piece: "" when it is simply the chosen voice."""
        if self.edge is None or context_id == "warm-up":
            return ""
        return "earlier_failure" if context_id == self.local_reply else "offline"

    def speaker(self, context_id: str) -> str:
        """Who speaks this piece: "edge:<voice> <rate> <pitch>" or "local"."""
        if self.edge is None or context_id == "warm-up":
            return "local"
        if self.edge_mode == "auto" and (context_id == self.local_reply
                                         or not self.online.reachable()):
            return "local"
        return f"edge:{self.edge.voice} {self.edge.rate} {self.edge.pitch}"

    async def run_tts(self, text: str, context_id: str):
        if self.speaker(context_id) == "local":
            self.last_voice, self.fallback = None, self.why_local(context_id)
            async for frame in super().run_tts(text, context_id):
                yield frame
            return
        self.last_voice, self.fallback = "edge", ""
        started = False
        try:
            async for pcm in self.edge.stream(text):
                if not started:
                    started = True
                    await self.stop_ttfb_metrics()
                yield TTSAudioRawFrame(audio=pcm, sample_rate=SAMPLE_RATE, num_channels=1,
                                       context_id=context_id)
            return
        except Exception as error:  # noqa: BLE001 - any failure means: use the local voice
            reason = f"no audio after {FIRST_AUDIO_TIMEOUT:g} s" if isinstance(error, TimeoutError) else repr(error)
            self.fallback = "timeout" if isinstance(error, TimeoutError) else "error"
        self.online.check()
        if self.edge_mode == "edge":
            logger.warning(f"edge-tts failed ({reason})")
            yield ErrorFrame(error=f"The online voice failed: {reason}")
            return
        logger.warning(f"edge-tts failed ({reason}); the local voice speaks the rest of this reply")
        self.local_reply = context_id
        self.last_voice = None
        if not started:
            async for frame in super().run_tts(text, context_id):
                yield frame
