# ruff: noqa: F811  (the imported fixtures are used as test arguments)
"""Guide mode (plugins/tasks/guide.py): Jarvis points and explains, the user clicks. On a pretend
screen with a pretend Claude: it never acts, it goes on when the user did something, and it stops."""
import asyncio
from types import SimpleNamespace

import pytest
from PIL import Image

from core import alerts
from core.plugin import ToolResult
from plugins.tasks import guide
from plugins.tasks.computer import Computer
from tests.test_first_plugins import claude_says, jarvis, text  # noqa: F401
from tests.test_live_mode import LiveDesktop, quick, reply, screen  # noqa: F401
from ui import live_overlay


class GuideDesktop(LiveDesktop):
    """What the user presses comes from a list: one entry per look at the keys."""

    def __init__(self, *presses):
        super().__init__()
        self.presses, self.colour = list(presses), "navy"

    def screenshot(self):
        return Image.new("RGB", (2732, 1536), self.colour)

    def pressed(self):
        return self.presses.pop(0) if self.presses else ""


def tool(name, call_id="g1", **args):
    return SimpleNamespace(type="tool_use", id=call_id, name=name, input=args)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(guide, "CHECK_EVERY_SECS", 0.001)
    monkeypatch.setattr(guide, "TYPING_PAUSE_SECS", 0.01)
    monkeypatch.setattr(guide, "PATIENCE_SECS", 0.3)


def guided(desktop, *replies):
    """A Guide with scripted replies, and what it sent, said and showed."""
    seen = SimpleNamespace(sent=[], said=[], shown=[])
    replies = list(replies)

    async def ask(messages):
        seen.sent.append([dict(message) for message in messages])
        return replies.pop(0)

    async def say(words):
        seen.said.append(words)

    async def show(kind, point, words):
        seen.shown.append((kind, point, words))

    return guide.Guide("turn on night light", Computer(desktop, None, None), ask, say, show), seen


async def test_it_shows_a_step_and_goes_on_after_the_users_click():
    desktop = GuideDesktop("", "", "click")
    current, seen = guided(
        desktop, reply(tool("show_step", say="Click Display.", coordinate=[200, 100])),
        reply(text("Night light is on."), stop="end_turn"))
    assert await current.run() == "Night light is on."
    assert seen.said == ["Click Display."]
    assert seen.shown == [("guide", (400, 200), "Click Display."), ("look", None, "")]
    answer = seen.sent[1][-1]["content"]
    assert [block["type"] for block in answer] == ["tool_result", "text", "image", "text"]
    assert answer[1]["text"] == "The user clicked."
    assert desktop.done == [] and desktop.mouse == (10, 10), "the guide never touches the mouse"


def test_claude_gets_no_way_to_act():
    assert [each["name"] for each in guide.TOOLS] == ["show_step", "not_yet"]


async def test_escape_ends_it_and_an_old_key_press_does_not():
    current, seen = guided(GuideDesktop("esc", "", "esc"),
                           reply(tool("show_step", say="Click Save.")))
    assert await current.run() == guide.STOPPED
    assert len(seen.sent) == 1


async def test_nobody_there_costs_nothing_more():
    current, seen = guided(GuideDesktop(), reply(tool("show_step", say="Click Save.")))
    assert await current.run() == guide.NOBODY and len(seen.sent) == 1


async def test_a_pause_after_typing_counts_only_when_the_screen_changed():
    desktop = GuideDesktop()
    current, _ = guided(desktop)
    before = await current.hands.glance()

    async def type_something():
        await asyncio.sleep(0.02)
        desktop.input_time += 1
        await asyncio.sleep(0.1)
        desktop.input_time += 1
        desktop.colour = "white"

    typing = asyncio.create_task(type_something())
    assert await current.wait_for_user(before) == "typing"
    assert typing.done(), "the first pause changed nothing on the screen"


async def test_not_yet_keeps_the_step_without_saying_it_again():
    current, seen = guided(
        GuideDesktop("", "click", "", "enter"),
        reply(tool("show_step", say="Click Save.", coordinate=[200, 100])), reply(tool("not_yet")),
        reply(text("Saved."), stop="end_turn"))
    assert await current.run() == "Saved."
    assert seen.said == ["Click Save."]
    assert [shown[0] for shown in seen.shown] == ["guide", "look", "guide", "look"]


