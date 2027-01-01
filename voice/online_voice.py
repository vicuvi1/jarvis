"""What every online voice shares: how long Jarvis waits for its sound, when it rests after giving
nothing, and how its sound is fetched over HTTPS. No Pipecat here, so the phone's voice can use it.

Each online voice (EdgeVoice in voice/edge.py, OpenAIVoice, CartesiaVoice in voice/cartesia.py) gives
its sound as 16-bit mono pieces at SAMPLE_RATE from stream(text); EdgeFirst in voice/edge.py asks them
in the user's order.
"""
import asyncio
import socket
import time
from contextlib import aclosing

import av
import httpx
from loguru import logger

SAMPLE_RATE = 24000
# No audio this long after asking (metadata doesn't count) and another voice speaks instead.
FIRST_AUDIO_TIMEOUT = 2.5
# Audio had started, then nothing for this long: the phrase is cut (a stall).
GAP_TIMEOUT = 3.0
MISSES_BEFORE_REST = 2  # phrases in a row without any audio
REST_SECS = 120.0
CHECK_EVERY = 30
WARM_FOR_SECS = 30.0  # an open connection is used again without asking for a new one


class FirstAudioTimeout(TimeoutError):
    """No audio came within FIRST_AUDIO_TIMEOUT of asking."""


class StallTimeout(TimeoutError):
    """Audio had started, then nothing more came for GAP_TIMEOUT."""


class Refused(Exception):
    """The service answered, but gives no sound. category: a key of FAILURES in voice/edge.py."""

    category = "error"


class KeyRefused(Refused):
    category = "key"


class UsedUp(Refused):
    category = "used_up"


class Online:
    """Remembers whether an online speech server can be reached, checked in the background at
    most every CHECK_EVERY seconds, so an offline PC goes straight to the local voice."""

    def __init__(self, host: str):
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


class OnlineVoice:
    """One online voice. place: a key of PLACE_NAMES in voice/speech_plan.py. patience: seconds it gets
    to start before the next voice takes the phrase. online: whether its server can be reached."""

    place = ""
    patience = FIRST_AUDIO_TIMEOUT
    online: Online | None = None
    misses = 0
    rests_until = 0.0

    def sounds(self, text: str = "") -> str:
        """Everything that changes how the text sounds with this voice (for the reply cache)."""
        raise NotImplementedError

    def can_say(self, text: str) -> bool:
        """False when this text must not be sent (Cartesia's free amount is used up)."""
        return True

    def prepare(self):
        """Open the connection while Claude thinks, so the first word comes sooner."""

    async def aclose(self):
        """Close what prepare and stream opened."""

    def resting(self) -> bool:
        """This voice gave nothing several times in a row; another voice speaks for a while."""
        return time.monotonic() < self.rests_until

    def rest(self, secs: float = REST_SECS):
        self.rests_until = time.monotonic() + secs

    def answered(self):
        self.misses = 0

    def missed(self):
        """No audio at all. Some voices do this for hours, and each time the user would wait
        for nothing."""
        self.misses += 1
        if self.misses >= MISSES_BEFORE_REST and not self.resting():
            self.rest()


class Mp3Decoder:
    """MP3 bytes in, 16-bit mono PCM at 24 kHz out, piece by piece."""

    def __init__(self):
        self.codec = av.CodecContext.create("mp3", "r")
        self.resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)

    def feed(self, data: bytes | None) -> bytes:
        pcm = []
        for packet in [*self.codec.parse(data), *([None] if data is None else [])]:
            try:
                frames = self.codec.decode(packet)
            except av.error.InvalidDataError:
                continue  # a title or cover before the sound: players skip it too
            pcm += [part.to_ndarray().tobytes() for frame in frames for part in self.resampler.resample(frame)]
        return b"".join(pcm)


async def in_time(pieces):
    """The pieces of sound. Raises FirstAudioTimeout or StallTimeout when they take too long."""
    limit, too_late = FIRST_AUDIO_TIMEOUT, FirstAudioTimeout
    while True:
        try:
            piece = await asyncio.wait_for(anext(pieces), limit)
        except StopAsyncIteration:
            return
        except TimeoutError:
            raise too_late from None
        yield piece
        limit, too_late = GAP_TIMEOUT, StallTimeout


class HttpVoice(OnlineVoice):
    """An online voice that answers one HTTPS request per phrase with the sound as it is made.
    Whoever stops reading closes the connection, so nothing more of the phrase is fetched."""

    url = ""
    warm_url = ""

    def __init__(self, key: str):
        self.key = key
        self._client: httpx.AsyncClient | None = None
        self._warmed = 0.0
        self._warming: asyncio.Task | None = None

    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.key}"}

    def body(self, text: str) -> dict:
        raise NotImplementedError

    def request(self, text: str) -> dict:
        """What is sent for a phrase, as httpx takes it."""
        return {"url": self.url, "headers": self.headers(), "json": self.body(text)}

    def decoder(self) -> Mp3Decoder | None:
        """What turns the answer into plain samples, None when it is that already."""
        return None

    def refusal(self, reply: httpx.Response) -> Refused:
        return KeyRefused() if reply.status_code in (401, 403) else Refused()

    def client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(None, connect=FIRST_AUDIO_TIMEOUT),
                                             limits=httpx.Limits(keepalive_expiry=60))
        return self._client

    def prepare(self):
        if self._warming or time.monotonic() - self._warmed < WARM_FOR_SECS:
            return
        self._warming = asyncio.get_running_loop().create_task(self._warm())

    async def _warm(self):
        try:
            await self.client().head(self.warm_url, timeout=FIRST_AUDIO_TIMEOUT)
            self._warmed = time.monotonic()
        except httpx.HTTPError as error:
            logger.debug(f"{self.place} voice: no connection ahead of time ({type(error).__name__})")
        finally:
            self._warming = None

    async def aclose(self):
        if self._warming:
            self._warming.cancel()
            await asyncio.gather(self._warming, return_exceptions=True)
        if self._client:
            await self._client.aclose()

    async def stream(self, text: str):
        self._warmed = 0.0  # a phrase that is cut off closes its connection: the next turn opens a new one
        async with aclosing(self._fetch(text)) as fetched, aclosing(in_time(fetched)) as pieces:
            async for pcm in pieces:
                yield pcm
        self._warmed = time.monotonic()

    async def _fetch(self, text: str):
        async with self.client().stream("POST", **self.request(text)) as reply:
            if reply.status_code != 200:
                await reply.aread()
                raise self.refusal(reply)
            if decoder := self.decoder():
                async for data in reply.aiter_bytes():
                    if data and (pcm := decoder.feed(data)):
                        yield pcm
                if pcm := decoder.feed(None):
                    yield pcm
                return
            half = b""  # a 16-bit sample can arrive in two parts
            async for data in reply.aiter_bytes():
                data = half + data
                whole = len(data) - len(data) % 2
                half = data[whole:]
                if whole:
                    yield data[:whole]
