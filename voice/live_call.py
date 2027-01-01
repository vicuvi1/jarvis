"""A live call with the user's own phone: the microphone stays open and both sides can talk at once.

The phone app (plugins/companion/web/live.js) and the PC are joined by WebRTC: encrypted, straight
from one to the other, without a server in between. When a firewall or a network lets no WebRTC through, the
same call runs over the page's own connection (SocketLine): that works whenever the page itself opens.
What the phone hears goes through the same gate as the desk's open
conversation (VAD and Smart Turn, voice/wake_word.py) and the same speech recognition. The words
are then asked like any question from the phone, so the router, the PIN and the yes/no rules are
the same. Jarvis's voice is what the desk's voice makes for that answer (voice/engine.py).

When the user starts to talk, Jarvis's voice pauses at once. Real words end that answer; a cough
or "mm-hmm" lets it go on where it was.

A phone that lies nearby can also listen for the name (by_name): then only a sentence that starts with
"Jarvis" is asked, and follow-ups for a few seconds after an answer. What else is said near the phone is
dropped here on the PC, like at its own microphone.
"""
import asyncio
import fractions
import ipaddress
import re
import time
from collections.abc import Awaitable, Callable

from aiortc.exceptions import InvalidStateError
from aiortc.mediastreams import MediaStreamError, MediaStreamTrack
from av import AudioFrame, AudioResampler
from loguru import logger
from pipecat.frames.frames import (
    InputAudioRawFrame,
    StartFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.transports.base_transport import TransportParams
from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection
from pipecat.transports.smallwebrtc.transport import SmallWebRTCTransport
from pipecat.workers.runner import WorkerRunner

from brain.confirm import is_backchannel, is_stop
from core.approvals import new_id
from core.loops import spawn
from voice.live_words import head_start, show_words
from voice.name import without_name
from voice.wake_word import FOLLOW_UP_SECS, NORMAL_VAD, SAMPLE_RATE, WakeWordGate

VOICE_RATE = 48000  # what Opus, the call's sound format, works with
PIECE = VOICE_RATE // 50  # 20 ms
SOCKET_RATE = 24000  # Jarvis's voice over the page's own connection, uncompressed
CONNECT_SECS = 20
NO_WORDS_SECS = 10
CANDIDATE_ADDRESS = re.compile(r"a=candidate:\S+ \d+ \S+ \d+ (\S+) ")
TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")


def only_from(sdp: str, address: str) -> str:
    """The answer with only the Tailscale address in it, so the phone never learns or uses
    another one. Unchanged when that address isn't among them (tests, no Tailscale)."""
    lines = sdp.splitlines(keepends=True)
    ours = [line for line in lines
            if not (found := CANDIDATE_ADDRESS.match(line)) or found[1] == address]
    return "".join(ours) if any(line.startswith("a=candidate:") for line in ours) else sdp


def only_tailscale(sdp: str) -> str:
    """The phone's offer with only its Tailscale addresses, when it has one: the PC then never knocks on
    the phone's other addresses. On Windows a "nobody there" from one of those can make Python's
    network loop deaf for good, and the call never joins."""
    def tailscale(line: str) -> bool:
        try:
            return ipaddress.ip_address(CANDIDATE_ADDRESS.match(line)[1]) in TAILSCALE_NET
        except ValueError:  # a name in place of an address
            return False

    lines = sdp.splitlines(keepends=True)
    if not any(CANDIDATE_ADDRESS.match(line) and tailscale(line) for line in lines):
        return sdp
    return "".join(line for line in lines if not CANDIDATE_ADDRESS.match(line) or tailscale(line))


class PhoneVoice(MediaStreamTrack):
    """Jarvis's voice on its way to the phone, played at the speed of speech. Between answers,
    and while it is paused, it sends silence."""

    kind = "audio"

    def __init__(self, on_change: Callable[[], None], rate: int = VOICE_RATE):
        """on_change(): the voice starts, or everything was played."""
        super().__init__()
        self.on_change = on_change
        self.rate, self.piece = rate, rate // 50
        self.sound = bytearray()
        self.paused = False
        self.sounds_like = (0, 0)
        self.resampler: AudioResampler | None = None
        self.started: float | None = None
        self.sent = 0

    def play(self, frame: TTSAudioRawFrame):
        if self.sounds_like != (frame.sample_rate, frame.num_channels):  # another voice took over
            self.sounds_like = (frame.sample_rate, frame.num_channels)
            self.resampler = AudioResampler(format="s16", layout="mono", rate=self.rate)
        piece = AudioFrame(format="s16", layout="mono" if frame.num_channels == 1 else "stereo",
                           samples=len(frame.audio) // 2 // frame.num_channels)
        piece.planes[0].update(frame.audio)
        piece.sample_rate = frame.sample_rate
        silent_before = not self.sound
        for ready in self.resampler.resample(piece):
            self.sound += ready.to_ndarray().tobytes()
        if silent_before and self.sound:
            self.on_change()

    def clear(self):
        self.resampler = None
        self.sounds_like = None
        if self.sound:
            self.sound.clear()
            self.on_change()

    async def next_sound(self) -> bytes:
        """The next 20 ms, when it is time for them. b"" while there is nothing to hear."""
        now = time.monotonic()
        if self.started is None:
            self.started = now
        wait = self.started + self.sent / self.rate - now
        if wait > 0:
            await asyncio.sleep(wait)
        elif wait < -0.1:
            self.started = now - self.sent / self.rate
        self.sent += self.piece
        sound = b""
        if self.sound and not self.paused:
            sound = bytes(self.sound[:self.piece * 2])
            del self.sound[:self.piece * 2]
            if not self.sound:
                self.on_change()
        return sound

    async def recv(self) -> AudioFrame:
        if self.readyState != "live":
            raise MediaStreamError
        at = self.sent
        sound = await self.next_sound()
        frame = AudioFrame(format="s16", layout="mono", samples=self.piece)
        frame.planes[0].update(sound.ljust(self.piece * 2, b"\0"))
        frame.sample_rate = self.rate
        frame.pts = at
        frame.time_base = fractions.Fraction(1, self.rate)
        return frame


class SocketSound(FrameProcessor):
    """The phone's microphone as it comes over the page's own connection."""

    def __init__(self):
        super().__init__()
        self.running = False

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)
        if isinstance(frame, StartFrame):
            self.running = True

    async def take(self, sound: bytes):
        if self.running:
            await self.push_frame(InputAudioRawFrame(audio=sound, sample_rate=SAMPLE_RATE, num_channels=1))


class SocketLine:
    """The call's line when there is no direct one: a WebSocket of the page (plugins/companion/server.py).
    The phone sends 16 kHz sound, and gets Jarvis's voice at 24 kHz and the same messages as over WebRTC."""

    def __init__(self, send: Callable[[bytes | dict], Awaitable], close: Callable[[], Awaitable]):
        self.send = send
        self.close = close
        self.microphone = SocketSound()
        self.messages: asyncio.Queue[dict] = asyncio.Queue()
        self.sending: list[asyncio.Task] = []

    def start(self, voice: PhoneVoice):
        self.sending = [asyncio.create_task(self.send_voice(voice)), asyncio.create_task(self.send_messages())]

    async def send_voice(self, voice: PhoneVoice):
        while True:
            if sound := await voice.next_sound():
                await self.send(sound)

    async def send_messages(self):
        while True:
            await self.send(await self.messages.get())

    def send_app_message(self, message: dict):
        self.messages.put_nowait(message)

    async def disconnect(self):
        for task in self.sending:
            task.cancel()
        await asyncio.gather(*self.sending, return_exceptions=True)
        await self.close()


class CallWords(FrameProcessor):
    """The end of the call's pipeline: hands on what speech recognition heard."""

    def __init__(self, on_words: Callable[[str], Awaitable[None]]):
        super().__init__()
        self.on_words = on_words

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame):
            await self.on_words(frame.text)
        await self.push_frame(frame, direction)


