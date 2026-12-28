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

from voice.audio import PORTAUDIO

STEPS_PER_SEC = 100
SMOOTHING = 0.9
MAX_BACKLOG_SECS = 4
ECHO_TAIL_STEPS = 50  # 0.5 s acoustic room tail after the last played speaker audio


def power(audio: bytes) -> float:
    return float(np.mean(np.frombuffer(audio, dtype=np.int16).astype(np.float64) ** 2)) + 1.0


def ten_ms_frame(audio: bytes, rate: int) -> AudioFrame:
    return AudioFrame(bytearray(audio), rate, 1, rate // STEPS_PER_SEC)


class EchoCanceller(BaseAudioFilter):
    """A Pipecat microphone filter. played() gets every piece of audio sent to the speakers.

    WebRTC works in steps of 10 ms. Each step of mic audio is paired with the next step of
    played audio, or with silence when Jarvis is quiet. Both move at the same speed, so the
    delay between a sound and its echo stays the same, which is what WebRTC needs to find it.
    Noise suppression and a high-pass filter clean room hum and hiss before VAD and STT.
    """

    def __init__(self):
        self.canceller = AudioProcessingModule(
            echo_cancellation=True,
            noise_suppression=True,
            high_pass_filter=True,
        )
        self.mic_rate = 16000
        self.speaker_rate = 24000
        self.waiting = bytearray()
        self._mic_leftover = bytearray()
        self.echo_active_steps = 0
        self.measurements = None
        self.power_before = 1.0
        self.power_after = 1.0
        self.headset_mode = False

    def set_headset_mode(self, enabled: bool):
        """When wearing headphones or Bluetooth earbuds there is no speaker-to-mic acoustic echo,
        and modern earbuds already run onboard ANC/voice DSP. Bypassing WebRTC AEC+NS prevents
        double-processing distortion that clips wake-word consonants and lowers VAD confidence."""
        self.headset_mode = bool(enabled)
        if self.headset_mode:
            self.clear_played()

    async def start(self, sample_rate: int):
        self.mic_rate = sample_rate
        self._mic_leftover.clear()

    async def stop(self):
        self.clear_played()
        self._mic_leftover.clear()

    async def process_frame(self, frame):
        pass

    def clear_played(self):
        """Drop queued speaker reference audio after Stop or barge-in so stale echo is not subtracted."""
        self.waiting.clear()
        self.echo_active_steps = 0
        self.power_before = 1.0
        self.power_after = 1.0

    def played(self, audio: bytes, rate: int):
        if self.headset_mode:
            return
        if rate != self.speaker_rate:
            self.waiting.clear()
        self.speaker_rate = rate
        limit = rate * 2 * MAX_BACKLOG_SECS
        excess = len(self.waiting) + len(audio) - limit
        if excess > 0:
            del self.waiting[:min(excess, len(self.waiting))]
        self.waiting += audio

    def next_played(self) -> tuple[bytes, bool]:
        size = self.speaker_rate // STEPS_PER_SEC * 2
        has_audio = bool(self.waiting)
        step = bytes(self.waiting[:size])
        del self.waiting[:size]
        return step.ljust(size, b"\0"), has_audio

    async def filter(self, audio: bytes) -> bytes:
        if self.headset_mode:
            if self.measurements is not None and audio:
                self.measurements.append(10 * float(np.log10(power(audio) / 32768**2)))
            return audio
        size = self.mic_rate // STEPS_PER_SEC * 2
        self._mic_leftover += audio
        usable = len(self._mic_leftover) - (len(self._mic_leftover) % size)
        if not usable:
            return b""
        chunk = bytes(self._mic_leftover[:usable])
        del self._mic_leftover[:usable]
        cleaned = bytearray()
        for start in range(0, usable, size):
            played, has_audio = self.next_played()
            if has_audio:
                self.echo_active_steps = ECHO_TAIL_STEPS
            elif self.echo_active_steps > 0:
                self.echo_active_steps -= 1
            self.canceller.process_reverse_stream(ten_ms_frame(played, self.speaker_rate))
            mic = ten_ms_frame(chunk[start:start + size], self.mic_rate)
            self.canceller.process_stream(mic)
            cleaned += mic.data.tobytes()
        cleaned_bytes = bytes(cleaned)
        if self.echo_active_steps > 0:
            self.power_before = SMOOTHING * self.power_before + (1 - SMOOTHING) * power(chunk)
            self.power_after = SMOOTHING * self.power_after + (1 - SMOOTHING) * power(cleaned_bytes)
        else:
            self.power_before = 1.0
            self.power_after = 1.0
        if self.measurements is not None:
            self.measurements.append(10 * float(np.log10(power(cleaned_bytes) / 32768**2)))
        return cleaned_bytes

    def lost_db(self) -> float:
        """How much quieter the mic audio of the last moment became while Jarvis was playing:
        about 40 dB when it only heard Jarvis, little when the user was talking, 0 when quiet."""
        if self.headset_mode or self.echo_active_steps <= 0:
            return 0.0
        return 10 * float(np.log10(self.power_before / self.power_after))


class EchoCancellingOutput(LocalAudioOutputTransport):
    """The speakers; tells the echo canceller everything they play."""

    def __init__(self, py_audio: pyaudio.PyAudio, params: LocalAudioTransportParams,
                 echo: EchoCanceller):
        super().__init__(py_audio, params)
        self.echo = echo
        self.input_latency = lambda: 0.0
        self.on_level = None
        self.level_at = 0.0
        self.on_first_write = None
        # (mark, callback): called once when sound of the answer with that mark is written.
        self.on_answer_write = None
        self.on_gap = None
        self.last_write = None
        # How loud Jarvis speaks, 0 to 1 (setting voice_volume and the night voice). The PC's own
        # volume is never touched.
        self.volume = 1.0

    async def start(self, frame):
        await super().start(frame)
        if self._out_stream:
            try:
                delay = round((self._out_stream.get_output_latency() + self.input_latency()) * 1000)
                self.echo.canceller.set_stream_delay_ms(max(0, min(500, delay)))
            except (OSError, RuntimeError):
                # Some drivers expose no latency. Keep WebRTC's own estimate.
                pass

    async def write_audio_frame(self, frame) -> bool:
        if isinstance(frame, QuietAudio):
            return True
        if getattr(self, "volume", 1) < 1 and isinstance(frame, TTSAudioRawFrame):
            samples = np.frombuffer(frame.audio, dtype=np.int16).astype(np.float32) * self.volume
            frame.audio = samples.astype(np.int16).tobytes()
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
            if getattr(self, "on_level", None) and now - self.level_at >= 0.075:
                self.level_at = now
                self.on_level(10 * float(np.log10(power(frame.audio) / 32768**2)))
        if written and callback and self.on_first_write is callback:
            self.on_first_write = None
            callback()
        waiting = getattr(self, "on_answer_write", None)
        if written and waiting and getattr(frame, "mark", None) == waiting[0]:
            self.on_answer_write = None
            waiting[1]()
        return written


class QuietAudio(TTSAudioRawFrame):
    """Speech that isn't played: the answer to a question from the phone, which is written
    there. Pipecat cuts audio into pieces of the frame's own class, so the class is the one
    mark that reaches the speakers; the engine gives it to such a frame."""


class AnswerAudio(TTSAudioRawFrame):
    """Speech of a turn's useful answer. Like QuietAudio, the class is what survives Pipecat's
    cutting into pieces, so `mark` says which answer: see answer_audio."""

    mark = None


def answer_audio(mark: int) -> type:
    """A frame class for one answer's sound, so that only its own pieces tell the engine when
    the answer reached the sound device: never an acknowledgement, a replay or an older answer."""
    return type("AnswerAudio", (AnswerAudio,), {"mark": mark})


class EchoCancellingTransport(LocalAudioTransport):
    """Pipecat's local microphone and speakers, with Jarvis's own voice removed from the mic."""

    def __init__(self, params: LocalAudioTransportParams):
        self.echo = EchoCanceller()
        params.audio_in_filter = self.echo
        with PORTAUDIO:
            super().__init__(params)

    def input_latency(self) -> float:
        stream = getattr(self._input, "_in_stream", None)
        return stream.get_input_latency() if stream else 0.0

    def output(self) -> EchoCancellingOutput:
        if not self._output:
            self._output = EchoCancellingOutput(self._pyaudio, self._params, self.echo)
            self._output.input_latency = self.input_latency
        return self._output
