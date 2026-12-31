"""Online voices speak in the user's order; the next one takes over when one fails, the local voice last.
Here: EdgeFirst, which does that for every online voice, and edge-tts (Microsoft Edge's online voices).

edge-tts sends MP3 in small pieces. We decode each piece as it arrives (PyAV), so the first
words play while the rest of the sentence is still on its way. By default the reply reaches
edge-tts whole (WholeReplyAggregator in voice/speech.py, pieces of 40+ words), so it is spoken
without a pause between sentences; with the setting speech_chunking "first_clause" its first
clause goes ahead on its own (PhraseAggregator).
"""
import asyncio
import math
import re
import time
from collections import OrderedDict
from collections.abc import Callable
from contextlib import aclosing

import aiohttp
import av
import edge_tts
import numpy as np
from loguru import logger
from pipecat.frames.frames import ErrorFrame, TTSAudioRawFrame, TTSSpeakFrame

from voice.delivery import spoken_english
from voice.online_voice import (
    FIRST_AUDIO_TIMEOUT,
    GAP_TIMEOUT,
    SAMPLE_RATE,
    FirstAudioTimeout,
    Online,
    OnlineVoice,
    Refused,
    StallTimeout,
)
from voice.speech_plan import (  # noqa: F401 - also for those who import them from here
    EDGE_VOICES,
    EDGE_VOICES_RO,
    SpeechPlan,
    edge_voice_for,
    plan_speech,
)

RATE = re.compile(r"[+-][0-9]{1,3}%")
PITCH = re.compile(r"[+-][0-9]{1,3}Hz")
# The first phrase of a reply is a race (phase 4 of the reliability plan): the local voice starts to make it
# LOCAL_STARTS_AFTER seconds after the online one was asked, and speaks it when that one has no sound within PATIENCE.
# Those are edge-tts's numbers. Another online voice gets its own patience, and the local voice starts LOCAL_NEEDS
# seconds before that is over.
LOCAL_STARTS_AFTER = 0.1
PATIENCE = 0.5
LOCAL_NEEDS = 0.4
# When another online voice is next, nothing is made ahead of time (it would cost its credits), and
# changing voices takes a while too: the one asked gets at least this long.
ONLINE_PATIENCE = 1.2
# Sound below this is silence (the online voices start with 0.13 to 0.2 s of it); a little is kept.
QUIET_LEVEL = 100
KEPT_SILENCE = 0.03
KEPT_CONTEXTS = 64
ALL_VOICES = 99  # every online voice of a reply dropped out
# Why a phrase wasn't spoken by the online voice, as said in the window and the log.
FAILURES = {
    "timeout": "no audio in time",
    "slower": "the voice on this PC was ready first",
    "stall": "it stopped mid-sentence",
    "no_audio": "it sent no audio",
    "error": "connection error",
    "key": "it refused the key",
    "used_up": "its free amount is used up",
    "local_failed": "the local voice failed too",
}
HOST = "speech.platform.bing.com"


class Slower(TimeoutError):
    """The local voice was ready first."""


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


def without_silence(pcm: bytes) -> bytes:
    """The sound without the silence before it; nothing when it is all silence."""
    loud = np.abs(np.frombuffer(pcm, dtype=np.int16).astype(np.int32)) > QUIET_LEVEL
    if not loud.any():
        return b""
    return pcm[max(0, int(loud.argmax()) - int(KEPT_SILENCE * SAMPLE_RATE)) * 2:]


class HeadStart:
    """The local voice makes a phrase while the online one is asked for it, in case that one is slow."""

    def __init__(self, frames, starts_after: float | None = None):
        self.queue = asyncio.Queue()
        self.has_sound = asyncio.Event()
        self.starts_after = LOCAL_STARTS_AFTER if starts_after is None else starts_after
        self.task = asyncio.ensure_future(self._make(frames))

    async def _make(self, frames):
        try:
            await asyncio.sleep(self.starts_after)
            async with aclosing(frames):
                async for frame in frames:
                    self.queue.put_nowait(frame)
                    if isinstance(frame, TTSAudioRawFrame):
                        self.has_sound.set()
        finally:
            self.queue.put_nowait(None)

    async def frames(self):
        while (frame := await self.queue.get()) is not None:
            yield frame
        await self.task  # what went wrong, if anything did

    async def stop(self):
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)


async def unless_slower(pieces, local: HeadStart, patience: float | None = None):
    """The online voice's pieces. Raises Slower when it has no sound within its patience and the local
    voice does."""
    first = asyncio.ensure_future(anext(pieces, None))
    ready = asyncio.ensure_future(local.has_sound.wait())
    try:
        await asyncio.wait({first}, timeout=PATIENCE if patience is None else patience)
        await asyncio.wait({first, ready}, return_when=asyncio.FIRST_COMPLETED)
        if not first.done():
            raise Slower
        piece = first.result()
    finally:
        for task in (first, ready):
            task.cancel()
        await asyncio.gather(first, ready, return_exceptions=True)
    while piece is not None:
        yield piece
        piece = await anext(pieces, None)


