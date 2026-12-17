# ruff: noqa: F811  (the imported fixtures are used as test arguments)
"""Live mode starts thinking before the user's sentence is over, and does nothing with it until
the whole sentence agrees. Pretend screen, Claude, microphone and speech recognition only."""
import asyncio
import time

import numpy as np
import pytest
from pipecat.frames.frames import InputAudioRawFrame

from plugins.tasks import live
from tests.test_first_plugins import claude_says, jarvis, text  # noqa: F401
from tests.test_live_mode import do, quick, screen  # noqa: F401
from tests.test_live_steering import said_to_claude, start, talk, thinks_until, until  # noqa: F401
from tests.test_whole_engine import whole_engine  # noqa: F401
from voice.push_to_talk import PushToTalkGate


@pytest.mark.parametrize("early, whole, added", [
    ("No, the blue one", "No, the blue one.", ""),
    ("No, the blue one.", "Jarvis, no, the blue one, please.", ""),
    ("Take the blue one.", "Take the blue one and make it size M.", "and make it size m"),
    ("Take the blue one", "Take the blue one, no wait, the green one", None),
    ("Take the blue one", "Take the blue one and don't add it yet", None),
    ("Take the blue one", "Take the blue one if it is cheaper", None),
    ("Take the blue one", "Take the blue one with stripes", None),
    ("Take the blue one", "Make the glue run", None),
    ("", "Take the blue one", None),
])
def test_what_the_rest_of_the_sentence_means_for_the_early_plan(early, whole, added):
    assert live.said_after(early, whole) == added


class Talking:
    """A sentence in two parts, the way the voice engine passes it on."""

    def __init__(self, screen, talk):
        self.bus, self.finish = screen.manager.bus, talk

    async def begin(self, words):
        await self.bus.publish("engine", {"type": "status", "value": "listening"})
        said = {"text": words, "wanted": False}
        await self.bus.publish("early_words", said)
        return said["wanted"]


BLUE = do("left_click", "c2", coordinate=[60, 60])
CLICKED_BLUE = ("click", 120, 120, "left", 1, ())


async def talking_early(screen, talk, *replies):
    """The job runs, Claude is slow with the old plan, and the user says "Take the blue one..."."""
    never = asyncio.Event()
    screen.replies = [thinks_until(never, do("left_click", coordinate=[50, 50])), *replies]
    job = await start(screen)
    await until(lambda: screen.sent)
    voice = Talking(screen, talk)
    assert await voice.begin("Take the blue one.")
    await until(lambda: len(screen.sent) == 2)
    return job, voice, never


async def test_claude_plans_during_the_sentence_and_acts_right_after_it(screen, talk):
    job, voice, _ = await talking_early(
        screen, talk, claude_says(BLUE, stop_reason="tool_use"), claude_says(text("Done.")))
    assert said_to_claude(screen.sent[1]), "it didn't wait for the answer to the old plan"
    await asyncio.sleep(0.1)
    assert screen.desktop.done == [], "nothing happens while the user talks"
    assert await voice.finish("Take the blue one, please.") == "Okay."
    await job.running
    assert screen.desktop.done == [CLICKED_BLUE] and len(screen.sent) == 3, "no extra call"


async def test_an_addition_comes_after_the_early_plan(screen, talk):
    job, voice, _ = await talking_early(
        screen, talk, claude_says(BLUE, stop_reason="tool_use"), claude_says(text("Done.")))
    await voice.finish("Take the blue one and make it size M.")
    await job.running
    assert screen.desktop.done == [CLICKED_BLUE]
    assert "<user_update>and make it size m</user_update>" in said_to_claude(screen.sent[2])[-1]


async def test_an_addition_is_not_lost_when_the_early_answer_was_the_last_one(screen, talk):
    job, voice, _ = await talking_early(screen, talk, claude_says(text("It is picked.")),
                                        claude_says(text("And size M.")))
    await voice.finish("Take the blue one and make it size M.")
    await job.running
    assert len(screen.sent) == 3 and "size m" in said_to_claude(screen.sent[2])[-1]


@pytest.mark.parametrize("whole", ["Take the blue one, no wait, the green one.",
                                   "Make the glue run."])
async def test_a_sentence_that_turns_around_throws_the_early_plan_away(screen, talk, whole):
    job, voice, _ = await talking_early(
        screen, talk, claude_says(BLUE, stop_reason="tool_use"), claude_says(text("Done.")))
    await asyncio.sleep(0.05)
    await voice.finish(whole)
    await job.running
    assert screen.desktop.done == [], "the blue one is never clicked"
    assert whole in said_to_claude(screen.sent[2])[-1]


