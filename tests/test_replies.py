"""The two parts of a reply: what is said out loud, and what is only shown in the window."""
from types import SimpleNamespace

import pytest
from pipecat.frames.frames import (
    InterruptionFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMMessagesAppendFrame,
    LLMTextFrame,
    TranscriptionFrame,
)
from pipecat.processors.frame_processor import FrameDirection

from brain.confirm import ConfirmGate
from brain.pipeline import RouterProcessor, ends_with_question
from brain.router import Router
from core.replies import split_reply, spoken_part
from tests.test_brain import manager  # noqa: F401
from tests.test_engine import engine  # noqa: F401
from voice.engine import NOISE_CUT_ANSWER
from voice.written import WrittenPart

DOWN = FrameDirection.DOWNSTREAM


@pytest.mark.parametrize("text, spoken, written", [
    ("Go by train.\n---\n| a | b |", "Go by train.", "| a | b |"),
    ("Go by train.\n\n---\n\n## Why", "Go by train.\n", "\n## Why"),
    ("Here you go.\n1. Boil\n2. Pour", "Here you go.", "1. Boil\n2. Pour"),
    ("Sure.\n- one\n- two", "Sure.", "- one\n- two"),
    ("```python\nx = 1\n```", "", "```python\nx = 1\n```"),
    ("It's -3 degrees.\n-5 tomorrow.", "It's -3 degrees.\n-5 tomorrow.", None),
    ("Dinner is at 7.\nSee you - bye.", "Dinner is at 7.\nSee you - bye.", None),
])
def test_where_the_written_part_starts(text, spoken, written):
    assert split_reply(text) == (spoken, written)


async def run(text: str, size: int, stop_at: int | None = None):
    """What the voice and the window get when the text arrives in pieces of this size."""
    pushed, shown = [], []
    part = WrittenPart(shown.append)

    async def push_frame(frame, direction=DOWN):
        pushed.append(frame)

    part.push_frame = push_frame
    pieces = [text[i:i + size] for i in range(0, len(text), size)]
    for frame in [LLMFullResponseStartFrame(), *map(LLMTextFrame, pieces), LLMFullResponseEndFrame()]:
        await part.process_frame(frame, DOWN)
    said = "".join(frame.text for frame in pushed if isinstance(frame, LLMTextFrame))
    return said, "".join(shown), pushed, part


@pytest.mark.parametrize("size", [1, 2, 3, 5, 8, 1000])
async def test_the_voice_never_gets_the_written_part(size):
    said, shown, pushed, _ = await run("Take the **train**.\n\n---\n| a | b |\n|---|---|\n| 1 | 2 |\n", size)
    assert said.strip() == "Take the train."
    assert shown.lstrip("\n") == "| a | b |\n|---|---|\n| 1 | 2 |\n"
    ends = [i for i, frame in enumerate(pushed) if isinstance(frame, LLMFullResponseEndFrame)]
    assert ends == [len(pushed) - 1]


@pytest.mark.parametrize("size", [1, 4, 1000])
async def test_a_spoken_reply_loses_nothing(size):
    for text in ("It's seven.\nSee you at 8.", "12 minutes left.\n5", "-3 degrees.\n\nCold, huh?"):
        said, shown, pushed, _ = await run(text, size)
        assert (said, shown) == (text, "")
        assert isinstance(pushed[-1], LLMFullResponseEndFrame)


async def test_the_next_reply_is_spoken_again_after_an_interruption():
    *_, part = await run("Yes.\n---\nhalf", 1000)
    part.writing = True
    await part.process_frame(InterruptionFrame(), DOWN)
    assert not part.writing


async def test_claude_gets_the_written_part_back_before_the_next_question(manager):  # noqa: F811
    gate, pushed = ConfirmGate(), []
    processor = RouterProcessor(Router(manager, gate), gate, lambda text: None)

    async def push_frame(frame, direction=None):
        pushed.append(frame)

    processor.push_frame = push_frame
    processor.written = "| a | b |"
    for text in ("Explain the second one", "And why?"):
        await processor.process_frame(TranscriptionFrame(text=text, user_id="", timestamp=""), DOWN)
    added = [frame.messages for frame in pushed if isinstance(frame, LLMMessagesAppendFrame)]
    assert added == [[{"role": "assistant", "content": "---\n| a | b |"}]]


def test_a_question_asked_before_the_written_part_still_counts():
    said = {"role": "assistant", "content": "Want the train?"}
    assert ends_with_question([said, {"role": "assistant", "content": "---\n| a |\nDone."}])
    assert spoken_part("---\nonly shown").strip() == ""


def test_a_noise_while_writing_never_asks_claude_to_write_it_again(engine):  # noqa: F811
    """Phase 10 replaced the WRITE_AGAIN_NOTE request after a noise: a second model request
    could run a tool twice. The user is told; what was written goes back to Claude with the
    next question as before."""
    pushed = []

    async def push_frame(frame):
        pushed.append(frame)

    engine.brain = SimpleNamespace(router=SimpleNamespace(push_frame=push_frame, written=""))
    engine.dictation = SimpleNamespace(on=False)
    engine.claude_busy = True
    engine.reply_text, engine.words_spoken = "Go by train.\n---\n| a", 3
    engine._on_written("| a")
    assert engine.brain.router.written == "| a"
    engine._remember_cut_off()

    async def nothing_heard():
        engine._on_nothing_heard()

    engine.run(nothing_heard())
    engine.run(nothing_heard())
    assert pushed == []
    assert {"type": "error", "message": NOISE_CUT_ANSWER, "outcome": "incomplete"} in engine.events
    assert engine.brain.router.written == "| a"
