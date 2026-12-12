"""Staying quiet in an open conversation.

The microphone hears everything then, also what the user says to somebody else. Claude is told
to answer only "(silent)" to that (see VOICE_SYSTEM_PROMPT), and SilentReply takes this answer
out of the pipeline, so it is neither shown nor spoken.
"""
from collections.abc import Callable

from pipecat.frames.frames import LLMFullResponseEndFrame, LLMFullResponseStartFrame, LLMTextFrame
from pipecat.processors.frame_processor import FrameProcessor

SILENT = "(silent)"


class SilentReply(FrameProcessor):
    """Sits right after the LLM. The start of a reply is held back for as long as it could still
    become "(silent)": a word or less for every normal reply."""

    def __init__(self, on_silent: Callable[[], None]):
        super().__init__()
        self.on_silent = on_silent
        self.held: list[LLMTextFrame] = []
        self.deciding = False
        self.silent = False

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, LLMFullResponseStartFrame):
            self.held, self.deciding, self.silent = [], True, False
        elif isinstance(frame, LLMTextFrame) and self.silent:
            return
        elif isinstance(frame, LLMTextFrame) and self.deciding:
            self.held.append(frame)
            text = "".join(held.text for held in self.held).lstrip().lower()
            if text.startswith(SILENT):
                self.silent, self.deciding, self.held = True, False, []
            elif not SILENT.startswith(text):
                await self.let_go(direction)
            return
        elif isinstance(frame, LLMFullResponseEndFrame):
            await self.let_go(direction)
        await self.push_frame(frame, direction)
        if isinstance(frame, LLMFullResponseEndFrame) and self.silent:
            self.silent = False
            self.on_silent()

    async def let_go(self, direction):
        held, self.held, self.deciding = self.held, [], False
        for frame in held:
            await self.push_frame(frame, direction)