async def test_words_that_were_for_somebody_else_change_nothing(screen, talk):
    job, voice, _ = await talking_early(
        screen, talk, claude_says(BLUE, stop_reason="tool_use"), claude_says(text("Done.")))
    await asyncio.sleep(0.05)
    await voice.bus.publish("engine", {"type": "status", "value": "idle"})
    await job.running
    assert screen.desktop.done == []
    assert any(block.get("text") == live.NEVER_MIND for message in screen.sent[2]["messages"]
               if message["role"] == "user" for block in message["content"])


async def test_stop_after_an_early_start_ends_the_job(screen, talk):
    job, voice, _ = await talking_early(screen, talk, claude_says(BLUE, stop_reason="tool_use"))
    await voice.finish("Stop.")
    await job.running
    assert screen.desktop.done == [] and screen.plugin.newest()["status"] == "cancelled"


async def test_an_answer_that_came_too_late_is_still_counted(screen, talk):
    logged, log = [], screen.plugin.ctx.log_usage
    screen.plugin.ctx.log_usage = lambda *args, **more: (logged.append(args), log(*args, **more))
    job, voice, never = await talking_early(screen, talk, claude_says(text("Done.")))
    await voice.finish("Take the blue one.")
    await job.running
    assert len(logged) == 1
    never.set()
    await until(lambda: len(logged) == 2)
    assert screen.desktop.done == []


async def test_what_is_not_planned_with_early(screen, talk):
    never = asyncio.Event()
    screen.replies = [thinks_until(never, text("Done."), stop_reason="end_turn")]
    voice = Talking(screen, talk)
    assert not await voice.begin("Take the blue one"), "no live mode: nobody listens along"
    job = await start(screen)
    await until(lambda: screen.sent)
    for words in ("", "No, the", "Take the blue and", "What time is it", "Stop what you're doing",
                  "Set a timer for ten"):
        assert await voice.begin(words) and not job.inbox, words
    await voice.bus.publish("engine", {"type": "status", "value": "idle"})
    never.set()
    await job.running
    assert len(screen.sent) == 1


async def test_on_my_screen_asks_at_once_without_claude(screen, talk):
    await talk("On my screen, open Notepad and write a shopping list.")
    assert screen.to_claude == []
    assert "open Notepad and write a shopping list" in screen.gate.pending.prompt
    assert not screen.plugin.active, "nothing starts without the yes"


@pytest.mark.parametrize("words", [
    "On my screen, open the file we talked about", "On my screen there is an error",
    "On my screen, what does this mean?", "On my screen, close it",
    "On my screen, open Notepad and set a timer"])
async def test_what_needs_the_conversation_still_goes_to_claude(screen, talk, words):
    await talk(words)
    assert screen.to_claude == [words] and not screen.gate.waiting()


def tone(secs, loud=8000):
    wave = loud * np.sin(np.arange(int(secs * 16000)) / 5)
    return InputAudioRawFrame(audio=wave.astype(np.int16).tobytes(), sample_rate=16000,
                              num_channels=1)


def test_the_gate_gives_the_words_so_far_once_per_pause():
    gate = PushToTalkGate()
    gate.chunks = [tone(1)]
    assert gate.at_pause(0, 350)[0] is None, "still talking"
    gate.chunks.append(tone(0.5, loud=0))
    samples, heard = gate.at_pause(0, 350)
    assert len(samples) == 24000 and 15000 < heard < 17000
    assert gate.at_pause(heard, 350)[0] is None, "nothing new since then"
    gate.chunks += [tone(1), tone(0.5, loud=0)]
    assert gate.at_pause(heard, 350)[0] is not None


@pytest.mark.parametrize("wanted", [True, False])
def test_the_engine_passes_the_words_on_before_the_key_is_released(whole_engine, wanted):
    engine, got, recognised = whole_engine.engine, [], []

    async def listens(said):
        said["wanted"] = wanted
        got.append(said["text"])

    def hear(samples):
        recognised.append(len(samples))
        return "Take the blue one."

    engine.manager.bus.subscribe("early_words", listens)
    engine.gate.hear = hear
    before = len(whole_engine.events)
    engine.run(engine._press())
    for frame in (tone(1), tone(0.5, loud=0)):
        engine.run(whole_engine.microphone.push_frame(frame))
    deadline = time.monotonic() + (5 if wanted else 0.5)
    while len(got) < 2 and time.monotonic() < deadline:
        time.sleep(0.02)
    assert engine.gate.held
    assert got == (["", "Take the blue one."] if wanted else [""])
    assert bool(recognised) == wanted
    assert not [e for e in whole_engine.events[before:] if e["type"] == "user"]
    engine.run(engine._release())
