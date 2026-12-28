"""edge-tts (Microsoft Edge's online voices) speaks first; the local voice takes over when it fails.

edge-tts sends MP3 in small pieces. We decode each piece as it arrives (PyAV), so the first
words play while the rest of the sentence is still on its way. By default the reply reaches
edge-tts whole (WholeReplyAggregator in voice/speech.py, pieces of 40+ words), so it is spoken
without a pause between sentences; with the setting speech_chunking "first_clause" its first
clause goes ahead on its own (PhraseAggregator).
"""
import asyncio
import math
import re
import socket
import time
from collections import OrderedDict
from collections.abc import Callable
from contextlib import aclosing

import aiohttp
import av
import edge_tts
from loguru import logger
from pipecat.frames.frames import ErrorFrame, TTSAudioRawFrame, TTSSpeakFrame

from core.settings import env_var
from voice.delivery import spoken_english
from voice.speech_plan import (  # noqa: F401 - also for those who import them from here
    EDGE_VOICES,
    EDGE_VOICES_RO,
    TTS_ENGINES,
    SpeechPlan,
    edge_voice_for,
    engine_choice,
    plan_speech,
)

RATE = re.compile(r"[+-][0-9]{1,3}%")
PITCH = re.compile(r"[+-][0-9]{1,3}Hz")
SAMPLE_RATE = 24000
# No audio this long after asking (metadata doesn't count) and the local voice speaks instead.
FIRST_AUDIO_TIMEOUT = 2.5
# Audio had started, then nothing for this long: the phrase is cut (a stall).
GAP_TIMEOUT = 3.0
KEPT_LOCAL_CONTEXTS = 64
# Why a phrase wasn't spoken by the online voice, as said in the window and the log.
FAILURES = {
    "timeout": "no audio in time",
    "stall": "it stopped mid-sentence",
    "no_audio": "it sent no audio",
    "error": "connection error",
    "local_failed": "the local voice failed too",
}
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


def edge_for(settings: dict) -> tuple["EdgeVoice | None", str]:
    """The edge-tts voice to speak with first (None: local, OpenAI, or Cartesia) and the mode."""
    plan = plan_speech(settings)
    if plan.voice is None:
        return None, plan.mode
    return EdgeVoice(plan.voice, settings["edge_rate"], settings["edge_pitch"]), plan.mode


class FirstAudioTimeout(TimeoutError):
    """No audio came within FIRST_AUDIO_TIMEOUT of asking."""


class StallTimeout(TimeoutError):
    """Audio had started, then nothing more came for GAP_TIMEOUT."""


class LocalReplayFrame(TTSSpeakFrame):
    """Speak an already written phrase again with the local voice (after the online voice cut it).
    Only text: no command, tool, model request or yes is ever run again."""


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


WARM_SOCKET_MAX_AGE = 18.0
WARM_MAX_BYTES = 3000
_ORIG_COMMUNICATE = edge_tts.Communicate
# The inner parts of edge-tts that the ready-made socket uses. They are not its public interface
# and an update can take one away (7.4.3 moved its frame reader), so they are looked for once.
WARM_NEEDS = ("WSS_URL", "WSS_HEADERS", "SEC_MS_GEC_VERSION", "SSL_CTX", "DRM", "TTSConfig", "connect_id",
              "date_to_string", "escape", "remove_incompatible_characters", "mkssml", "ssml_headers_plus_data",
              "ws_receive_timeout")
# Why a reply didn't use the ready-made socket (EdgeVoice.last_path["reason"]); never words or addresses.
SKIPPED = {
    "unsupported": "this edge-tts has no parts for a ready-made connection",
    "replaced": "edge-tts is stood in for",
    "not_prepared": "no connection was prepared",
    "not_ready": "the prepared connection wasn't ready or had gone stale",
    "too_long": "the text is too long for it",
    "no_audio": "the prepared connection sent no audio",
    "error": "the prepared connection failed",
}


def warm_missing() -> list[str]:
    """The inner parts of the installed edge-tts that the ready-made socket needs and that aren't there."""
    from edge_tts import communicate

    return [name for name in WARM_NEEDS if not hasattr(communicate, name)]


WARM_MISSING = warm_missing()
if WARM_MISSING:
    logger.warning(f"edge-tts {getattr(edge_tts, '__version__', '?')} lacks {', '.join(WARM_MISSING)}: "
                   "the online voice connects anew for every reply")


