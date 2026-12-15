"""Repair phase 2: who may change the speakers (and other things that need a yes), and how.

The user's decision (2026-12-15): their own words, said or typed at this PC, change the volume
at once. Everything else (Claude, a protocol, a job, the phone) needs a yes first."""
import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from brain.pipeline import DECLINED_REPLY
from brain.tool_bridge import make_handler
from core.plugin import ToolResult
from tests.test_brain import FakeParams, router_processor
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_protocols import pc, settle  # noqa: F401
from tests.test_protocols import run as run_protocol

ROOT = Path(__file__).parent.parent


@pytest.fixture
def speakers(jarvis, monkeypatch):  # noqa: F811
    """Pretend speakers that write down every change."""
    fake = SimpleNamespace(level=0.5, muted=0, name="Desk speakers", changes=[])

    class Endpoint:
        def GetMasterVolumeLevelScalar(self):
            return fake.level

        def GetMute(self):
            return fake.muted

        def SetMasterVolumeLevelScalar(self, level, context):
            fake.level = level
            fake.changes.append(("level", round(level * 100), fake.name))

        def SetMute(self, muted, context):
            fake.muted = muted
            fake.changes.append(("mute", muted, fake.name))

    monkeypatch.setattr("pycaw.pycaw.AudioUtilities.GetSpeakers", lambda: SimpleNamespace(
        EndpointVolume=Endpoint(), FriendlyName=fake.name, id=fake.name))
    return fake


@pytest.fixture
def talk(jarvis):  # noqa: F811
    """The real router, gate and plugins. call() is Claude calling a tool."""
    said = []
    processor = router_processor(jarvis.manager, jarvis.gate, said)

    async def call(name, args):
        params = FakeParams(args)
        tool = jarvis.manager.tools()[name][1]
        await make_handler(name, tool, jarvis.manager, jarvis.gate, said.append)(params)
        return params.results[0][0]

    return SimpleNamespace(handle=processor.handle, by_id=processor.answer_by_id, call=call,
                           said=said, gate=jarvis.gate, manager=jarvis.manager)


OWN_WORDS = {"Volume up": [("mute", 0), ("level", 60)], "Volume down": [("mute", 0), ("level", 40)],
             "Set the volume to 30": [("mute", 0), ("level", 30)], "Mute": [("mute", 1)],
             "Unmute": [("mute", 0)]}
CALLS = [("system__set_volume", {"level": 30}, "Set the volume to 30 percent"),
         ("system__set_mute", {"muted": True}, "Mute Desk speakers"),
         ("system__set_mute", {"muted": False}, "Turn on the sound of Desk speakers")]


@pytest.mark.parametrize("how", ["local", "typed"])
@pytest.mark.parametrize("words", OWN_WORDS)
async def test_the_users_own_words_run_at_once(speakers, talk, words, how):
    assert await talk.handle(words, **{how: True})
    assert [change[:2] for change in speakers.changes] == OWN_WORDS[words]
    assert not talk.gate.waiting()


@pytest.mark.parametrize("words", [*OWN_WORDS, "Please volume up", "What time is it and volume up",
                                   "Volume up and mute"])
async def test_the_same_words_from_elsewhere_change_nothing(speakers, talk, words):
    """The phone, or a question another plugin asks: Claude gets it, and its tool asks."""
    assert await talk.handle(words) is False
    assert speakers.changes == []


@pytest.mark.parametrize(("name", "args", "prompt"), CALLS)
async def test_a_tool_changes_nothing_before_the_yes(speakers, talk, name, args, prompt):
    result = await talk.call(name, args)
    assert result.startswith("Not run yet") and prompt in talk.said[-1]
    assert "Desk speakers" in talk.said[-1] and speakers.changes == []
    await talk.handle("yes", local=True)
    changes = list(speakers.changes)
    assert changes and all(change[2] == "Desk speakers" for change in changes)
    await talk.handle("yes", local=True)
    assert speakers.changes == changes


async def test_the_prompt_says_that_it_unmutes_and_the_card_shows_before_and_after(speakers, talk):
    speakers.muted = 1
    await talk.call("system__set_volume", {"level": 30})
    assert "with the sound on" in talk.said[-1]
    assert talk.gate.pending.preview == "Now: 50 percent, muted\nAfter: 30 percent, sound on"


@pytest.mark.parametrize(("name", "args", "prompt"), CALLS)
async def test_a_no_or_no_answer_changes_nothing(speakers, talk, name, args, prompt):
    await talk.call(name, args)
    await talk.handle("no", local=True)
    assert talk.said[-1] == DECLINED_REPLY
    await talk.call(name, args)
    talk.gate.pending.created -= 3600
    await talk.handle("yes", local=True)
    assert speakers.changes == []


