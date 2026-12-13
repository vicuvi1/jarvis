"""Echo cancelling: removes Jarvis's own voice from what the microphone hears.

The mic stays open while Jarvis speaks, so you can talk over it. On speakers it then hears
Jarvis too, and would answer itself. WebRTC's echo canceller (the one browsers use in calls,
from the livekit package, on the CPU) gets both sounds, what we play and what the mic hears,
and subtracts the first from the second.
"""
import time

import numpy as np
import pyaudio
from livekit.rtc import AudioFrame
from livekit.rtc.apm import AudioProcessingModule
from pipecat.audio.filters.base_audio_filter import BaseAudioFilter
from pipecat.frames.frames import TTSAudioRawFrame
from pipecat.transports.local.audio import (
    LocalAudioOutputTransport,
    LocalAudioTransport,
    LocalAudioTransportParams,
)

STEPS_PER_SEC = 100
SMOOTHING = 0.9


def power(audio: bytes) -> float:
    return float(np.mean(np.frombuffer(audio, dtype=np.int16).astype(np.float64) ** 2)) + 1.0


def ten_ms_frame(audio: bytes, rate: int) -> AudioFrame:
    return AudioFrame(bytearray(audio), rate, 1, rate // STEPS_PER_SEC)


class EchoCanceller(BaseAudioFilter):
    """A Pipecat microphone filter. played() gets every piece of audio sent to the speakers.

    WebRTC works in steps of 10 ms. Each step of mic audio is paired with the next step of
    played audio, or with silence when Jarvis is quiet. Both move at the same speed, so the
    delay between a sound and its echo stays the same, which is what WebRTC needs to find it.
    """

    def __init__(self):
        self.canceller = AudioProcessingModule(echo_cancellation=True)
        self.mic_rate = 16000
        self.speaker_rate = 24000
        self.waiting = bytearray()
        self.power_before = 1.0
        self.power_after = 1.0

    async def start(self, sample_rate: int):
        self.mic_rate = sample_rate

    async def stop(self):
        self.waiting.clear()

    async def process_frame(self, frame):
        pass

    def played(self, audio: bytes, rate: int):
        self.speaker_rate = rate
        self.waiting += audio

    def next_played(self) -> bytes:
        size = self.speaker_rate // STEPS_PER_SEC * 2
        step = bytes(self.waiting[:size])
        del self.waiting[:size]
        return step.ljust(size, b"\0")

    async def filter(self, audio: bytes) -> bytes:
        size = self.mic_rate // STEPS_PER_SEC * 2
        cleaned = bytearray()
        for start in range(0, len(audio), size):
            self.canceller.process_reverse_stream(
                ten_ms_frame(self.next_played(), self.speaker_rate))
            mic = ten_ms_frame(audio[start:start + size], self.mic_rate)
            self.canceller.process_stream(mic)
            cleaned += mic.data.tobytes()
        self.power_before = SMOOTHING * self.power_before + (1 - SMOOTHING) * power(audio)
        self.power_after = SMOOTHING * self.power_after + (1 - SMOOTHING) * power(cleaned)
        return bytes(cleaned)

    def lost_db(self) -> float:
        """How much quieter the mic audio of the last moment became: about 40 dB when it only
        heard Jarvis, little when the user was talking."""
        return 10 * float(np.log10(self.power_before / self.power_after))


class EchoCancellingOutput(LocalAudioOutputTransport):
    """The speakers; tells the echo canceller everything they play."""

    def __init__(self, py_audio: pyaudio.PyAudio, params: LocalAudioTransportParams,
                 echo: EchoCanceller):
        super().__init__(py_audio, params)
        self.echo = echo
        self.on_first_write = None
        self.on_gap = None
        self.last_write = None

    async def write_audio_frame(self, frame) -> bool:
        self.echo.played(frame.audio, frame.sample_rate)
        if not isinstance(frame, TTSAudioRawFrame):
            return await super().write_audio_frame(frame)
        callback = self.on_first_write
        written = await super().write_audio_frame(frame)
        if written:
            now = time.perf_counter()
            if self.last_write and now - self.last_write > 0.15 and self.on_gap:
                self.on_gap()
            self.last_write = now
        if written and callback and self.on_first_write is callback:
            self.on_first_write = None
            callback()
        return written


class EchoCancellingTransport(LocalAudioTransport):
    """Pipecat's local microphone and speakers, with Jarvis's own voice removed from the mic."""

    def __init__(self, params: LocalAudioTransportParams):
        self.echo = EchoCanceller()
        params.audio_in_filter = self.echo
        super().__init__(params)

    def output(self) -> EchoCancellingOutput:
        if not self._output:
            self._output = EchoCancellingOutput(self._pyaudio, self._params, self.echo)
        return self._output