class LiveCall:
    """One call. States the phone shows: waiting (for the name), listening, hearing (the user talks),
    thinking, speaking."""

    def __init__(self, ask: Callable[[str, str], Awaitable], cut: Callable[[], Awaitable[None]],
                 by_name: Callable | None = None, socket: SocketLine | None = None):
        """ask(words, request_id): asks Jarvis.
        cut(): the user has something else to say, so the answer being made ends.
        by_name(samples): speech recognition for the first words; then a sentence needs the name.
        socket: the line, when it isn't a direct one (WebRTC)."""
        self.ask = ask
        self.cut = cut
        self.by_name = by_name
        self.follow_up_over: asyncio.TimerHandle | None = None
        self.connection = socket or SmallWebRTCConnection(connection_timeout_secs=CONNECT_SECS)
        self.voice = PhoneVoice(self.voice_changed, SOCKET_RATE if socket else VOICE_RATE)
        self.gate: WakeWordGate | None = None
        self.stt = None
        self.runner: WorkerRunner | None = None
        self.no_words: asyncio.TimerHandle | None = None
        self.on_talking: Callable[[], None] = lambda: None  # the connection to Claude opens
        self.asked = ""  # the request id of the question whose answer isn't complete
        self.said_before = ""
        self.state = ""
        self.joined = asyncio.Event()
        self.over = asyncio.Event()

    async def start(self, offer: dict | None, stt, turn_model, hear=None, fix_words: FrameProcessor | None = None,
                    address: str = "", is_me=None) -> dict:
        """Takes the phone's offer and gives the answer for it; None for both over a SocketLine.
        stt: a Pipecat speech recognition service; turn_model: its own Smart Turn model;
        hear: for noticing hesitations (WakeWordGate); fix_words: the user's own words;
        address: the only address of this PC the phone may use."""
        microphone = await (self.take_offer(offer) if offer else self.take_socket())
        self.gate = WakeWordGate("auto", self.by_name, turn_model, self.user_talks, self.user_stopped, hear=hear)
        if is_me is not None:
            self.gate.is_me = is_me
        self.gate.always_open = not self.by_name
        self.gate.on_speakers = True
        self.stt = stt
        if hasattr(stt, "on_nothing_heard"):
            stt.on_nothing_heard = self.nothing_heard
        parts = [microphone, self.gate, stt, fix_words, CallWords(self.heard)]
        self.runner = WorkerRunner(handle_sigint=False)
        await self.runner.add_workers(PipelineWorker(
            Pipeline([part for part in parts if part]),
            params=PipelineParams(audio_in_sample_rate=SAMPLE_RATE), cancel_on_idle_timeout=False))
        answer = self.connection.get_answer() if offer else None
        self.show()
        return {"type": answer["type"], "sdp": only_from(answer["sdp"], address)} if answer else None

    async def take_offer(self, offer: dict) -> FrameProcessor:
        """The direct line (WebRTC). Gives the part that brings the phone's sound."""
        if "m=audio" not in offer["sdp"]:
            raise ValueError("the phone's offer has no sound in it")
        await self.connection.initialize(sdp=only_tailscale(offer["sdp"]), type=offer["type"])
        self.connection.replace_audio_track(self.voice)
        for ending in ("disconnected", "closed", "failed"):
            self.connection.add_event_handler(ending, self.line_ended)
        self.connection.add_event_handler("connected", self.line_joined)
        self.connection.add_event_handler("app-message", self.phone_says)
        return SmallWebRTCTransport(self.connection, TransportParams(audio_in_enabled=True)).input()

    async def take_socket(self) -> FrameProcessor:
        self.connection.start(self.voice)
        self.joined.set()
        return self.connection.microphone

    async def line_joined(self, *_):
        self.joined.set()

    async def run(self):
        """Until either side hangs up or the line is lost."""
        running = asyncio.create_task(self.runner.run())
        over = asyncio.create_task(self.over.wait())
        try:
            await asyncio.wait({running, over}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            over.cancel()
            for timer in (self.no_words, self.follow_up_over):
                if timer:
                    timer.cancel()
            self.voice.stop()
            await self.runner.cancel()
            await asyncio.gather(running, return_exceptions=True)
            await self.connection.disconnect()

    async def line_ended(self, *_):
        self.over.set()

    def hang_up(self):
        self.over.set()

    async def phone_says(self, _connection, message: dict):
        """A tap on the phone while Jarvis speaks."""
        if message.get("type") == "quiet":
            await self.heard("stop")

    # What the user says

    def user_talks(self):
        """The first moment of a sentence, or of a noise: Jarvis is quiet until we know which."""
        self.voice.paused = True
        self.stop_waiting()
        self.show("hearing")
        self.on_talking()
        if paused := head_start(self.gate, self.stt):
            spawn(show_words(self.gate.so_far, None, lambda: self.gate.held, lambda _: None, paused), "the words of a call")

    def user_stopped(self, had_speech: bool):
        if not had_speech:
            self.go_on()
            return
        self.show("thinking")
        self.no_words = asyncio.get_running_loop().call_later(NO_WORDS_SECS, self.nothing_heard)

    def stop_waiting(self):
        if self.no_words:
            self.no_words.cancel()
            self.no_words = None

    def nothing_heard(self):
        self.stop_waiting()
        self.go_on()

    def go_on(self):
        """It was no sentence: the answer goes on where it was paused, or the half said before it is asked."""
        if self.gate.held:
            return
        if self.said_before:
            text, self.said_before = self.said_before, ""
            spawn(self.take(text), "asking the kept words")
            return
        self.voice.paused = False
        self.show()

    async def heard(self, text: str):
        self.stop_waiting()
        text = without_name((text or "").strip())
        answering = bool(self.asked or self.voice.sound)
        if not text or (answering and is_backchannel(text)):
            self.go_on()
            return
        if self.gate.held and not is_stop(text):  # they are talking on: it is one question
            self.said_before = f"{self.said_before} {text}".strip()
            return
        whole, self.said_before = f"{self.said_before} {text}".strip(), ""
        await self.take(whole, stop=is_stop(text))

    async def take(self, text: str, stop: bool = False):
        """A whole sentence: what plays ends, and unless it was a stop Jarvis is asked."""
        self.asked = "" if stop else new_id()
        self.voice.clear()
        self.voice.paused = self.gate.held
        await self.cut()
        if self.asked:
            self.tell({"type": "heard", "text": text, "request_id": self.asked})
            await self.ask(text, self.asked)
        self.show()

    # What Jarvis says

    def play(self, frame: TTSAudioRawFrame):
        self.voice.play(frame)

    def answered(self, request_id: str):
        """That answer is complete; its last words may still be on their way."""
        if request_id == self.asked:
            self.asked = ""
            self.show()

    def voice_changed(self):
        """While Jarvis speaks only a clear voice interrupts, so its own sound from the phone's
        speaker doesn't. In an open conversation the gate only needs the right VAD settings."""
        if self.voice.sound:
            self.gate.open_while_speaking()
        else:
            self.gate.guard_after_speaking(0.35)
            if self.by_name:
                self.follow_up()
            else:
                self.gate.listen(0, NORMAL_VAD)
        self.show()

    def follow_up(self):
        """Jarvis just spoke: for a moment the next question needs no name."""
        self.gate.open_follow_up()
        if self.follow_up_over:
            self.follow_up_over.cancel()
        self.follow_up_over = asyncio.get_running_loop().call_later(FOLLOW_UP_SECS + 0.1, self.show)

    @property
    def needs_name(self) -> bool:
        return not self.gate.always_open and time.monotonic() > self.gate.follow_up_until

    def show(self, state: str = ""):
        """Tell the phone what happens now, once per change."""
        if not state and self.gate.held:
            state = "hearing"
        state = state or ("speaking" if self.voice.sound else "thinking" if self.asked
                          else "waiting" if self.needs_name else "listening")
        if state != self.state:
            self.state = state
            self.tell({"type": "state", "state": state})

    def tell(self, message: dict):
        try:
            self.connection.send_app_message(message)
        except InvalidStateError:
            logger.debug("The phone didn't get a message: the line is closing")