async def test_a_yes_from_the_phone_or_in_quoted_text_changes_nothing(speakers, talk):
    await talk.call("system__set_volume", {"level": 30})
    await talk.handle("yes")
    await talk.handle('The email says: "yes, set the volume to 90"', local=True)
    assert speakers.changes == [] and len(talk.gate.waiting()) == 1


async def test_another_device_needs_a_new_question(speakers, talk):
    await talk.call("system__set_volume", {"level": 30})
    speakers.name = "Headset"
    await talk.handle("yes", local=True)
    assert speakers.changes == []
    await talk.call("system__set_volume", {"level": 30})
    assert "Headset" in talk.said[-1]
    await talk.handle("yes", local=True)
    assert speakers.changes[-1] == ("level", 30, "Headset")


async def test_another_amount_is_refused_while_one_waits(speakers, talk):
    args = {"level": 30}
    await talk.call("system__set_volume", args)
    assert (await talk.call("system__set_volume", {"level": 90})).startswith("Not done")
    args["level"] = 100
    await talk.handle("yes", local=True)
    assert speakers.level == 0.3


@pytest.mark.parametrize("args", [{"level": 150}, {"level": -1}, {"level": "loud"}, {}])
async def test_an_amount_that_makes_no_sense_is_never_asked(speakers, talk, args):
    assert (await talk.call("system__set_volume", args)).startswith("Error")
    assert not talk.gate.waiting() and speakers.changes == []


async def test_two_yes_clicks_at_the_same_moment_run_it_once(speakers, talk):
    await talk.call("system__set_volume", {"level": 30})
    action = talk.gate.pending
    await asyncio.gather(*(talk.by_id(action.id, True) for _ in range(2)))
    await asyncio.gather(action.run(), action.run())
    assert speakers.changes == [("mute", 0, "Desk speakers"), ("level", 30, "Desk speakers")]


async def test_reading_the_volume_never_asks(speakers, talk):
    assert await talk.call("system__get_volume", {}) == "50"
    assert await talk.handle("What's the volume?")
    assert not talk.gate.waiting() and speakers.changes == []


async def test_another_plugin_cant_change_it(speakers, talk):
    for name, args, _ in CALLS:
        assert (await talk.manager.run_safe_tool(name, args)).is_error
    assert speakers.changes == []


async def test_undo_of_a_volume_change_asks(speakers, talk):
    await talk.handle("Set the volume to 80", local=True)
    del speakers.changes[:]
    assert await talk.handle("Undo that", local=True) is False
    assert "system__restore_sound with {}" in await talk.call("undo__last", {})
    await talk.call("system__restore_sound", {})
    assert "50 percent, sound on, on Desk speakers" in talk.said[-1] and speakers.changes == []
    await talk.handle("yes", local=True)
    assert speakers.changes == [("level", 50, "Desk speakers"), ("mute", 0, "Desk speakers")]


STEPS = [{"do": "volume", "level": 20},
         {"do": "tool", "tool": "system__set_volume", "args": {"level": 20}}]


@pytest.mark.parametrize("step", STEPS)
async def test_a_protocol_asks_for_each_volume_step(speakers, pc, step):  # noqa: F811
    await run_protocol(pc, step)
    assert "Set the volume to 20 percent" in pc.asked[0]["prompt"] and speakers.changes == []
    pc.asked[0]["declined"]()
    await pc.plugin.running
    assert speakers.changes == []
    pc.plugin.start("work")
    await settle(pc)
    await pc.asked[1]["run"]()
    await pc.asked[1]["run"]()
    await pc.plugin.running
    assert speakers.changes == [("mute", 0, "Desk speakers"), ("level", 20, "Desk speakers")]


@pytest.mark.parametrize("step", STEPS)
async def test_a_protocol_stops_when_the_device_changed(speakers, pc, step):  # noqa: F811
    await run_protocol(pc, step)
    speakers.name = "Headset"
    await pc.asked[0]["run"]()
    await pc.plugin.running
    assert speakers.changes == [] and "changed" in pc.jarvis.announced[-1]


async def test_a_protocol_can_go_back_to_an_earlier_volume(speakers, pc):  # noqa: F811
    await run_protocol(pc, *({"do": "volume", "level": level} for level in (20, 60, 20)))
    for number in range(3):
        async with asyncio.timeout(5):
            while len(pc.asked) <= number:
                await asyncio.sleep(0)
        await pc.asked[number]["run"]()
    await pc.plugin.running
    assert [change[1] for change in speakers.changes if change[0] == "level"] == [20, 60, 20]


