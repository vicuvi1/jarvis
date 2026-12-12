"""Dictation: what the user says while holding the dictation key is typed, not answered."""
from collections.abc import Callable

from pipecat.frames.frames import (
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    TranscriptionFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

TURN_FRAMES = (
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)


class DictationSwitch(FrameProcessor):
    """Sits right after the STT. While on, the next transcript goes to on_text instead of
    Jarvis, and the frames that mark the user's turn are dropped, so the router and Claude
    never notice the recording. The engine turns it on when the dictation key goes down; it
    turns itself off after the transcript."""

    def __init__(self, on_text: Callable[[str], None]):
        super().__init__()
        self.on_text = on_text
        self.on = False

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if self.on and direction == FrameDirection.DOWNSTREAM:
            if isinstance(frame, TranscriptionFrame):
                self.on = False
                if frame.text.strip():
                    self.on_text(frame.text.strip())
                return
            if isinstance(frame, TURN_FRAMES):
                return
        await self.push_frame(frame, direction)