async def starts_within(pieces, secs: float):
    """The online voice's pieces. Raises FirstAudioTimeout when the first one takes longer than secs."""
    try:
        piece = await asyncio.wait_for(anext(pieces, None), secs)
    except TimeoutError:
        raise FirstAudioTimeout from None
    while piece is not None:
        yield piece
        piece = await anext(pieces, None)


WARM_SOCKET_MAX_AGE = 18.0
WARM_MAX_BYTES = 3000
FIRST_CLAUSE = re.compile(r"(?:\S+\s+){2,9}?\S*[,;:—]\s+")
_ORIG_COMMUNICATE = edge_tts.Communicate


class EdgeVoice(OnlineVoice):
    """One edge-tts voice with its rate ("+10%") and pitch ("-5Hz").

    Call prepare() when a turn starts so the TLS + WebSocket handshake and speech.config
    finish in parallel while Claude streams its first words, saving ~400-900 ms per reply.
    """

    place = "edge"
    patience = None  # PATIENCE

    def __init__(self, voice: str, rate: str = "+0%", pitch: str = "+0Hz"):
        self.voice = voice
        self.rate = rate if RATE.fullmatch(rate or "") else "+0%"
        self.pitch = pitch if PITCH.fullmatch(pitch or "") else "+0Hz"
        self._connector: aiohttp.TCPConnector | None = None
        self._session: aiohttp.ClientSession | None = None
        self._warm_task: asyncio.Task | None = None

    def sounds(self, text: str = "") -> str:
        return f"{self.voice} {self.rate} {self.pitch}"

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
        if edge_tts.Communicate is not _ORIG_COMMUNICATE:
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
                    raw = msg.data
                    if len(raw) < 2:
                        continue
                    hdr_len = int.from_bytes(raw[:2], "big")
                    if hdr_len > len(raw):
                        continue
                    params, data = ec.get_headers_and_data(raw, hdr_len)
                    if (params.get(b"Path") == b"audio" and params.get(b"Content-Type") == b"audio/mpeg"
                            and data and (pcm := decoder.feed(data))):
                        started = True
                        deadline = loop.time() + GAP_TIMEOUT
                        yield pcm
                elif msg.type == aiohttp.WSMsgType.TEXT:
                    enc = msg.data.encode("utf-8")
                    sep = enc.find(b"\r\n\r\n")
                    if sep == -1:
                        continue
                    params, _ = ec.get_headers_and_data(enc, sep)
                    if params.get(b"Path") == b"turn.end":
                        break
                elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED,
                                  aiohttp.WSMsgType.CLOSING, aiohttp.WSMsgType.ERROR):
                    if started:  # only "turn.end" means that the whole phrase was sent
                        raise ConnectionResetError("the line closed in the middle of a phrase")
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
        deadline = loop.time() + FIRST_AUDIO_TIMEOUT
        if (edge_tts.Communicate is _ORIG_COMMUNICATE and self._warm_task is not None
                and len(text.encode("utf-8")) <= WARM_MAX_BYTES):
            ws = await self._take_warm_ws(deadline - loop.time())
            if ws is not None:
                self.prepare()
                got_audio = False
                try:
                    async with aclosing(self._stream_on_ws(ws, text, deadline)) as pieces:
                        async for pcm in pieces:
                            got_audio = True
                            yield pcm
                    if got_audio:
                        return
                except (FirstAudioTimeout, StallTimeout):
                    raise
                except Exception:
                    if got_audio:
                        raise
        communicate = edge_tts.Communicate(
            text, self.voice, rate=self.rate, pitch=self.pitch,
            boundary="SentenceBoundary",
            connector=self._get_connector(),
            connect_timeout=max(1, math.ceil(FIRST_AUDIO_TIMEOUT)),
            receive_timeout=max(1, math.ceil(FIRST_AUDIO_TIMEOUT)),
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


def first_clause(text: str) -> list[str]:
    """The text cut after its first clause (3 to 10 words), when it is long: the local voice makes
    a whole piece before it is heard (about 0.1 s a word), and the user has waited already."""
    if len(text.split()) > 10 and (cut := FIRST_CLAUSE.match(text)):
        return [cut.group().strip(), text[cut.end():].strip()]
    return [text]


class EdgeFirst:
    """Mixin before a local TTS service (Kokoro or Piper): the online voices speak each phrase first, in
    the user's order (order), edge-tts alone when no order is given.

    When a voice fails before any audio, is offline or may not be used (used-up credits), the next one
    speaks that same phrase once, and the rest of that reply: a reply doesn't go back to an earlier voice,
    the next reply tries them all again. Before the local voice's turn the first phrase of a reply is asked
    from both, and the local one speaks it when the online one is slow (HeadStart). When a voice breaks off after
    some audio, nothing is repeated by itself: on_speech_failed offers the cut phrase for a local
    replay (LocalReplayFrame). online_only: the local voice never speaks, a failure of the last voice is
    an error. Without an online voice the local one speaks, unchanged. A Stop cancels the generator: no
    fallback, no retry.
    """

    # The online voices in the user's order. () means only edge, the edge-tts voice, which is also in order.
    order: tuple[OnlineVoice, ...] = ()
    edge: EdgeVoice | None = None
    # Setting both_languages: this voice speaks for edge what second_for(text) says is in the other language.
    second: EdgeVoice | None = None
    second_for: Callable[[str], bool] = staticmethod(lambda text: False)
    online_only = False
    online: Online | None = None  # edge-tts's server; the other voices know their own
    # (context_id, text, category, replay): a phrase the user may have heard only in part, or
    # not at all. Called once per affected phrase; text stays in memory only.
    on_speech_failed: Callable | None = None
    # For the timing log: who spoke the last piece ("edge", "cartesia", "openai", or None for the local
    # voice) and why it wasn't the voice before it (offline, timeout, slower, stall, no_audio, error,
    # key, used_up, earlier_failure, local_failed; "" if not).
    last_voice: str | None = None
    fallback = ""
    # False while a phrase is being spoken, and when it was cut: never cache it.
    phrase_complete = True
    _replaying = False
    _begun = ""  # the reply (context) that already has its first phrase

    def _dropped(self) -> OrderedDict:
        """How many of the online voices each reply (context) has left behind."""
        if "_left_behind" not in self.__dict__:
            self._left_behind = OrderedDict()
        return self._left_behind

    def drop(self, context_id: str, voices: int):
        contexts = self._dropped()
        contexts[context_id] = voices
        while len(contexts) > KEPT_CONTEXTS:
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
            self.drop(context_id, ALL_VOICES)
        await super().on_turn_context_created(context_id)

    def why_local(self, context_id: str, text: str = "") -> str:
        """Why the local voice speaks a piece: "" when it is simply the chosen voice."""
        voices = [*self.voices_for(""), *([self.second] if self.second else [])]
        if not voices or context_id == "warm-up":
            return ""
        if context_id in self._dropped() or any(voice.resting() for voice in voices):
            return "earlier_failure"
        return "offline" if voices[0].can_say(text) else "used_up"

    def voices_for(self, text: str) -> list[OnlineVoice]:
        """The online voices in the user's order, edge-tts with the voice for the text's language."""
        edge = self.second if self.second and text and self.second_for(text) else self.edge
        return [voice for voice in (edge if one is self.edge else one for one in self.order or (self.edge,)) if voice]

    def ready(self, voice: OnlineVoice) -> bool:
        server = voice.online or self.online
        return not voice.resting() and not (server and not server.reachable())

    def voice_for(self, context_id: str, text: str) -> OnlineVoice | None:
        """The first online voice that may and can speak this piece, or None for the local voice."""
        if context_id == "warm-up":
            return None
        voices = [voice for voice in self.voices_for(text)[self._dropped().get(context_id, 0):] if voice.can_say(text)]
        ready = next((voice for voice in voices if self.ready(voice)), None)
        return ready or (voices[-1] if voices and self.online_only else None)

    def speaker(self, context_id: str, text: str = "") -> str:
        """Who speaks this piece: "<place>:<everything that changes the sound>" or "local"."""
        voice = self.voice_for(context_id, text)
        return f"{voice.place}:{voice.sounds(text)}" if voice else "local"

    async def run_tts(self, text: str, context_id: str):
        if self.voices_for(text):
            speaking = self._speak(text, context_id)
        else:
            speaking = super().run_tts(text, context_id)
        async with aclosing(speaking) as frames:
            async for frame in frames:
                yield frame

    async def _speak(self, text: str, context_id: str, failed: str = ""):
        """The first voice that can speaks the phrase. failed: why the voice before it couldn't."""
        voice = self.voice_for(context_id, text)
        if voice is None and self.online_only:
            self.last_voice, self.fallback = None, failed or self.why_local(context_id, text)
            async for frame in self._nobody(text, context_id, self.fallback):
                yield frame
            return
        if voice is None:
            self.last_voice, self.fallback = None, failed or self.why_local(context_id, text)
            async for frame in self._speak_locally(text, context_id, self._local_frames(text, context_id, bool(failed))):
                yield frame
            return
        self.last_voice, self.fallback = voice.place, failed
        self.phrase_complete = False
        if position := self.voices_for(text).index(voice):
            self.drop(context_id, position)
        first, self._begun = context_id != self._begun or bool(failed), context_id
        local = None
        if first and self.races(voice, context_id, text):
            patience = PATIENCE if voice.patience is None else voice.patience
            local = HeadStart(self._local_frames(text, context_id, from_online=True),
                              max(LOCAL_STARTS_AFTER, patience - LOCAL_NEEDS))
        try:
            async with aclosing(self._speak_online(voice, text, context_id, first, local)) as frames:
                async for frame in frames:
                    yield frame
        finally:
            if local:
                await local.stop()

    def next_online(self, voice: OnlineVoice, text: str) -> bool:
        """Whether another online voice could take this phrase over."""
        voices = self.voices_for(text)
        return any(self.ready(one) and one.can_say(text) for one in voices[voices.index(voice) + 1:])

    def races(self, voice: OnlineVoice, context_id: str, text: str) -> bool:
        """Whether the local voice makes the first phrase of a reply too. Not when it may not speak or another
        online voice is next, for a phrase made ahead of time, or for words it can't say well."""
        return (not self.online_only and not context_id.startswith("warm-up") and not self.next_online(voice, text)
                and not (self.second and self.second_for(text)))

    def _within(self, voice: OnlineVoice, pieces, text: str, first: bool, local: HeadStart | None):
        """The voice's pieces, given up when they start too late for a voice that waits behind it."""
        if local:
            return unless_slower(pieces, local, voice.patience)
        if first and self.next_online(voice, text):
            return starts_within(pieces, max(ONLINE_PATIENCE, voice.patience or 0))
        return pieces

    async def _speak_online(self, voice: OnlineVoice, text: str, context_id: str, first: bool,
                            local: HeadStart | None):
        started = False
        try:
            async with (aclosing(voice.stream(text)) as online,
                        aclosing(self._within(voice, online, text, first, local)) as pieces):
                async for pcm in pieces:
                    if not started:
                        if first and not (pcm := without_silence(pcm)):
                            continue
                        started = True
                        await self.stop_ttfb_metrics()
                    yield TTSAudioRawFrame(audio=pcm, sample_rate=SAMPLE_RATE, num_channels=1,
                                           context_id=context_id)
            if started:
                self.phrase_complete = True
                voice.answered()
                return
            category = "no_audio"
        except Slower:
            category = "slower"
        except StallTimeout:
            category = "stall"
        except TimeoutError:
            category = "stall" if started else "timeout"
        except Refused as refused:
            category = refused.category
        except Exception:  # noqa: BLE001 - any failure means: use the next voice
            category = "error"
        self.fallback = category
        if not started:
            voice.missed()
        if server := voice.online or self.online:
            server.check()
        voices = self.voices_for(text)
        position = voices.index(voice) + 1
        if self.online_only and not any(one.can_say(text) for one in voices[position:]):
            async for frame in self._nobody(text, context_id, category):
                yield frame
            return
        self.drop(context_id, position)
        if started:
            logger.warning(f"The {voice.place} voice failed after audio: {category}; another voice speaks the rest")
            self.last_voice = None
            self._report(context_id, text, category, replay=not self.online_only)
            return
        logger.log("INFO" if category in ("slower", "used_up") else "WARNING",
                   f"The {voice.place} voice gave no audio: {category}; the next voice speaks it")
        if local:
            self.last_voice = None
            spoken = self._speak_locally(text, context_id, local.frames())
        else:
            spoken = self._speak(text, context_id, category)
        async with aclosing(spoken) as frames:
            async for frame in frames:
                yield frame

    async def _nobody(self, text: str, context_id: str, category: str):
        """No voice is left that may speak: the answer stays written, and the window says why."""
        logger.warning(f"The online voice failed: {category}")
        self.phrase_complete = False
        self._report(context_id, text, category, replay=False)
        yield ErrorFrame(error=f"The online voice failed ({FAILURES.get(category, category)}).")

    async def _local_frames(self, text: str, context_id: str, from_online: bool = False):
        """The local voice's sound for a phrase, a long one in two parts so that it starts sooner."""
        if (from_online and getattr(self, "english_delivery", False)
                and not (self.second and self.second_for(text))):
            text = spoken_english(text)
        for part in first_clause(text) if from_online else [text]:
            async with aclosing(super().run_tts(part, context_id)) as frames:
                async for frame in frames:
                    yield frame

    async def _speak_locally(self, text: str, context_id: str, frames=None):
        """The local voice speaks the phrase once. If it fails too, the answer stays written:
        no retry, no loop."""
        self.phrase_complete = False
        spoke = failed = False
        try:
            async with aclosing(frames or self._local_frames(text, context_id)) as sound:
                async for frame in sound:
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
