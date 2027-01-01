"""Push-to-talk gate: the talk key decides when the user's turn starts and ends."""
import time

import numpy as np
from pipecat.frames.frames import (
    InputAudioRawFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameProcessor

from voice.audio import apply_gain, gain_db_for, peak_dbfs

MIN_SECONDS = 0.3
PRE_ROLL_SECS = 0.2
LEVEL_EVERY_SECS = 0.08


class PushToTalkGate(FrameProcessor):
    """Sits right after the microphone. Mic audio is dropped unless the talk key is held.

    While held, audio is collected. On release the whole recording (with gain) is sent
    as one speech segment between VAD start/stop frames, so the STT transcribes it at
    once: no waiting for silence. Pressing also interrupts Jarvis if it is speaking.
    """

    raw_peak: float | None = None  # the last recording: its loudest moment before gain (dBFS)
    secs = 0.0  # and how long it was

    def __init__(self, gain="auto", on_level=None):
        super().__init__()
        self.gain = gain
        self.on_level = on_level
        self.level_sent_at = 0.0
        self.held = False
        # The open turn is dictation: its frames say so (voice/dictation.py)
        self.dictated = False
        self.muted = False
        self.last_audio_at = time.monotonic()
        self.chunks: list[InputAudioRawFrame] = []
        self.pre_roll: list[InputAudioRawFrame] = []
        self.lead = 0  # samples from just before the key went down
        self.released_at: float | None = None
        self.trailing_ms = None
        # Why the last turn ended: "key" (released), "cancelled" (Mute), and for a turn without
        # the key (voice/wake_word.py) "smart_turn", "silence", "hesitation_wait", "no_speech",
        # "limit" or "not_my_voice". Never what was said.
        self.ended_by = ""

    async def press(self):
        if self.held:
            return
        self.held = True
        self.ended_by = ""
        self.chunks = list(self.pre_roll)
        self.lead = sum(len(frame.audio) // 2 for frame in self.chunks)
        self.pre_roll.clear()
        await self.broadcast_interruption()
        await self.push_turn_frame(ProposedUserStartedSpeakingFrame())

    async def release(self) -> bool:
        """End the turn. Returns False if the recording was too short to transcribe."""
        if not self.held:
            return False
        self.held = False
        self.ended_by = self.ended_by or "key"
        self.released_at = time.perf_counter()
        self.trailing_ms = None
        speech = self.recording()
        if speech is not None:
            await self.push_turn_frame(VADUserStartedSpeakingFrame())
            await self.push_turn_frame(speech)
            await self.push_turn_frame(VADUserStoppedSpeakingFrame())
        await self.push_turn_frame(ProposedUserStoppedSpeakingFrame())
        return speech is not None

    async def cancel(self) -> bool:
        """Mute: an open turn ends without being sent. What was recorded so far, and the sound
        kept from just before a turn, is thrown away. True when a turn was open."""
        was_held = self.held
        self.held = False
        self.ended_by = "cancelled"
        self.chunks.clear()
        self.pre_roll.clear()
        self.lead = 0
        if was_held:
            await self.push_turn_frame(ProposedUserStoppedSpeakingFrame())
        return was_held

    async def push_turn_frame(self, frame):
        frame.metadata["dictated"] = self.dictated
        await self.push_frame(frame)

    def report_level(self, frame: InputAudioRawFrame):
        """Send the mic volume (dBFS) to on_level a few times a second, for the UI."""
        now = time.perf_counter()
        if not self.on_level or now - self.level_sent_at < LEVEL_EVERY_SECS:
            return
        self.level_sent_at = now
        samples = np.frombuffer(frame.audio, dtype=np.int16).astype(np.float32)
        rms = float(np.sqrt(np.mean(samples ** 2))) if len(samples) else 0.0
        self.on_level(round(20 * np.log10(max(rms, 1.0) / 32768), 1))

    def recording(self) -> InputAudioRawFrame | None:
        self.raw_peak, self.secs = None, 0.0
        if not self.chunks:
            return None
        first = self.chunks[0]
        samples = np.frombuffer(b"".join(c.audio for c in self.chunks), dtype=np.int16)
        if len(samples) - self.lead < MIN_SECONDS * first.sample_rate * first.num_channels:
            return None
        self.trailing_ms = trailing_quiet_ms(samples, first.sample_rate * first.num_channels)
        self.raw_peak = peak_dbfs(samples)
        self.secs = (len(samples) - self.lead) / (first.sample_rate * first.num_channels)
        samples = apply_gain(samples, gain_db_for(samples, self.gain))
        return InputAudioRawFrame(
            audio=samples.tobytes(), sample_rate=first.sample_rate, num_channels=first.num_channels
        )

    def so_far(self) -> np.ndarray:
        """What was said so far in this turn, with gain."""
        samples = np.frombuffer(b"".join(chunk.audio for chunk in self.chunks), dtype=np.int16)
        return apply_gain(samples, gain_db_for(samples, self.gain)) if len(samples) else samples

    def at_pause(self, heard: int, pause_ms: int, new_secs: float = MIN_SECONDS) -> tuple[np.ndarray | None, int]:
        """The recording so far, with gain, when the user just paused after at least new_secs of new
        words; and how many samples had been spoken by then. heard: that number from the pause before."""
        if not self.chunks:
            return None, heard
        rate = self.chunks[0].sample_rate
        samples = np.frombuffer(b"".join(chunk.audio for chunk in self.chunks), dtype=np.int16)
        quiet = trailing_quiet_ms(samples, rate)
        if quiet is None or quiet < pause_ms:
            return None, heard
        spoken = len(samples) - quiet * (rate // 1000)
        if spoken - heard < new_secs * rate:
            return None, heard
        return apply_gain(samples, gain_db_for(samples, self.gain)), spoken

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame):
            self.last_audio_at = time.monotonic()
            if self.held and not self.muted:
                self.chunks.append(frame)
                self.report_level(frame)
            elif not self.muted:
                self.pre_roll.append(frame)
                max_bytes = int(PRE_ROLL_SECS * frame.sample_rate * frame.num_channels * 2)
                while len(self.pre_roll) > 1 and sum(len(f.audio) for f in self.pre_roll) > max_bytes:
                    self.pre_roll.pop(0)
            return
        await self.push_frame(frame, direction)


def trailing_quiet_ms(samples: np.ndarray, rate: int) -> int | None:
    """Estimate the final quiet tail from 10 ms blocks, without another inference pass."""
    size = rate // 100
    count = len(samples) // size
    if not count:
        return None
    blocks = samples[-count * size:].astype(np.float32).reshape(count, size)
    energy = np.mean(blocks * blocks, axis=1)
    audible = np.flatnonzero(energy > max(32 ** 2, energy.max() * 0.01))
    return int(count - 1 - audible[-1]) * 10 if audible.size else None
