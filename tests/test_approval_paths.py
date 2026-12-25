"""Phase 02: every path that changes the speakers asks first, a yes runs exactly what was asked
and only once, and nothing else (a no, an expired question, a background question, a yes that
didn't come from the user at the PC) changes anything. Pretend speakers count every change."""
import asyncio
import re
from types import SimpleNamespace

import pytest

from brain.confirm import ConfirmGate
from brain.router import Router
from brain.tool_bridge import make_handler
from core.approvals import PendingAction
from plugins.tasks.plugin import question_for
from tests.test_brain import FakeParams, router_processor
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_protocols import pc, settle  # noqa: F401


class Speakers:
    """Pretend Windows speakers: every change is written down."""

    def __init__(self):
        self.level, self.muted, self.device, self.changes = 0.5, 0, "speakers-1", []

    def GetMasterVolumeLevelScalar(self):
        return self.level

    def SetMasterVolumeLevelScalar(self, level, context):
        self.changes.append(("level", round(level * 100)))
        self.level = level

    def SetMute(self, muted, context):
        self.changes.append(("mute", muted))
        self.muted = muted

    def GetMute(self):
        return self.muted


@pytest.fixture
def speakers(jarvis, monkeypatch):  # noqa: F811
    fake = Speakers()
    monkeypatch.setattr("pycaw.pycaw.AudioUtilities.GetSpeakers", lambda: SimpleNamespace(
        id=fake.device, FriendlyName="Speakers", EndpointVolume=fake))
    return fake


COMMANDS = [
    # said, muted before, question, (level, muted) after a yes
    ("Volume up", 0, "Set the volume to 60 percent? Say yes or no.", (60, 0)),
    ("Turn it down", 0, "Set the volume to 40 percent? Say yes or no.", (40, 0)),
    ("Set the volume to 30", 0, "Set the volume to 30 percent? Say yes or no.", (30, 0)),
    ("Set the volume to 30", 1, "Set the volume to 30 percent and turn the sound on? Say yes or no.",
     (30, 0)),
    ("Mute", 0, "Mute the speakers? Say yes or no.", (50, 1)),
    ("Unmute", 1, "Turn the sound back on? Say yes or no.", (50, 0)),
]


@pytest.mark.parametrize("ending", ["waiting", "no", "expired"])
@pytest.mark.parametrize(("said", "muted", "question", "after"), COMMANDS)
async def test_a_spoken_change_waits_and_a_no_or_silence_changes_nothing(
        jarvis, speakers, said, muted, question, after, ending):  # noqa: F811
    speakers.muted = muted
    reply = await jarvis.router.answer(said)
    assert reply.needs_confirmation and reply.text == question
    assert speakers.changes == []
    action = jarvis.gate.pending
    if ending == "no":
        assert jarvis.gate.take(action, "no")
    elif ending == "expired":
        jarvis.gate.approvals.expire(action.id)
    if ending != "waiting":
        assert jarvis.gate.pending is None and jarvis.gate.take(action) is None
    assert speakers.changes == []


@pytest.mark.parametrize(("said", "muted", "question", "after"), COMMANDS)
async def test_a_yes_makes_exactly_the_change_asked_about(
        jarvis, speakers, said, muted, question, after):  # noqa: F811
    speakers.muted = muted
    await jarvis.router.answer(said)
    action = jarvis.gate.take()
    assert action.source == "voice" and action.tool.startswith("system__apply_")
    assert action.target == "speakers-1"
    await action.run()
    assert (round(speakers.level * 100), speakers.muted) == after
    assert len(speakers.changes) in (1, 2)


async def test_nothing_to_change_is_said_without_a_question(jarvis, speakers):  # noqa: F811
    speakers.level = 0.3
    assert (await jarvis.router.answer("Set the volume to 30")).text == (
        "The volume is already 30 percent.")
    assert (await jarvis.router.answer("Unmute")).text == "The sound is already on."
    assert jarvis.gate.pending is None and speakers.changes == []