async def test_a_place_outside_the_screen_is_never_shown():
    current, seen = guided(
        GuideDesktop(), reply(tool("show_step", say="Click.", coordinate=[9000, 1]),
                              tool("show_step", "g2", say="Then this.")),
        reply(text("I can't find it."), stop="end_turn"))
    assert await current.run() == "I can't find it."
    assert seen.said == seen.shown == []
    first, second = seen.sent[1][-1]["content"]
    assert first["is_error"] and "outside" in first["content"]
    assert second["content"] == guide.ONE_AT_A_TIME


@pytest.fixture
def pc(screen, monkeypatch):
    screen.desktop = GuideDesktop()
    screen.events = []
    monkeypatch.setattr("jarvis_plugin_tasks.WindowsDesktop", lambda: screen.desktop)

    async def collect(event):
        screen.events.append(event)

    screen.manager.bus.subscribe("live_indicator", collect)
    return screen


async def until(check):
    for _ in range(500):
        if check():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("it never happened")


def step(words="Click Save."):
    return claude_says(tool("show_step", say=words, coordinate=[200, 100]), stop_reason="tool_use")


async def test_next_step_by_voice_goes_on_without_a_click(pc):
    pc.replies = [step(), claude_says(text("That's it."))]
    info, intent, match = pc.manager.match("Show me on my screen how to save this")
    assert intent.risk == "safe" and match.groups["goal"] == "how to save this"
    assert await pc.manager.run_intent(info, intent, match) == "Sure, follow me."
    await until(lambda: "Click Save." in pc.announced)
    await pc.manager.run_intent(*pc.manager.match("next step"))
    await until(lambda: "That's it." in pc.announced)
    assert pc.room and pc.events[0]["kind"] == "start" and pc.events[-1]["kind"] == "end"
    assert pc.plugin.guide is None and pc.desktop.done == []
    assert pc.sent[0]["model"] == "claude-haiku-5-5"


async def test_stop_ends_the_guide_and_other_words_do_not(pc):
    pc.replies = [step()]
    await pc.manager.run_tool("tasks__guide", {"goal": "save"})
    running = pc.plugin.guiding
    await until(lambda: "Click Save." in pc.announced)
    await pc.manager.bus.publish("engine", {"type": "user", "text": "what does save do?"})
    assert not running.cancelling()
    await pc.manager.bus.publish("engine", {"type": "user", "text": "Stop."})
    await asyncio.wait([running])
    assert pc.events[-1]["kind"] == "end" and pc.plugin.guide is None
    assert (await pc.manager.run_intent(*pc.manager.match("stop guiding"))).startswith("I'm not")


async def test_it_does_not_start_from_the_phone_in_private_or_beside_live_mode(pc, monkeypatch):
    start = pc.plugin.start_guide
    monkeypatch.setattr(pc.plugin.ctx, "current_request", lambda: {"channel": "telegram"})
    assert (await start({"goal": "save"})).is_error
    monkeypatch.setattr(pc.plugin.ctx, "current_request", dict)
    monkeypatch.setattr(pc.plugin.ctx, "pause_reason", lambda: "This is a private chat.")
    assert (await start({"goal": "save"})).content == "This is a private chat."
    monkeypatch.setattr(pc.plugin.ctx, "pause_reason", lambda: "")
    pc.plugin.active[99] = SimpleNamespace(live=True, computer=SimpleNamespace(active=True))
    refused = await start({"goal": "save"})
    del pc.plugin.active[99]
    assert isinstance(refused, ToolResult) and refused.is_error and pc.sent == []


@pytest.mark.parametrize("sentence", ["show me how to cook pasta", "guide me through a meditation",
                                      "show me the weather on the screen"])
def test_other_requests_are_left_to_claude(pc, sentence):
    found = pc.manager.match(sentence)
    assert not found or found[1].handler.__name__ != "guide_request"


def test_steps_are_spoken_but_never_pop_up_or_reach_the_phone():
    words = alerts.Alert("Click Save.", "guide")
    assert alerts.allowed({"alerts_voice": "off"}, "alerts_voice", words)
    assert not alerts.allowed({}, "alerts_desktop", words)
    assert alerts.for_phone({}, words) is None


def test_the_card_grows_with_the_step_and_stays_small():
    short, long = live_overlay.card("Click Save."), live_overlay.card("word " * 200)
    assert short.width == long.width == 632, "600 and room for the shadow"
    assert short.height < long.height <= 78 + 26 * live_overlay.CARD_LINES
