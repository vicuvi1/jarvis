"""Phase 03: "undo that" after a volume or mute change puts back exactly how the speakers were
(level and mute, on the same device), once, after a yes, and refuses when the speakers changed
in between. Pretend speakers write down every call in order and can fail a chosen write."""
import json
import re
import time
from types import SimpleNamespace

import pytest

from brain.tool_bridge import make_handler
from tests.test_brain import FakeParams
from tests.test_first_plugins import confirm, jarvis, say  # noqa: F401


class Speakers:
    """One output device: exact level (0.0-1.0), mute flag and an ordered list of writes."""

    def __init__(self):
        self.level, self.muted, self.device = 0.5, 0, "speakers-1"
        self.calls: list[tuple] = []
        self.fail_on: str | None = None
        self.gone = False

    def GetMasterVolumeLevelScalar(self):
        return self.level

    def GetMute(self):
        return self.muted

    def SetMasterVolumeLevelScalar(self, level, context):
        if self.fail_on == "level":
            raise OSError("the driver refused")
        self.calls.append(("level", level))
        self.level = level

    def SetMute(self, muted, context):
        if self.fail_on == "mute":
            raise OSError("the driver refused")
        self.calls.append(("mute", muted))
        self.muted = muted

    def state(self) -> tuple[float, int]:
        return self.level, self.muted


@pytest.fixture
def speakers(jarvis, monkeypatch):  # noqa: F811
    fake = Speakers()

    def get_speakers():
        if fake.gone:
            raise OSError("no output device")
        return SimpleNamespace(id=fake.device, FriendlyName="Speakers", EndpointVolume=fake)

    monkeypatch.setattr("pycaw.pycaw.AudioUtilities.GetSpeakers", get_speakers)
    return fake


def system(jarvis):  # noqa: F811
    return jarvis.manager.plugins["system"].plugin


def undo_step(jarvis):  # noqa: F811
    return jarvis.manager.plugins["undo"].plugin.step


async def offered_call(jarvis) -> tuple[str, dict]:  # noqa: F811
    """The one call "undo that" tells Claude to make, as Claude would read it."""
    told = (await jarvis.manager.run_tool("undo__last", {})).content
    found = re.search(r"call (\w+) with (\{.*?\}) now", told)
    assert found, told
    return found.group(1), json.loads(found.group(2))


async def offered_number(jarvis) -> int:  # noqa: F811
    name, args = await offered_call(jarvis)
    assert name == "system__restore_speakers"
    return args["undo"]


async def ask(jarvis, name: str, args: dict) -> FakeParams:  # noqa: F811
    """Claude makes the call: the app asks out loud and waits."""
    tool = jarvis.manager.tools()[name][1]
    params = FakeParams(args)
    await make_handler(name, tool, jarvis.manager, jarvis.gate, lambda text: None)(params)
    return params


async def ask_to_restore(jarvis, number: int) -> FakeParams:  # noqa: F811
    return await ask(jarvis, "system__restore_speakers", {"undo": number})


async def undo_with_a_yes(jarvis) -> str:  # noqa: F811
    """"Undo that", Claude makes the call it is told to make, and the user says yes."""
    await ask(jarvis, *await offered_call(jarvis))
    return await jarvis.gate.take().run()


async def test_muted_and_muted_again_changes_nothing_and_keeps_the_older_undo(
        jarvis, speakers):  # noqa: F811
    speakers.level, speakers.muted = 0.35, 0
    await jarvis.manager.run_tool("system__set_volume", {"level": 60})
    await jarvis.manager.run_tool("system__set_mute", {"muted": True})
    speakers.calls.clear()
    kept = undo_step(jarvis)

    result = await jarvis.manager.run_tool("system__set_mute", {"muted": True})
    assert result.content == "The sound was already off. Nothing changed."
    assert speakers.calls == [] and undo_step(jarvis) is kept

    assert await undo_with_a_yes(jarvis) == "The speakers are back at 60 percent, sound on."
    assert speakers.calls == [("mute", 0)]
    assert speakers.state() == (0.6, 0)


async def test_muted_at_35_set_to_60_then_undo_is_muted_at_35_again(jarvis, speakers):  # noqa: F811
    speakers.level, speakers.muted = 0.35, 1
    assert (await jarvis.manager.run_tool("system__set_volume", {"level": 60})).content == (
        "Volume is now 60.")
    assert speakers.calls == [("level", 0.6), ("mute", 0)]
    speakers.calls.clear()
    assert await undo_with_a_yes(jarvis) == "The speakers are back at 35 percent, muted."
    assert speakers.calls == [("mute", 1), ("level", 0.35)]
    assert speakers.state() == (0.35, 1)