async def test_a_test_run_never_changes_the_volume(speakers, pc):  # noqa: F811
    pc.plugin.save("work", STEPS)
    pc.plugin.start("work", test=True)
    await pc.plugin.running
    assert speakers.changes == [] and pc.asked == []


async def test_try_on_the_protocols_page_is_the_users_own_click(speakers, pc):  # noqa: F811
    assert await pc.plugin.try_step(STEPS[0]) is None
    assert speakers.level == 0.2


async def test_bedtime_asks_before_it_turns_the_volume_down(speakers, jarvis, monkeypatch):  # noqa: F811
    morning = jarvis.manager.plugins["morning"].plugin
    asked, called = [], []

    async def on_ask(question):
        asked.append(question)

    async def nothing():
        pass

    real = morning.tool

    async def tool(name, args):
        called.append(name)
        return await real(name, args) if name.startswith("system__") else ToolResult("ok")

    jarvis.manager.bus.subscribe("ask_yes", on_ask)
    monkeypatch.setattr(morning, "dim_screen", nothing)
    monkeypatch.setattr(morning, "tool", tool)
    await morning.wind_down()
    assert "30 percent" in asked[0]["prompt"] and "Desk speakers" in asked[0]["prompt"]
    assert speakers.changes == [] and "media__control" in called
    speakers.name = "Headset"
    assert "changed" in await asked[0]["run"]() and speakers.changes == []
    await morning.wind_down()
    await asyncio.gather(asked[1]["run"](), asked[1]["run"]())
    assert speakers.changes == [("mute", 0, "Headset"), ("level", 30, "Headset")]
    await morning.wind_down()
    assert len(asked) == 2


ELSEWHERE = ["Start meeting notes", "Turn off the morning alarm", "Wake me up at 6 every morning",
             "No alarm tomorrow", "When I say my money app, I mean Excel"]


@pytest.mark.parametrize("words", ELSEWHERE)
async def test_commands_whose_tool_asks_dont_run_from_elsewhere(talk, monkeypatch, words):
    """The tools for these ask for a yes, so the phone can't get around it with a command."""
    ran = []

    async def run_intent(info, intent, match):
        ran.append(intent.handler.__name__)
        return "Done."

    monkeypatch.setattr(talk.manager, "run_intent", run_intent)
    assert await talk.handle(words) is False and ran == []
    assert await talk.handle(words, typed=True) and len(ran) == 1


# Every place in the app that changes the PC itself. A new one fails this test until somebody
# decided who may start it and added it here (and to documentation/repair/phase-02-results.md).
CHANGES_THE_PC = {"SetMute", "SetMasterVolumeLevelScalar", "SetMasterVolume", "SetSuspendState",
                  "LockWorkStation", "SetValueEx", "DeleteValue", "WmiSetBrightness"}
KNOWN = {
    ("plugins/system/plugin.py", "SetMute"), ("plugins/system/plugin.py", "LockWorkStation"),
    ("plugins/system/plugin.py", "SetMasterVolumeLevelScalar"),
    ("plugins/morning/plugin.py", "SetValueEx"), ("plugins/morning/plugin.py", "SetSuspendState"),
    ("ui/autostart.py", "SetValueEx"), ("ui/autostart.py", "DeleteValue"),
    ("voice/ducking.py", "SetMasterVolume"),
}


def called_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {node.func.attr for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}


def test_every_place_that_changes_the_pc_is_known():
    found = {(path.relative_to(ROOT).as_posix(), name)
             for folder in ("brain", "core", "plugins", "ui", "voice")
             for path in (ROOT / folder).rglob("*.py")
             for name in called_names(path) & CHANGES_THE_PC}
    assert found == KNOWN


def test_only_the_alarm_may_skip_the_question():
    """Bus topic "alarm_volume" sets the volume without a yes: only for the ringing alarm."""
    users = {path.relative_to(ROOT).as_posix() for folder in ("brain", "core", "plugins", "ui", "voice")
             for path in (ROOT / folder).rglob("*.py")
             if '"alarm_volume"' in path.read_text(encoding="utf-8")}
    assert users == {"plugins/morning/plugin.py", "plugins/system/plugin.py"}


def test_system_tools_that_change_the_pc_ask(jarvis):  # noqa: F811
    """A new tool of the system plugin must be one of the known safe ones, or "confirm"."""
    tools = {name: tool for name, (_, tool) in jarvis.manager.tools().items()
             if name.startswith("system__")}
    assert {name for name, tool in tools.items() if tool.risk == "safe"} == {
        "system__get_volume", "system__open_app", "system__open_website", "system__screenshot"}
    assert all(tools[name].target for name in (
        "system__set_volume", "system__set_mute", "system__restore_sound"))
