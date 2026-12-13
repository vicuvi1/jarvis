"""Pressing the talk key (or saying the wake word) while Jarvis answers stops the answer.

The real pipeline from the gate to Claude runs here, with Claude replaced by a slow scripted
stream and no audio. That the speakers go quiet is Pipecat's part: its output transport
empties its audio queue on the same InterruptionFrame.
"""
import asyncio
import time
from types import SimpleNamespace

from pipecat.frames.frames import (
    InterruptionFrame,
    LLMFullResponseEndFrame,
    LLMTextFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    TranscriptionFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineWorker
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.workers.runner import WorkerRunner

from brain.pipeline import build_brain
from tests.test_brain import manager  # noqa: F401
from tests.test_wake_word import FakeTurnModel, hears, say_jarvis
from voice.engine import EventTap
from voice.push_to_talk import PushToTalkGate
from voice.wake_word import WakeWordGate

STORY = ["Once ", "upon ", "a ", "time ", "there ", "was ", "a ", "dragon ", "called ", "Bob."]


def event(kind, **fields):
    return SimpleNamespace(type=kind, **fields)


class SlowClaude:
    """Stands in for the Anthropic client: streams each scripted reply one word every 50 ms
    and remembers every request."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []
        self.words_sent = 0
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    async def create(self, **request):
        self.requests.append({**request, "messages": list(request["messages"])})
        return self.stream(self.replies.pop(0))

    async def stream(self, words):
        usage = SimpleNamespace(input_tokens=10, output_tokens=1, cache_read_input_tokens=0,
                                cache_creation_input_tokens=0, output_tokens_details=None)
        yield event("message_start", message=SimpleNamespace(usage=usage))
        yield event("content_block_start", content_block=SimpleNamespace(type="text"))
        for word in words:
            await asyncio.sleep(0.05)
            self.words_sent += 1
            yield event("content_block_delta", delta=SimpleNamespace(text=word))
        yield event("message_delta", delta=SimpleNamespace(stop_reason="end_turn"), usage=usage)


class Seen(FrameProcessor):
    """After Claude in the pipeline: remembers the reply text and the frames that matter."""

    def __init__(self):
        super().__init__()
        self.names = []
        self.text = ""

    async def process_frame(self, seen_frame, direction):
        await super().process_frame(seen_frame, direction)
        if isinstance(seen_frame, LLMTextFrame):
            self.text += seen_frame.text
        if isinstance(seen_frame, (InterruptionFrame, LLMFullResponseEndFrame)):
            self.names.append(type(seen_frame).__name__)
        await self.push_frame(seen_frame, direction)


class Talk:
    """The pipeline gate -> router -> Claude, running, with helpers to talk to it."""

    def __init__(self, plugin_manager, gate, replies):
        self.gate = gate
        self.claude = SlowClaude(replies)
        self.seen = Seen()
        self.tap = EventTap((), lambda seen_frame: None)
        self.brain = build_brain(plugin_manager, "test-key", lambda text: None)
        self.brain.llm._client = self.claude
        self.runner = WorkerRunner(handle_sigint=False)
        self.run_task = None

    async def __aenter__(self):
        pipeline = Pipeline([self.gate, self.tap, self.brain.router, self.brain.user_aggregator,
                             self.brain.llm, self.seen, self.brain.assistant_aggregator])
        await self.runner.add_workers(PipelineWorker(pipeline, cancel_on_idle_timeout=False))
        self.run_task = asyncio.create_task(self.runner.run())
        await asyncio.sleep(0.3)
        return self

    async def __aexit__(self, *error):
        await self.runner.cancel()
        await self.run_task

    async def ask(self, text):
        await self.gate.broadcast_interruption()
        await self.gate.push_frame(ProposedUserStartedSpeakingFrame())
        await self.gate.push_frame(
            TranscriptionFrame(text=text, user_id="", timestamp=str(time.time()), finalized=True))
        await self.gate.push_frame(ProposedUserStoppedSpeakingFrame())

    async def until(self, condition, timeout=5.0):
        deadline = time.monotonic() + timeout
        while not condition() and time.monotonic() < deadline:
            await asyncio.sleep(0.01)
        assert condition()

    def spoken_so_far(self) -> str:
        """Claude's last reply as the conversation remembers it."""
        messages = [m for m in self.brain.user_aggregator._context.get_messages()
                    if isinstance(m, dict) and m["role"] == "assistant"]
        return messages[-1]["content"] if messages else ""


async def test_pressing_the_key_stops_claude_mid_answer(manager):  # noqa: F811
    async with Talk(manager, PushToTalkGate(gain="off"), [STORY, ["Eight."]]) as talk:
        await talk.ask("Tell me a story.")
        await talk.until(lambda: talk.claude.words_sent >= 3)

        await talk.gate.press()
        await talk.until(lambda: "InterruptionFrame" in talk.seen.names[1:])
        words_when_stopped = talk.claude.words_sent
        await asyncio.sleep(0.3)

        assert talk.claude.words_sent == words_when_stopped < len(STORY)
        assert talk.seen.text.startswith("Once upon a ") and "Bob" not in talk.seen.text
        assert talk.spoken_so_far() == talk.seen.text.strip()


async def test_the_next_question_after_an_interruption_is_answered(manager):  # noqa: F811
    async with Talk(manager, PushToTalkGate(gain="off"), [STORY, ["Eight."]]) as talk:
        await talk.ask("Tell me a story.")
        await talk.until(lambda: talk.claude.words_sent >= 3)
        await talk.gate.press()
        await asyncio.sleep(0.1)
        await talk.gate.release()
        await talk.ask("How many legs does a spider have?")
        await talk.until(lambda: talk.seen.text.endswith("Eight."))
        await talk.until(lambda: talk.spoken_so_far() == "Eight.")

        second = talk.claude.requests[1]
        roles = [message["role"] for message in second["messages"]]
        assert roles == ["user", "assistant", "user"]
        assert "Bob" not in str(second["messages"][1])
        assert second["thinking"]["block_binding"] == {"prefix_mismatch_behavior": "drop_block"}


async def test_the_wake_word_stops_claude_mid_answer_too(manager):  # noqa: F811
    gate = WakeWordGate("off", hears("Jarvis"), FakeTurnModel(), lambda: None, lambda had: None)
    async with Talk(manager, gate, [STORY]) as talk:
        await talk.ask("Tell me a story.")
        await talk.until(lambda: talk.claude.words_sent >= 3)

        await say_jarvis(gate)
        await talk.until(lambda: "InterruptionFrame" in talk.seen.names[1:])
        words_when_stopped = talk.claude.words_sent
        await asyncio.sleep(0.3)

        assert gate.held and talk.claude.words_sent == words_when_stopped < len(STORY)
        await gate.end_wake_turn()