async def test_reading_the_volume_never_asks(jarvis, speakers):  # noqa: F811
    assert (await jarvis.router.answer("What's the volume?")).text == "The volume is 50 percent."
    assert (await jarvis.manager.run_tool("system__get_volume", {})).content == "50"
    assert jarvis.manager.tools()["system__get_volume"][1].risk == "safe"
    assert jarvis.gate.pending is None and speakers.changes == []


async def test_other_speakers_or_a_moved_level_need_a_new_question(jarvis, speakers):  # noqa: F811
    await jarvis.router.answer("Set the volume to 30")
    speakers.device = "headphones-2"
    assert "changed since I asked" in await jarvis.gate.take().run()
    assert speakers.changes == []

    speakers.device = "speakers-1"
    await jarvis.router.answer("Volume up")
    speakers.level = 0.7
    assert "changed since I asked" in await jarvis.gate.take().run()
    assert speakers.changes == []


async def test_two_presses_at_once_run_it_once(jarvis, speakers):  # noqa: F811
    said = []
    processor = router_processor(jarvis.manager, jarvis.gate, said)
    processor.router = jarvis.router
    await jarvis.router.answer("Set the volume to 30")
    approval = jarvis.gate.pending.id
    await asyncio.gather(processor.answer_by_id(approval, True),
                         processor.answer_by_id(approval, True, "phone"))
    assert [change for change in speakers.changes if change[0] == "level"] == [("level", 30)]
    await processor.answer_by_id(approval, True)
    assert len([change for change in speakers.changes if change[0] == "level"]) == 1


async def test_a_yes_that_is_not_the_user_at_the_pc_changes_nothing(jarvis, speakers):  # noqa: F811
    said = []
    processor = router_processor(jarvis.manager, jarvis.gate, said)
    processor.router = jarvis.router
    await jarvis.router.answer("Mute")
    assert await processor.handle("yes", local=True, can_approve=False)
    assert await processor.handle("yes", local=False)
    assert speakers.changes == [] and jarvis.gate.pending is not None
    assert await processor.handle("no", local=True)
    assert speakers.changes == [] and jarvis.gate.pending is None


async def test_a_late_yes_never_goes_to_a_background_question(jarvis, speakers):  # noqa: F811
    said, ran = [], []
    gate = ConfirmGate()
    processor = router_processor(jarvis.manager, gate, said)
    processor.router = Router(jarvis.manager, gate)
    await processor.router.answer("Set the volume to 30")
    gate.approvals.expire(gate.pending.id)

    async def send():
        ran.append("report")
        return "Sent."

    gate.ask(PendingAction(prompt="Send the weekly report?", run=send, from_tool=False,
                           source="job"))
    assert gate.pending is None
    assert await processor.handle("yes", local=True)
    assert ran == [] and speakers.changes == []
    assert said[-1] == "One thing is waiting: Send the weekly report."
    assert await processor.handle("yes to the weekly report", local=True)
    assert ran == ["report"]


async def test_a_spoken_question_comes_before_a_background_one(jarvis, speakers):  # noqa: F811
    gate = ConfirmGate()
    gate.ask(PendingAction(prompt="Send the weekly report?", run=None, from_tool=False,
                           source="job"))
    await Router(jarvis.manager, gate).answer("Mute")
    assert gate.pending.prompt.startswith("Mute the speakers?")


async def test_two_commands_in_a_sentence_never_change_the_volume_at_once(
        jarvis, speakers):  # noqa: F811
    assert await jarvis.router.answer("Next one and volume down.") is None
    assert await jarvis.router.answer("Pause and mute.") is None
    assert speakers.changes == [] and jarvis.gate.pending is None


@pytest.mark.parametrize(("tool", "args"), [
    ("system__set_volume", {"level": 30}), ("system__set_mute", {"muted": True})])
async def test_other_plugins_cant_change_the_speakers_without_a_yes(
        jarvis, speakers, tool, args):  # noqa: F811
    assert jarvis.manager.tools()[tool][1].risk == "confirm"
    assert (await jarvis.manager.run_safe_tool(tool, args)).is_error
    assert tool not in jarvis.manager.safe_tools()
    assert speakers.changes == []


