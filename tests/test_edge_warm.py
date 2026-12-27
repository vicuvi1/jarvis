"""The online voice's ready-made connection (voice/edge.py): what it does with good, malformed
and missing answers, how it hands over to edge-tts's own way within one deadline, and that it
isn't tried at all when the installed edge-tts lacks its inner parts.

Nothing here reaches the network: the socket is a stand-in, and edge-tts's own way is one too.
A test that should stay on the ready-made connection fails at once if it falls back."""
import asyncio
from types import SimpleNamespace

import aiohttp
import pytest

from voice import edge
from voice.edge import EdgeVoice, FirstAudioTimeout, StallTimeout, binary_frame, text_frame


def audio(data: bytes = b"PCM!", header: bytes = b"X-RequestId:1\r\nContent-Type:audio/mpeg\r\nPath:audio\r\n") -> SimpleNamespace:
    return SimpleNamespace(type=aiohttp.WSMsgType.BINARY, data=len(header).to_bytes(2, "big") + header + data)


def words(text: str = "X-RequestId:1\r\nPath:turn.end\r\n\r\n") -> SimpleNamespace:
    return SimpleNamespace(type=aiohttp.WSMsgType.TEXT, data=text)


class FakeSocket:
    """Gives the scripted messages; "wait" never answers (a silent service), an exception is raised."""

    def __init__(self, *messages):
        self.messages, self.closed, self.sent = list(messages), False, []

    async def send_str(self, payload):
        self.sent.append(payload)

    async def receive(self):
        if not self.messages:
            return SimpleNamespace(type=aiohttp.WSMsgType.CLOSED, data=None)
        message = self.messages.pop(0)
        if message == "wait":
            await asyncio.sleep(3600)
        if isinstance(message, Exception):
            raise message
        return message

    async def close(self):
        self.closed = True


class PlainWay:
    """Stands in for edge-tts's own way (EdgeVoice._stream_plain) and notes how it was asked."""

    def __init__(self, *pieces, allowed=True):
        self.pieces, self.allowed, self.asked = pieces, allowed, []

    async def __call__(self, text, deadline):
        assert self.allowed, "fell back to edge-tts's own way (a real connection in the app)"
        self.asked.append((text, deadline))
        for piece in self.pieces:
            yield piece


@pytest.fixture
def no_decoding(monkeypatch):
    monkeypatch.setattr(edge, "Mp3Decoder", lambda: SimpleNamespace(feed=lambda data: data or b""))


async def voice_with(monkeypatch, socket, plain=None):
    voice = EdgeVoice("en-US-AndrewMultilingualNeural")

    async def opened():
        return socket, edge.time.monotonic()

    monkeypatch.setattr(voice, "_open_configured_ws", opened)
    monkeypatch.setattr(voice, "_stream_plain", plain or PlainWay(allowed=False))
    voice.prepare()
    await asyncio.sleep(0)
    return voice


async def said(voice, text="Hello there.") -> list[bytes]:
    return [pcm async for pcm in voice.stream(text)]


async def test_the_ready_made_connection_speaks_and_is_closed(monkeypatch, no_decoding):
    socket = FakeSocket(audio(b"one"), audio(b"two"), words())
    voice = await voice_with(monkeypatch, socket)
    assert await said(voice) == [b"one", b"two"]
    assert socket.closed and any("Hello there." in sent for sent in socket.sent)
    assert voice.last_path == {"path": "warm", "reason": "", "detail": "", "fallback_ms": 0}
    await voice.aclose()


async def test_malformed_messages_are_skipped_and_the_audio_still_comes(monkeypatch, no_decoding):
    socket = FakeSocket(
        SimpleNamespace(type=aiohttp.WSMsgType.BINARY, data=b"\x00"),                 # shorter than its length field
        SimpleNamespace(type=aiohttp.WSMsgType.BINARY, data=b"\xff\xffPath:audio"),    # a header longer than the message
        audio(b"", ),                                                                  # audio without sound
        audio(b"x", header=b"no colon here\r\nPath:audio\r\nContent-Type:audio/mpeg\r\n"),
        audio(b"y", header=b"Path:audio\r\nContent-Type:text/plain\r\n"),              # not sound
        words("no separator at all"), words("Path:response\r\n\r\n{}"),
        audio(b"z"), words())
    voice = await voice_with(monkeypatch, socket)
    assert await said(voice) == [b"x", b"z"]
    assert voice.last_path["path"] == "warm" and socket.closed
    await voice.aclose()


def test_the_frame_readers_need_nothing_from_edge_tts():
    header = b"Path:audio\r\nContent-Type:audio/mpeg\r\n"
    assert binary_frame(len(header).to_bytes(2, "big") + header + b"mp3") == (
        {b"Path": b"audio", b"Content-Type": b"audio/mpeg"}, b"mp3")
    assert binary_frame(b"") is None and binary_frame(b"\x00\x09abc") is None
    assert text_frame("Path:turn.end\r\nX:1\r\n\r\nbody") == ({b"Path": b"turn.end", b"X": b"1"}, b"body")
    assert text_frame("Path:turn.end") is None