CHANGES = [("mute", True), ("mute", False), ("volume", 60)]


@pytest.mark.parametrize("level", [0, 35, 100])
@pytest.mark.parametrize("muted", [0, 1])
@pytest.mark.parametrize(("kind", "value"), CHANGES)
async def test_every_start_and_change_is_put_back_exactly_once(
        jarvis, speakers, level, muted, kind, value):  # noqa: F811
    speakers.level, speakers.muted = level / 100, muted
    if kind == "mute":
        result = await jarvis.manager.run_tool("system__set_mute", {"muted": value})
    else:
        result = await jarvis.manager.run_tool("system__set_volume", {"level": value})
    assert not result.is_error
    if not speakers.calls:
        assert "Nothing changed" in result.content and undo_step(jarvis) is None
        return
    changed = speakers.state()
    speakers.calls.clear()

    assert await undo_with_a_yes(jarvis) == (
        f"The speakers are back at {level} percent, " + ("muted." if muted else "sound on."))
    assert speakers.state() == (level / 100, muted)
    if muted and not changed[1]:
        assert speakers.calls[0] == ("mute", 1)
    if not muted and changed[1]:
        assert speakers.calls[-1] == ("mute", 0)
    assert len(speakers.calls) <= 2

    speakers.calls.clear()
    assert await say(jarvis, "Undo that") == "There is nothing to undo."
    params = await ask_to_restore(jarvis, system(jarvis).undo_number)
    assert "couldn't verify" in params.results[0][0] and jarvis.gate.pending is None
    assert speakers.calls == []


async def test_spoken_changes_are_put_back_too(jarvis, speakers):  # noqa: F811
    jarvis.manager.app_settings.set("confirm_simple", True)
    speakers.level, speakers.muted = 0.35, 1
    assert await say(jarvis, "Set the volume to 80") == (
        "Set the volume to 80 percent and turn the sound on? Say yes or no.")
    assert await confirm(jarvis) == "Volume 80."
    assert await say(jarvis, "Undo that") is None
    assert speakers.state() == (0.8, 0)
    assert await undo_with_a_yes(jarvis) == "The speakers are back at 35 percent, muted."
    assert speakers.state() == (0.35, 1)


async def test_the_exact_level_comes_back(jarvis, speakers):  # noqa: F811
    speakers.level = 0.357
    await jarvis.manager.run_tool("system__set_volume", {"level": 20})
    await undo_with_a_yes(jarvis)
    assert speakers.level == 0.357


async def test_the_question_names_the_state_and_a_no_changes_nothing(jarvis, speakers):  # noqa: F811
    said = []
    speakers.level, speakers.muted = 0.35, 1
    await jarvis.manager.run_tool("system__set_mute", {"muted": False})
    number = await offered_number(jarvis)
    tool = jarvis.manager.tools()["system__restore_speakers"][1]
    assert tool.risk == "confirm"
    await make_handler("system__restore_speakers", tool, jarvis.manager, jarvis.gate,
                       said.append)(FakeParams({"undo": number}))
    assert said == ["Put the speakers back to 35 percent and muted? Say yes or no."]
    assert jarvis.gate.pending.preview == (
        "Speakers: from 35 percent, sound on back to 35 percent, muted.")
    speakers.calls.clear()
    jarvis.gate.take(state="no")
    assert speakers.calls == []
    assert (await jarvis.manager.run_safe_tool("system__restore_speakers",
                                               {"undo": number})).is_error
    assert speakers.calls == []


async def test_other_speakers_are_never_set_back(jarvis, speakers):  # noqa: F811
    await jarvis.manager.run_tool("system__set_volume", {"level": 80})
    number = await offered_number(jarvis)
    speakers.calls.clear()
    speakers.device = "headphones-2"
    params = await ask_to_restore(jarvis, number)
    assert "couldn't verify" in params.results[0][0] and jarvis.gate.pending is None
    result = await jarvis.manager.run_tool("system__restore_speakers", {"undo": number})
    assert result.is_error and result.content.startswith("Other speakers are in use")
    assert speakers.calls == []


async def test_speakers_swapped_between_the_question_and_the_yes(jarvis, speakers):  # noqa: F811
    await jarvis.manager.run_tool("system__set_volume", {"level": 80})
    await ask_to_restore(jarvis, await offered_number(jarvis))
    speakers.calls.clear()
    speakers.device = "headphones-2"
    assert "changed" in await jarvis.gate.take().run()
    assert speakers.calls == [] and speakers.level == 0.8