async def test_claudes_volume_call_asks_and_checks_the_speakers_again(jarvis, speakers):  # noqa: F811
    said = []
    tool = jarvis.manager.tools()["system__set_volume"][1]
    handler = make_handler("system__set_volume", tool, jarvis.manager, jarvis.gate, said.append)
    speakers.muted = 1
    await handler(FakeParams({"level": 30}))
    assert said == ["Set the volume to 30 percent and turn the sound on? Say yes or no."]
    assert jarvis.gate.pending.preview == "Speakers: volume from 50 to 30 percent, sound on."
    assert speakers.changes == []
    speakers.device = "headphones-2"
    assert "changed" in await jarvis.gate.take().run()
    assert speakers.changes == []

    speakers.device, said[:] = "speakers-1", []
    await handler(FakeParams({"level": 30}))
    jarvis.gate.take(state="no")
    assert speakers.changes == []
    await handler(FakeParams({"level": 30}))
    assert "Volume is now 30." in await jarvis.gate.take().run()
    assert (round(speakers.level * 100), speakers.muted) == (30, 0)


async def test_a_mute_call_from_claude_waits_for_its_yes(jarvis, speakers):  # noqa: F811
    said = []
    tool = jarvis.manager.tools()["system__set_mute"][1]
    handler = make_handler("system__set_mute", tool, jarvis.manager, jarvis.gate, said.append)
    await handler(FakeParams({"muted": True}))
    assert said == ["Mute the speakers? Say yes or no."] and speakers.changes == []
    jarvis.gate.approvals.expire(jarvis.gate.pending.id)
    assert speakers.changes == [] and jarvis.gate.take() is None


def test_a_background_job_asks_the_same_question(jarvis):  # noqa: F811
    tool = jarvis.manager.tools()["system__set_volume"][1]
    assert question_for(tool, {"level": 30}).startswith("Set the volume to 30 percent")


async def test_a_protocol_volume_step_asks_and_checks_the_speakers(pc, speakers):  # noqa: F811
    pc.plugin.save("loud", [{"do": "volume", "level": 80}])
    pc.plugin.start("loud")
    await settle(pc)
    [question] = pc.asked
    assert "Set the volume to 80 percent?" in question["prompt"]
    assert question["source"] == "protocol" and speakers.changes == []
    question["declined"]()
    await pc.plugin.running
    assert speakers.changes == []

    pc.plugin.start("loud")
    await settle(pc)
    speakers.device = "headphones-2"
    await pc.asked[-1]["run"]()
    await pc.plugin.running
    assert speakers.changes == []

    speakers.device = "speakers-1"
    pc.plugin.start("loud")
    await settle(pc)
    await pc.asked[-1]["run"]()
    await pc.plugin.running
    assert round(speakers.level * 100) == 80


async def test_the_alarm_sets_the_volume_without_asking(jarvis, speakers):  # noqa: F811
    morning = jarvis.manager.plugins["morning"].plugin
    assert await morning.volume() == 50
    assert await morning.volume(70) == 70
    assert round(speakers.level * 100) == 70 and jarvis.gate.pending is None


async def test_testing_the_alarm_asks_before_the_pc_sleeps(jarvis):  # noqa: F811
    reply = await jarvis.router.answer("Test the alarm")
    assert reply.needs_confirmation and reply.text.startswith("Test the alarm?")
    jarvis.gate.take(state="no")
    assert jarvis.manager.plugins["morning"].plugin.going_to_sleep is None


# Every "safe" tool whose name says it changes something was looked at in phase 02 and stays
# safe for the reason given. A new one fails here until someone decides about it.
CHANGES = re.compile(r"(?:set|delete|send|remove|lock|shut|restart|reboot|install|uninstall|kill|"
                     r"close|pay|buy|post|move|rename|clear|forget|reset|sleep|mute|unmute|volume|"
                     r"turn|change|update|cancel|stop|play|put|replace|transfer|hang|tell|write|"
                     r"empty|format|disable|enable|wake|power)")
