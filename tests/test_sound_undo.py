"""Repair phase 3: "undo that" puts back the exact sound from before (level, mute, device)."""
from types import SimpleNamespace

import pytest

from tests.test_approval_paths import talk  # noqa: F401
from tests.test_first_plugins import jarvis  # noqa: F401

RESTORE = "system__restore_sound"


class PretendDevice:
    """Speakers with an id, a level, a mute flag and a list of every write. fail: the writes
    that raise. stuck: the writes that Windows accepts but that do nothing."""

    def __init__(self, id="desk-1", name="Desk speakers", level=0.5, muted=0):
        self.id, self.FriendlyName, self.level, self.muted = id, name, level, muted
        self.calls, self.fail, self.stuck, self.unreadable = [], set(), set(), False
        self.EndpointVolume = self

    def read(self, value):
        if self.unreadable:
            raise OSError("the device is gone")
        return value

    def GetMasterVolumeLevelScalar(self):
        return self.read(self.level)

    def GetMute(self):
        return self.read(self.muted)

    def write(self, kind, value):
        self.calls.append((kind, value))
        if kind in self.fail:
            raise OSError("the device refused")
        return kind not in self.stuck

    def SetMasterVolumeLevelScalar(self, level, context):
        if self.write("level", level):
            self.level = level

    def SetMute(self, muted, context):
        if self.write("mute", muted):
            self.muted = muted

    @property
    def state(self):
        return self.level, self.muted


@pytest.fixture
def pc(jarvis, talk, monkeypatch):  # noqa: F811
    """The real router, gate and plugins with one pretend device, pc.device."""
    pc = SimpleNamespace(device=PretendDevice(), talk=talk, said=talk.said,
                         undo=jarvis.manager.plugins["undo"].plugin,
                         system=jarvis.manager.plugins["system"].plugin)

    def speakers():
        if pc.device is None:
            raise OSError("no speakers")
        return pc.device

    async def say(words):
        return await talk.handle(words, local=True)

    async def ask_undo():
        """Say it, and let Claude make the one call it is told to make."""
        assert await say("Undo that") is False
        told = await talk.call("undo__last", {})
        assert f"call {RESTORE} with {{}} now" in told
        return await talk.call(RESTORE, {})

    async def undo():
        pc.device.calls.clear()
        assert (await ask_undo()).startswith("Not run yet")
        assert pc.device.calls == []
        await say("yes")

    def result():
        """What Claude is told after the yes, to pass on to the user."""
        return talk.handle.__self__.pushed[-1].messages[0]["content"].split("Result: ")[1]

    monkeypatch.setattr("pycaw.pycaw.AudioUtilities.GetSpeakers", speakers)
    pc.result = result
    pc.say, pc.ask_undo, pc.undo_with_yes = say, ask_undo, undo
    return pc


def start(pc, level, muted):
    pc.device.level, pc.device.muted = level, muted


@pytest.mark.parametrize("level", [0.0, 0.35, 0.3527, 1.0])
@pytest.mark.parametrize("was", [0, 1])
@pytest.mark.parametrize("wanted", [0, 1])
async def test_mute_and_its_undo(pc, level, was, wanted):
    start(pc, level, was)
    await pc.say("Mute" if wanted else "Unmute")
    assert pc.device.state == (level, wanted) and pc.device.calls == [("mute", wanted)]
    if was == wanted:
        assert pc.undo.step is None
        return
    await pc.undo_with_yes()
    assert pc.device.state == (level, was)
    assert pc.device.calls == ([("mute", 1), ("level", level)] if was
                               else [("level", level), ("mute", 0)])


