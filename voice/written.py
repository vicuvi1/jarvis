"""Keeps the written part of a reply away from the voice (see core/replies.py)."""
from collections.abc import Callable

from pipecat.frames.frames import (
    InterruptionFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
)
from pipecat.processors.frame_processor import FrameProcessor

from core.replies import split_reply, sure_length


class WrittenPart(FrameProcessor):
    """Sits right before the voice. When the written part begins, the reply is over for the
    voice, so it says its last sentence at once instead of waiting for Claude to finish.
    on_written gets the written text as it comes."""

    def __init__(self, on_written: Callable[[str], None]):
        super().__init__()
        self.on_written = on_written
        self.start_reply()

    def start_reply(self):
        self.text, self.passed_on, self.writing = "", 0, False

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, (LLMFullResponseStartFrame, InterruptionFrame)):
            self.start_reply()
        elif isinstance(frame, LLMTextFrame):
            await self.take(frame.text, direction)
            return
        elif isinstance(frame, LLMFullResponseEndFrame):
            if self.writing:
                self.start_reply()
                return
            await self.speak_up_to(len(self.text), direction)
        await self.push_frame(frame, direction)

    async def take(self, text: str, direction):
        if self.writing:
            self.on_written(text)
            return
        self.text += text
        spoken, written = split_reply(self.text)
        if written is None:
            await self.speak_up_to(sure_length(self.text), direction)
            return
        await self.speak_up_to(len(spoken), direction)
        self.writing = True
        await self.push_frame(LLMFullResponseEndFrame(), direction)
        self.on_written(written)

    async def speak_up_to(self, end: int, direction):
        """Without the signs for bold and code: the voice would read them."""
        text = self.text[self.passed_on:end].replace("*", "").replace("`", "")
        self.passed_on = max(self.passed_on, end)
        if text:
            await self.push_frame(LLMTextFrame(text), direction)