REVIEWED_SAFE = {
    "calls__hang_up": "ends a call the user already said yes to",
    "calls__tell": "passes the user's own words into that call",
    "calls__transfer": "hands that call to the user's own phone",
    "documents__suggest_change": "changes no file: the user clicks Keep or Undo on each change",
    "clipboard__put_back": "the user's own copied text, back on their clipboard",
    "coding__stop": "stops Jarvis's own coding job",
    "companion__send_to_phone": "only to the user's own paired phone",
    "lights__set": "a light at home; undone in a word (plugs and the rest ask)",
    "media__play_song": "plays music; pause is one word",
    "meetings__stop": "stops Jarvis's own meeting notes",
    "morning__sleep_log": "reads the sleep log",
    "prices__stop": "Jarvis stops looking at a shop's page",
    "selection__replace": "documented exception: once per read, same window, Ctrl+Z undoes it",
    "selection__undo_replace": "documented exception: Ctrl+Z of that paste",
    "tasks__cancel": "stops Jarvis's own background job",
    "tasks__change": "adds the user's words to Jarvis's own job",
    "telegram__send_file_to_me": "only to the user's own Telegram chat, non-hidden Documents/Downloads/Desktop only",
    "timers__set_alarm": "Jarvis's own alarm list",
    "timers__set_reminder": "Jarvis's own reminder list",
    "timers__set_timer": "Jarvis's own timer list",
    "weather__set_city": "Jarvis's own setting",
}
SYSTEM = {
    ("tool", "get_volume"): "safe", ("tool", "set_volume"): "confirm",
    ("tool", "set_mute"): "confirm", ("tool", "restore_speakers"): "confirm",
    ("tool", "open_app"): "safe",
    ("tool", "remember_name"): "confirm", ("tool", "close_app"): "confirm",
    ("tool", "open_website"): "safe", ("tool", "screenshot"): "safe",
    ("tool", "lock_pc"): "confirm",
    ("intent", "apply_volume"): "confirm", ("intent", "apply_mute"): "confirm",
    ("intent", "say_volume"): "safe", ("intent", "screenshot"): "safe",
    ("intent", "lock"): "confirm", ("intent", "quit_jarvis"): "confirm",
    ("intent", "close_intent"): "confirm", ("intent", "open_intent"): "safe",
    ("intent", "teach_intent"): "safe",
}


def test_every_safe_tool_that_changes_something_was_reviewed(jarvis):  # noqa: F811
    unreviewed = sorted(name for name, (_, tool) in jarvis.manager.tools().items()
                        if tool.risk == "safe" and CHANGES.match(tool.name)
                        and name not in REVIEWED_SAFE)
    assert unreviewed == []


def test_the_system_plugins_declarations_are_the_reviewed_ones(jarvis):  # noqa: F811
    info = jarvis.manager.plugins["system"]
    found = {("tool", tool.name): tool.risk for tool in info.tools}
    found |= {("intent", intent.handler.__name__): intent.risk for intent in info.intents}
    assert found == SYSTEM


def test_only_the_alarm_publishes_alarm_volume():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    publishers = sorted(path.relative_to(root).as_posix() for folder in ("brain", "core", "plugins",
                                                                  "voice", "ui")
                        for path in (root / folder).rglob("*.py")
                        if '"alarm_volume"' in path.read_text(encoding="utf-8")
                        and "publish(\"alarm_volume\"" in path.read_text(encoding="utf-8"))
    assert publishers == ["plugins/morning/plugin.py"]


def test_a_romanian_command_that_changed_nothing_doesnt_say_it_did():
    from brain.romanian import reply_for
    assert reply_for("Am oprit sunetul.", "The sound is already off.") == "The sound is already off."
    assert reply_for("Am oprit sunetul.", "Muted.") == "Am oprit sunetul."