def frame_parts(raw: bytes, header_end: int, body_at: int) -> tuple[dict[bytes, bytes], bytes]:
    """One message of the speech service: its "Name:value" header lines and what follows them.
    A line without a colon is skipped (edge-tts's own reader moved between versions and raises on it)."""
    headers = {}
    for line in raw[:header_end].split(b"\r\n"):
        name, colon, value = line.partition(b":")
        if colon:
            headers[name.strip()] = value.strip()
    return headers, raw[body_at:]


def binary_frame(raw: bytes) -> tuple[dict[bytes, bytes], bytes] | None:
    """A binary message: two bytes with the header's length, the header, the audio. None: malformed."""
    if len(raw) < 2:
        return None
    length = int.from_bytes(raw[:2], "big")
    return frame_parts(raw[2:], length, length) if length + 2 <= len(raw) else None


def text_frame(text: str) -> tuple[dict[bytes, bytes], bytes] | None:
    raw = text.encode("utf-8")
    end = raw.find(b"\r\n\r\n")
    return frame_parts(raw, end, end + 4) if end != -1 else None


class EdgeVoice:
    """One edge-tts voice with its rate ("+10%") and pitch ("-5Hz").

    Call prepare() when a turn starts so the TLS + WebSocket handshake and speech.config
    finish in parallel while Claude streams its first words, saving ~400-900 ms per reply.
    """

    def __init__(self, voice: str, rate: str = "+0%", pitch: str = "+0Hz"):
        self.voice = voice
        self.rate = rate if RATE.fullmatch(rate or "") else "+0%"
        self.pitch = pitch if PITCH.fullmatch(pitch or "") else "+0Hz"
        self._connector: aiohttp.TCPConnector | None = None
        self._session: aiohttp.ClientSession | None = None
        self._warm_task: asyncio.Task | None = None
        # How the last phrase was fetched: {"path": "warm" | "plain", "reason": a key of SKIPPED or "",
        # "detail": the error's class name or "", "fallback_ms": time lost before the plain path began}
        self.last_path: dict = {}

    def _get_connector(self) -> aiohttp.TCPConnector:
        if self._connector is None or self._connector.closed:
            self._connector = aiohttp.TCPConnector(limit=4, ttl_dns_cache=300, keepalive_timeout=60)
        return self._connector

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                connector=self._get_connector(),
                connector_owner=False,
                trust_env=True,
                timeout=aiohttp.ClientTimeout(
                    connect=max(1, math.ceil(FIRST_AUDIO_TIMEOUT)),
                    sock_connect=max(1, math.ceil(FIRST_AUDIO_TIMEOUT)),
                ),
            )
        return self._session

    def prepare(self) -> None:
        """Pre-open and configure an Edge TTS WebSocket in the background while Claude thinks."""
        if edge_tts.Communicate is not _ORIG_COMMUNICATE or WARM_MISSING:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._warm_task is not None:
            if not self._warm_task.done():
                return
            try:
                ws, opened_at = self._warm_task.result()
                if not ws.closed and time.monotonic() - opened_at < WARM_SOCKET_MAX_AGE:
                    return
                if not ws.closed:
                    loop.create_task(ws.close())
            except Exception as exc:  # noqa: BLE001
                logger.debug(f"Discarding stale edge-tts warm socket: {type(exc).__name__}")
            self._warm_task = None
        self._warm_task = loop.create_task(self._open_configured_ws())
        self._warm_task.add_done_callback(self._consume_warm_error)

    @staticmethod
    def _consume_warm_error(task: asyncio.Task) -> None:
        if not task.cancelled():
            task.exception()

    async def _open_configured_ws(self):
        from edge_tts import communicate as ec

        session = self._get_session()
        url = (
            f"{ec.WSS_URL}&ConnectionId={ec.connect_id()}"
            f"&Sec-MS-GEC={ec.DRM.generate_sec_ms_gec()}"
            f"&Sec-MS-GEC-Version={ec.SEC_MS_GEC_VERSION}"
        )
        ws = await session.ws_connect(
            url,
            compress=15,
            headers=ec.DRM.headers_with_muid(ec.WSS_HEADERS),
            ssl=ec.SSL_CTX,
            **ec.ws_receive_timeout(max(1, math.ceil(GAP_TIMEOUT))),
        )
        await ws.send_str(
            f"X-Timestamp:{ec.date_to_string()}\r\n"
            "Content-Type:application/json; charset=utf-8\r\n"
            "Path:speech.config\r\n\r\n"
            '{"context":{"synthesis":{"audio":{"metadataoptions":{'
            '"sentenceBoundaryEnabled":"true","wordBoundaryEnabled":"false"'
            '},'
            '"outputFormat":"audio-24khz-48kbitrate-mono-mp3"'
            "}}}}\r\n"
        )
        return ws, time.monotonic()

    async def _take_warm_ws(self, remaining: float):
        task, self._warm_task = self._warm_task, None
        if task is None:
            return None
        try:
            ws, opened_at = await asyncio.wait_for(task, max(0.05, remaining))
        except Exception:  # noqa: BLE001
            if not task.done():
                task.cancel()
            return None
        if ws.closed or time.monotonic() - opened_at >= WARM_SOCKET_MAX_AGE:
            if not ws.closed:
                await ws.close()
            return None
        return ws

    async def _stream_on_ws(self, ws, text: str, deadline: float):
        from edge_tts import communicate as ec

        clean = ec.escape(ec.remove_incompatible_characters(text))
        config = ec.TTSConfig(self.voice, self.rate, "+0%", self.pitch, "SentenceBoundary")
        decoder = Mp3Decoder()
        loop = asyncio.get_running_loop()
        started = False
        try:
            await ws.send_str(
                ec.ssml_headers_plus_data(
                    ec.connect_id(), ec.date_to_string(), ec.mkssml(config, clean)
                )
            )
            while True:
                try:
                    msg = await asyncio.wait_for(ws.receive(), max(0.0, deadline - loop.time()))
                except TimeoutError:
                    raise (StallTimeout() if started else FirstAudioTimeout()) from None
                if msg.type == aiohttp.WSMsgType.BINARY:
                    frame = binary_frame(msg.data)
                    if frame is None:
                        continue
                    params, data = frame
                    if (params.get(b"Path") == b"audio" and params.get(b"Content-Type") == b"audio/mpeg"
                            and data and (pcm := decoder.feed(data))):
                        started = True
                        deadline = loop.time() + GAP_TIMEOUT
                        yield pcm
                elif msg.type == aiohttp.WSMsgType.TEXT:
                    frame = text_frame(msg.data)
                    if frame and frame[0].get(b"Path") == b"turn.end":
                        break
                elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED,
                                  aiohttp.WSMsgType.CLOSING, aiohttp.WSMsgType.ERROR):
                    break
            if pcm := decoder.feed(None):
                yield pcm
        finally:
            if not ws.closed:
                await ws.close()

    async def aclose(self) -> None:
        task, self._warm_task = self._warm_task, None
        if task is not None:
            if not task.done():
                task.cancel()
            else:
                try:
                    ws, _ = task.result()
                    if not ws.closed:
                        await ws.close()
                except Exception as exc:  # noqa: BLE001
                    logger.debug(f"Closing edge-tts warm socket ignored: {type(exc).__name__}")
        if self._session is not None and not self._session.closed:
            await self._session.close()
            self._session = None
        if self._connector is not None and not self._connector.closed:
            await self._connector.close()
            self._connector = None

    async def stream(self, text: str):
        """Yield PCM pieces (16-bit mono, SAMPLE_RATE) as they arrive. Raises FirstAudioTimeout
        when no audio came FIRST_AUDIO_TIMEOUT seconds after asking (word timings don't count),
        StallTimeout when audio stopped for GAP_TIMEOUT, and edge-tts's own errors. The
        connection is closed on every way out."""
        loop = asyncio.get_running_loop()
        asked = loop.time()
        deadline = asked + FIRST_AUDIO_TIMEOUT  # one deadline for both ways: a failed warm try is not paid twice
        reason, detail = self._why_not_warm(text), ""
        if not reason:
            ws = await self._take_warm_ws(deadline - loop.time())
            if ws is None:
                reason = "not_ready"
            else:
                self.prepare()  # the next phrase's connection opens while this one speaks
                got_audio = False
                try:
                    async with aclosing(self._stream_on_ws(ws, text, deadline)) as pieces:
                        async for pcm in pieces:
                            got_audio = True
                            yield pcm
                    if got_audio:
                        self.last_path = {"path": "warm", "reason": "", "detail": "", "fallback_ms": 0}
                        return
                    reason = "no_audio"
                except (FirstAudioTimeout, StallTimeout):
                    raise
                except Exception as error:
                    if got_audio:
                        raise
                    reason, detail = "error", type(error).__name__
        lost = round((loop.time() - asked) * 1000)
        self.last_path = {"path": "plain", "reason": reason, "detail": detail, "fallback_ms": lost}
        if reason not in ("replaced", "not_prepared"):
            logger.debug(f"edge-tts without the ready-made connection ({reason} {detail}), {lost} ms lost")
        if loop.time() >= deadline:
            raise FirstAudioTimeout()
        async with aclosing(self._stream_plain(text, deadline)) as pieces:
            async for pcm in pieces:
                yield pcm

    def _why_not_warm(self, text: str) -> str:
        """A key of SKIPPED when this phrase can't go over the ready-made socket, "" when it can be tried."""
        if edge_tts.Communicate is not _ORIG_COMMUNICATE:
            return "replaced"
        if WARM_MISSING:
            return "unsupported"
        if self._warm_task is None:
            return "not_prepared"
        return "too_long" if len(text.encode("utf-8")) > WARM_MAX_BYTES else ""

    async def _stream_plain(self, text: str, deadline: float):
        """edge-tts's own way: a new connection for this phrase, within what is left of the deadline."""
        loop = asyncio.get_running_loop()
        left = max(1, math.ceil(deadline - loop.time()))
        communicate = edge_tts.Communicate(
            text, self.voice, rate=self.rate, pitch=self.pitch,
            boundary="SentenceBoundary",
            connector=self._get_connector(),
            connect_timeout=left,
            receive_timeout=max(left, math.ceil(GAP_TIMEOUT)),
            max_retries=0,
        )
        decoder = Mp3Decoder()
        started = False
        async with aclosing(communicate.stream()) as chunks:
            while True:
                try:
                    chunk = await asyncio.wait_for(anext(chunks), max(0.0, deadline - loop.time()))
                except StopAsyncIteration:
                    break
                except TimeoutError:
                    raise (StallTimeout() if started else FirstAudioTimeout()) from None
                if chunk["type"] == "audio" and (pcm := decoder.feed(chunk["data"])):
                    started = True
                    deadline = loop.time() + GAP_TIMEOUT
                    yield pcm
        if pcm := decoder.feed(None):
            yield pcm

    async def speak(self, text: str):
        """Play the text on the default speakers (for scripts; the app plays through Pipecat)."""
        import sounddevice

        with sounddevice.RawOutputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16") as out:
            async for pcm in self.stream(text):
                await asyncio.to_thread(out.write, pcm)