@pytest.mark.parametrize("level", [0.0, 0.35, 0.3527, 1.0])
@pytest.mark.parametrize("was", [0, 1])
@pytest.mark.parametrize("new", [0, 60])
async def test_volume_and_its_undo(pc, level, was, new):
    start(pc, level, was)
    await pc.say(f"Set the volume to {new}")
    assert pc.device.state == (new / 100, 0)
    assert pc.device.calls == [("mute", 0), ("level", new / 100)]
    if (level, was) == (new / 100, 0):
        assert pc.undo.step is None
        return
    await pc.undo_with_yes()
    assert pc.device.state == (level, was)
    assert pc.device.calls == ([("mute", 1), ("level", level)] if was
                               else [("level", level), ("mute", 0)])


async def test_a_change_that_changes_nothing_keeps_the_earlier_undo(pc):
    start(pc, 0.35, 0)
    await pc.say("Mute")
    await pc.say("Mute")
    await pc.undo_with_yes()
    assert pc.device.state == (0.35, 0)


async def test_the_question_names_the_old_sound_and_claude_cant_choose_another(pc):
    start(pc, 0.35, 1)
    await pc.say("Set the volume to 60")
    assert pc.talk.manager.tools()[RESTORE][1].input_schema["properties"] == {}
    await pc.talk.call(RESTORE, {"level": 100, "muted": False, "device": "other"})
    assert "35 percent, muted, on Desk speakers" in pc.said[-1]
    assert pc.talk.gate.pending.preview == "Now: 60 percent, sound on\nAfter: 35 percent, muted"
    await pc.say("yes")
    assert pc.device.state == (0.35, 1)


async def test_an_undo_works_once_and_offers_no_undo_of_itself(pc):
    start(pc, 0.35, 1)
    await pc.say("Set the volume to 60")
    await pc.undo_with_yes()
    pc.device.calls.clear()
    await pc.say("yes")
    await pc.say("Undo that")
    assert pc.said[-1] == "There is nothing to undo."
    assert (await pc.talk.call(RESTORE, {})).startswith("Error")
    assert (await pc.talk.manager.run_tool(RESTORE, {})).is_error
    assert pc.undo.step is None and pc.device.calls == []


async def test_a_no_changes_nothing(pc):
    await pc.say("Mute")
    pc.device.calls.clear()
    await pc.ask_undo()
    await pc.say("no")
    await pc.say("Undo that")
    assert pc.said[-1] == "There is nothing to undo."
    assert pc.device.calls == [] and pc.device.state == (0.5, 1)


async def test_it_is_forgotten_after_a_while(pc):
    await pc.say("Mute")
    pc.device.calls.clear()
    pc.undo.step_at -= 301
    pc.system.sound_undo = pc.system.sound_undo._replace(at=pc.system.sound_undo.at - 361)
    await pc.say("Undo that")
    assert pc.said[-1] == "There is nothing to undo."
    assert (await pc.talk.call(RESTORE, {})).startswith("Error")
    assert pc.device.calls == []


def same_name_other_device(pc):
    pc.device = PretendDevice(id="desk-2", level=pc.device.level, muted=pc.device.muted)


def gone(pc):
    pc.device = None


def moved(pc):
    pc.device.level = 0.61


def muted_elsewhere(pc):
    pc.device.muted = 1


STALE = [(same_name_other_device, "another device"), (gone, "can't reach the speakers"),
         (moved, "changed since then"), (muted_elsewhere, "changed since then")]


@pytest.mark.parametrize(("happens", "reason"), STALE)
async def test_a_stale_undo_is_refused_at_once_with_the_reason(pc, happens, reason):
    await pc.say("Set the volume to 60")
    pc.device.calls.clear()
    happens(pc)
    assert await pc.say("Undo that")
    assert reason in pc.said[-1]
    assert pc.device is None or pc.device.calls == []
    await pc.say("Undo that")
    assert pc.said[-1] == "There is nothing to undo."


@pytest.mark.parametrize(("happens", "reason"), STALE)
async def test_claude_hears_why_a_stale_undo_is_refused(pc, happens, reason):
    await pc.say("Set the volume to 60")
    happens(pc)
    assert reason in await pc.talk.call("undo__last", {})