async def test_a_cancelled_phrase_closes_the_connection_and_asks_nobody_else(monkeypatch, no_decoding):
    socket = FakeSocket(audio(b"one"), "wait")
    voice = await voice_with(monkeypatch, socket)
    heard = []

    async def listen():
        async for pcm in voice.stream("Hello there."):
            heard.append(pcm)

    task = asyncio.ensure_future(listen())
    await asyncio.sleep(0.05)
    task.cancel()  # Stop, or the user talks over it
    with pytest.raises(asyncio.CancelledError):
        await task
    assert heard == [b"one"] and socket.closed
    await voice.aclose()


async def test_no_audio_goes_on_with_what_is_left_of_the_one_deadline(monkeypatch, no_decoding):
    socket, plain = FakeSocket(words()), PlainWay(b"plain")
    loop = asyncio.get_running_loop()
    before = loop.time()
    voice = await voice_with(monkeypatch, socket, plain)
    assert await said(voice) == [b"plain"]
    assert voice.last_path["path"] == "plain" and voice.last_path["reason"] == "no_audio"
    assert voice.last_path["fallback_ms"] >= 0 and socket.closed
    (text, deadline), = plain.asked
    assert text == "Hello there." and before <= deadline - edge.FIRST_AUDIO_TIMEOUT <= loop.time()
    await voice.aclose()


async def test_an_error_before_any_audio_is_named_and_handed_over(monkeypatch, no_decoding):
    socket, plain = FakeSocket(aiohttp.ClientConnectionError("reset")), PlainWay(b"plain")
    voice = await voice_with(monkeypatch, socket, plain)
    assert await said(voice) == [b"plain"]
    assert voice.last_path["reason"] == "error" and voice.last_path["detail"] == "ClientConnectionError"
    assert "reset" not in str(voice.last_path) and socket.closed
    await voice.aclose()


async def test_an_error_after_audio_is_never_spoken_twice(monkeypatch, no_decoding):
    socket = FakeSocket(audio(b"one"), aiohttp.ClientConnectionError("reset"))
    voice = await voice_with(monkeypatch, socket)  # falling back would say the beginning again
    heard = []
    with pytest.raises(aiohttp.ClientConnectionError):
        async for pcm in voice.stream("Hello there."):
            heard.append(pcm)
    assert heard == [b"one"] and socket.closed
    await voice.aclose()


async def test_silence_is_a_timeout_not_a_second_try(monkeypatch, no_decoding):
    monkeypatch.setattr(edge, "FIRST_AUDIO_TIMEOUT", 0.05)
    monkeypatch.setattr(edge, "GAP_TIMEOUT", 0.05)
    voice = await voice_with(monkeypatch, FakeSocket("wait"))
    with pytest.raises(FirstAudioTimeout):
        await said(voice)
    interrupted = FakeSocket(audio(b"one"), "wait")
    voice = await voice_with(monkeypatch, interrupted)
    heard = []
    with pytest.raises(StallTimeout):
        async for pcm in voice.stream("Hello there."):
            heard.append(pcm)
    assert heard == [b"one"] and interrupted.closed
    await voice.aclose()


async def test_a_deadline_used_up_by_the_ready_made_try_is_not_extended(monkeypatch, no_decoding):
    monkeypatch.setattr(edge, "FIRST_AUDIO_TIMEOUT", 0.05)
    voice = EdgeVoice("en-US-AndrewMultilingualNeural")

    async def never_opens():
        await asyncio.sleep(3600)

    monkeypatch.setattr(voice, "_open_configured_ws", never_opens)
    monkeypatch.setattr(voice, "_stream_plain", PlainWay(allowed=False))
    voice.prepare()
    started = asyncio.get_running_loop().time()
    with pytest.raises(FirstAudioTimeout):
        await said(voice)
    assert asyncio.get_running_loop().time() - started < 0.5
    assert voice.last_path["reason"] == "not_ready" and voice.last_path["fallback_ms"] >= 50
    await voice.aclose()


async def test_an_edge_tts_without_the_inner_parts_is_never_tried_warm(monkeypatch, no_decoding):
    monkeypatch.setattr(edge, "WARM_MISSING", ["get_headers_and_data"])
    voice, plain = EdgeVoice("en-US-AndrewMultilingualNeural"), PlainWay(b"plain")
    opened = []

    async def opens():
        opened.append(1)

    monkeypatch.setattr(voice, "_open_configured_ws", opens)
    monkeypatch.setattr(voice, "_stream_plain", plain)
    voice.prepare()
    await asyncio.sleep(0)
    assert voice._warm_task is None and not opened  # no doomed first try
    assert await said(voice) == [b"plain"]
    assert voice.last_path == {"path": "plain", "reason": "unsupported", "detail": "", "fallback_ms": 0}
    await voice.aclose()


async def test_long_text_and_an_unprepared_voice_take_the_plain_way_at_once(monkeypatch, no_decoding):
    voice, plain = EdgeVoice("en-US-AndrewMultilingualNeural"), PlainWay(b"plain")
    monkeypatch.setattr(voice, "_stream_plain", plain)
    assert await said(voice) == [b"plain"] and voice.last_path["reason"] == "not_prepared"
    socket = FakeSocket(audio(b"warm"), words())
    voice = await voice_with(monkeypatch, socket, plain)
    assert await said(voice, "word " * 1000) == [b"plain"] and voice.last_path["reason"] == "too_long"
    await voice.aclose()


def test_the_installed_edge_tts_has_every_part_the_ready_made_connection_needs():
    assert edge.warm_missing() == [] and edge.WARM_MISSING == []
    assert set(edge.SKIPPED) >= {"unsupported", "not_ready", "no_audio", "error", "too_long"}