async def test_vanished_speakers_are_said_and_nothing_is_written(jarvis, speakers):  # noqa: F811
    await jarvis.manager.run_tool("system__set_volume", {"level": 80})
    number = await offered_number(jarvis)
    speakers.calls.clear()
    speakers.gone = True
    result = await jarvis.manager.run_tool("system__restore_speakers", {"undo": number})
    assert result.is_error and result.content.startswith("I can't reach the speakers")
    assert speakers.calls == []


async def test_a_change_made_elsewhere_in_between_is_not_overwritten(jarvis, speakers):  # noqa: F811
    await jarvis.manager.run_tool("system__set_volume", {"level": 80})
    number = await offered_number(jarvis)
    await system(jarvis).volume(65)
    speakers.calls.clear()
    params = await ask_to_restore(jarvis, number)
    assert "couldn't verify" in params.results[0][0]
    result = await jarvis.manager.run_tool("system__restore_speakers", {"undo": number})
    assert result.content == ("The speakers were changed again since then (now 65 percent, "
                              "sound on), so I didn't put them back to 50 percent, sound on.")
    assert speakers.calls == [] and speakers.level == 0.65


async def test_drift_between_the_question_and_the_yes_is_refused(jarvis, speakers):  # noqa: F811
    await jarvis.manager.run_tool("system__set_mute", {"muted": True})
    await ask_to_restore(jarvis, await offered_number(jarvis))
    speakers.muted = 0
    speakers.calls.clear()
    assert "changed" in await jarvis.gate.take().run()
    assert speakers.calls == []


async def test_a_failed_second_write_is_said_as_it_is_and_not_repeated(jarvis, speakers):  # noqa: F811
    speakers.level, speakers.muted = 0.35, 1
    await jarvis.manager.run_tool("system__set_volume", {"level": 60})
    number = await offered_number(jarvis)
    speakers.calls.clear()
    speakers.fail_on = "level"
    result = await jarvis.manager.run_tool("system__restore_speakers", {"undo": number})
    assert result.is_error and result.content == (
        "I couldn't fully put the speakers back: they're at 60 percent, muted, not 35 percent, "
        "muted. You can ask me to set the volume or to mute.")
    assert speakers.calls == [("mute", 1)]

    speakers.fail_on = None
    again = await jarvis.manager.run_tool("system__restore_speakers", {"undo": number})
    assert again.is_error and again.content.startswith("There is no speaker change to put back")
    assert speakers.calls == [("mute", 1)]
    assert await say(jarvis, "Undo that") == "There is nothing to undo."


async def test_a_change_that_failed_halfway_says_so_and_undoes_what_happened(
        jarvis, speakers):  # noqa: F811
    speakers.level, speakers.muted = 0.35, 1
    speakers.fail_on = "mute"
    result = await jarvis.manager.run_tool("system__set_volume", {"level": 60})
    assert result.is_error and result.content == (
        "I couldn't finish changing the speakers. They're now at 60 percent, muted.")
    speakers.fail_on = None
    speakers.calls.clear()
    assert await undo_with_a_yes(jarvis) == "The speakers are back at 35 percent, muted."
    assert speakers.calls == [("level", 0.35)]


async def test_putting_back_is_not_offered_as_a_new_undo(jarvis, speakers):  # noqa: F811
    await jarvis.manager.run_tool("system__set_volume", {"level": 80})
    await undo_with_a_yes(jarvis)
    assert undo_step(jarvis) is None and system(jarvis).snapshot is None
    assert await say(jarvis, "Undo that") == "There is nothing to undo."


async def test_an_old_or_other_number_or_a_newer_action_puts_nothing_back(
        jarvis, speakers):  # noqa: F811
    await jarvis.manager.run_tool("system__set_volume", {"level": 80})
    number = system(jarvis).undo_number
    speakers.calls.clear()
    for wrong in (number + 1, number - 1, "1; mute", None):
        result = await jarvis.manager.run_tool("system__restore_speakers", {"undo": wrong})
        assert result.is_error
    assert speakers.calls == [] and system(jarvis).snapshot is not None

    system(jarvis).snapshot["at"] = time.monotonic() - 301
    result = await jarvis.manager.run_tool("system__restore_speakers", {"undo": number})
    assert result.is_error and speakers.calls == []

    await jarvis.manager.run_tool("system__set_volume", {"level": 40})
    number = system(jarvis).undo_number
    assert await say(jarvis, "Note: buy milk") == "Noted."
    assert system(jarvis).snapshot is None
    result = await jarvis.manager.run_tool("system__restore_speakers", {"undo": number})
    assert result.is_error and speakers.level == 0.4