@pytest.mark.parametrize(("happens", "reason"), STALE)
async def test_what_changes_before_the_yes_stops_it_with_the_reason(pc, happens, reason):
    await pc.say("Set the volume to 60")
    await pc.ask_undo()
    pc.device.calls.clear()
    happens(pc)
    await pc.say("yes")
    assert pc.result().startswith("Error") and reason in pc.result()
    assert pc.device is None or pc.device.calls == []


async def test_the_slider_makes_an_older_undo_stale(pc):
    await pc.say("Set the volume to 60")
    await pc.system.volume(20)
    await pc.say("Undo that")
    assert "changed since then" in pc.said[-1] and pc.device.level == 0.2


@pytest.mark.parametrize("how", ["fail", "stuck"])
async def test_a_half_done_change_says_so_and_can_be_undone(pc, how):
    start(pc, 0.35, 1)
    setattr(pc.device, how, {"level"})
    await pc.say("Set the volume to 60")
    assert pc.device.state == (0.35, 0)
    assert "Volume 60" not in pc.said[-1] and "35 percent, sound on" in pc.said[-1]
    setattr(pc.device, how, set())
    await pc.undo_with_yes()
    assert pc.device.state == (0.35, 1)


async def test_a_change_that_failed_completely_keeps_the_earlier_undo(pc):
    await pc.say("Set the volume to 60")
    pc.device.fail = {"mute", "level"}
    await pc.say("Set the volume to 80")
    assert "60 percent" in pc.said[-1] and "undo" not in pc.said[-1]
    pc.device.fail = set()
    await pc.undo_with_yes()
    assert pc.device.state == (0.5, 0)


@pytest.mark.parametrize("how", ["fail", "stuck"])
@pytest.mark.parametrize(("was", "second", "ends"), [(1, "level", (0.6, 1)), (0, "mute", (0.35, 1))])
async def test_an_undo_whose_second_write_fails_is_honest_and_final(pc, how, was, second, ends):
    start(pc, 0.35, was)
    if was:
        await pc.say("Set the volume to 60")
    else:
        await pc.say("Mute")
    setattr(pc.device, how, {second})
    await pc.undo_with_yes()
    assert pc.device.state == ends and [kind for kind, _ in pc.device.calls][-1] == second
    assert pc.result().startswith("Error")
    assert "couldn't put the sound back completely" in pc.result()
    assert f"It is at {round(ends[0] * 100)} percent, muted" in pc.result()
    await pc.say("Undo that")
    assert pc.said[-1] == "There is nothing to undo."


async def test_when_mute_cant_be_restored_the_level_is_left_alone(pc):
    start(pc, 1.0, 1)
    await pc.say("Set the volume to 20")
    pc.device.fail = {"mute"}
    await pc.undo_with_yes()
    assert pc.device.state == (0.2, 0) and pc.device.calls == [("mute", 1)]


async def test_a_change_that_cant_be_read_back_is_never_called_done(pc):
    write = pc.device.SetMasterVolumeLevelScalar

    def write_then_vanish(level, context):
        write(level, context)
        pc.device.unreadable = True

    pc.device.SetMasterVolumeLevelScalar = write_then_vanish
    await pc.say("Set the volume to 60")
    assert "couldn't check" in pc.said[-1] and pc.undo.step is None


async def test_claudes_change_is_undone_the_same_way(pc):
    start(pc, 0.35, 1)
    for name, args in (("system__set_volume", {"level": 60}), ("system__set_mute", {"muted": True})):
        before = pc.device.state
        await pc.talk.call(name, args)
        await pc.say("yes")
        assert pc.device.state != before
        await pc.undo_with_yes()
        assert pc.device.state == before
        start(pc, 0.35, 0)


async def test_a_failed_tool_is_journaled_as_failed(pc, jarvis):  # noqa: F811
    pc.device.fail = {"level"}
    await pc.talk.call("system__set_volume", {"level": 60})
    await pc.say("yes")
    row = jarvis.manager.db.execute("SELECT state FROM actions ORDER BY id DESC LIMIT 1").fetchone()
    assert row == ("failed",)