class Online:
    """Remembers whether an online speech server can be reached, checked in the background at
    most every CHECK_EVERY seconds, so an offline PC goes straight to the local voice."""

    def __init__(self, host: str = HOST):
        self.host = host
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
            socket.create_connection((self.host, 443), timeout=0.5).close()
            self.ok = True
        except OSError:
            self.ok = False


class EdgeFirst:
    """Mixin before a local TTS service (Kokoro or Piper): edge-tts speaks each phrase first.

    "auto": when edge-tts fails before any audio, is slow or the PC is offline, the local voice
    speaks that same phrase once, and the rest of that reply. When it breaks off after some
    audio, nothing is repeated by itself: on_speech_failed offers the cut phrase for a local
    replay (LocalReplayFrame), and the rest of that reply is local. The next reply tries
    edge-tts again. "edge": no local voice, a failure is an error. Without an EdgeVoice the
    local voice speaks, unchanged. A Stop cancels the generator: no fallback, no retry.
    """

    edge: EdgeVoice | None = None
    # Setting both_languages: this voice speaks what second_for(text) says is in the other language.
    second: EdgeVoice | None = None
    second_for: Callable[[str], bool] = staticmethod(lambda text: False)
    edge_mode = "auto"
    online: Online | None = None
    # (context_id, text, category, replay): a phrase the user may have heard only in part, or
    # not at all. Called once per affected phrase; text stays in memory only.
    on_speech_failed: Callable | None = None
    # For the timing log: who spoke the last piece ("edge", or None for the local voice) and
    # why the local voice spoke instead (offline, timeout, stall, no_audio, error,
    # earlier_failure, local_failed; "" if not).
    last_voice: str | None = None
    fallback = ""
    # False while a phrase is being spoken, and when it was cut: never cache it.
    phrase_complete = True
    _replaying = False

    def _local_contexts(self) -> OrderedDict:
        """Contexts the local voice speaks: after a failure, and replays."""
        if "_locals" not in self.__dict__:
            self._locals = OrderedDict()
        return self._locals

    def keep_local(self, context_id: str):
        contexts = self._local_contexts()
        contexts[context_id] = True
        while len(contexts) > KEPT_LOCAL_CONTEXTS:
            contexts.popitem(last=False)

    async def process_frame(self, frame, direction=None):
        if not isinstance(frame, LocalReplayFrame):
            await super().process_frame(frame, direction)
            return
        self._replaying = True
        try:
            await super().process_frame(frame, direction)
        finally:
            self._replaying = False

    async def on_turn_context_created(self, context_id: str):
        if self._replaying:
            self.keep_local(context_id)
        await super().on_turn_context_created(context_id)

    def why_local(self, context_id: str) -> str:
        """Why the local voice speaks a piece: "" when it is simply the chosen voice."""
        if (self.edge is None and self.second is None) or context_id == "warm-up":
            return ""
        return "earlier_failure" if context_id in self._local_contexts() else "offline"

    def voice_for_text(self, text: str) -> EdgeVoice | None:
        if self.second and text and self.second_for(text):
            return self.second
        return self.edge

    def speaker(self, context_id: str, text: str = "") -> str:
        """Who speaks this piece: "edge:<voice> <rate> <pitch>" or "local"."""
        voice = self.voice_for_text(text)
        if voice is None or context_id == "warm-up":
            return "local"
        if self.edge_mode != "edge" and (context_id in self._local_contexts()
                                         or (self.online and not self.online.reachable())):
            return "local"
        return f"edge:{voice.voice} {voice.rate} {voice.pitch}"

    async def run_tts(self, text: str, context_id: str):
        voice = self.voice_for_text(text)
        if voice is None:
            async with aclosing(super().run_tts(text, context_id)) as frames:
                async for frame in frames:
                    yield frame
            return
        if self.speaker(context_id, text) == "local":
            self.last_voice, self.fallback = None, self.why_local(context_id)
            async for frame in self._speak_locally(text, context_id):
                yield frame
            return
        self.last_voice, self.fallback = "edge", ""
        self.phrase_complete = False
        started = False
        try:
            async with aclosing(voice.stream(text)) as pieces:
                async for pcm in pieces:
                    if not started:
                        started = True
                        await self.stop_ttfb_metrics()
                    yield TTSAudioRawFrame(audio=pcm, sample_rate=SAMPLE_RATE, num_channels=1,
                                           context_id=context_id)
            if started:
                self.phrase_complete = True
                return
            category = "no_audio"
        except StallTimeout:
            category = "stall"
        except TimeoutError:
            category = "stall" if started else "timeout"
        except Exception:  # noqa: BLE001 - any failure means: use the local voice
            category = "error"
        self.fallback = category
        if self.online:
            self.online.check()
        if self.edge_mode == "edge":
            logger.warning(f"edge-tts failed: {category}")
            self._report(context_id, text, category, replay=False)
            yield ErrorFrame(error=f"The online voice failed ({FAILURES[category]}).")
            return
        self.keep_local(context_id)
        self.last_voice = None
        if started:
            logger.warning(f"edge-tts failed after audio: {category}; the rest is local")
            self._report(context_id, text, category, replay=True)
            return
        logger.warning(f"edge-tts failed before audio: {category}; the local voice speaks it")
        async for frame in self._speak_locally(text, context_id, from_online=True):
            yield frame

    async def _speak_locally(self, text: str, context_id: str, from_online: bool = False):
        """The local voice speaks the phrase once. If it fails too, the answer stays written:
        no retry, no loop."""
        if (from_online and getattr(self, "english_delivery", False)
                and not (self.second and self.second_for(text))):
            text = spoken_english(text)
        self.phrase_complete = False
        spoke = failed = False
        try:
            async with aclosing(super().run_tts(text, context_id)) as frames:
                async for frame in frames:
                    spoke = spoke or isinstance(frame, TTSAudioRawFrame)
                    failed = failed or isinstance(frame, ErrorFrame)
                    yield frame
        except Exception:  # noqa: BLE001 - a broken local voice must not stop the reply
            failed = True
        if failed and not spoke:
            self.fallback = "local_failed"
            logger.warning("Speech failed: local_failed")
            self._report(context_id, text, "local_failed", replay=False)
        self.phrase_complete = spoke and not failed

    def _report(self, context_id: str, text: str, category: str, replay: bool):
        if self.on_speech_failed:
            self.on_speech_failed(context_id, text, category, replay)
