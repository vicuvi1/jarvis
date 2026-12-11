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

from voice.audio import apply_gain, gain_db_for

MIN_SECONDS = 0.3


class PushToTalkGate(FrameProcessor):
    """Sits right after the microphone. Mic audio is dropped unless the talk key is held.

    While held, audio is collected. On release the whole recording (with gain) is sent
    as one speech segment between VAD start/stop frames, so the STT transcribes it at
    once: no waiting for silence. Pressing also interrupts Jarvis if it is speaking.
    """

    def __init__(self, gain="auto"):
        super().__init__()
        self.gain = gain
        self.held = False
        self.chunks: list[InputAudioRawFrame] = []
        self.released_at: float | None = None

    async def press(self):
        if self.held:
            return
        self.held = True
        self.chunks = []
        await self.push_frame(ProposedUserStartedSpeakingFrame())

    async def release(self) -> bool:
        """End the turn. Returns False if the recording was too short to transcribe."""
        if not self.held:
            return False
        self.held = False
        self.released_at = time.perf_counter()
        speech = self.recording()
        if speech is not None:
            await self.push_frame(VADUserStartedSpeakingFrame())
            await self.push_frame(speech)
            await self.push_frame(VADUserStoppedSpeakingFrame())
        await self.push_frame(ProposedUserStoppedSpeakingFrame())
        return speech is not None

    def recording(self) -> InputAudioRawFrame | None:
        if not self.chunks:
            return None
        first = self.chunks[0]
        samples = np.frombuffer(b"".join(c.audio for c in self.chunks), dtype=np.int16)
        if len(samples) < MIN_SECONDS * first.sample_rate * first.num_channels:
            return None
        samples = apply_gain(samples, gain_db_for(samples, self.gain))
        return InputAudioRawFrame(
            audio=samples.tobytes(), sample_rate=first.sample_rate, num_channels=first.num_channels
        )

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame):
            if self.held:
                self.chunks.append(frame)
            return
        await self.push_frame(frame, direction)
