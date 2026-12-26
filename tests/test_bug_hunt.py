"""The bugs found by the bug hunt of 2026-12-25, one test each, so none of them comes back."""
import asyncio
import json
import time
from datetime import datetime
from types import SimpleNamespace

import pytest
from pipecat.audio.vad.vad_analyzer import VADState
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    TranscriptionFrame,
)
from pipecat.processors.frame_processor import FrameDirection

from brain.confirm import ConfirmGate, is_no, is_yes, needs_no_answer
from brain.router import follow_ups
from core.approvals import PendingAction
from core.hub import MAX_SESSION_MESSAGES, Session
from core.nodes import NodeHub
from plugins.companion.devices import Devices
from plugins.timers.plugin import clock_time
from tests.test_duo import tasks_with
from tests.test_engine import engine  # noqa: F401
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_follow_up import make_gate
from tests.test_memories import memory  # noqa: F401
from tests.test_updates import finished, installed, updates  # noqa: F401
from tests.test_wake_word import FakeVad, frame
from voice.dictation import DictationSwitch

# Yes and no


@pytest.mark.parametrize("text", ["Okay, forget it.", "Yeah, forget it", "Sure, forget about it.", "Forget it!",
                                  "ok forget that"])
def test_forget_it_is_a_no_to_a_deletion(text):
    for question in ("Delete the email from Dana?", "Remove 3 files?", "Clear the to-do list?"):
        assert not is_yes(text, question) and is_no(text)


def test_forget_it_is_still_a_yes_when_asked_about_forgetting():
    assert is_yes("Yes, forget it", "Forget that you like tea?")
    assert is_yes("Yes, delete it", "Forget that you like tea?")
    assert is_yes("Yes, remove it", "Delete the email?")
    assert not is_no("Forget that I like tea")


def test_yes_send_it_counts_after_a_question_with_a_doubt():
    gate = ConfirmGate()
    gate.unsure = ["Dana"]
    question = gate.with_doubt("Send the email to Dana?")
    assert question.startswith("I'm not sure")
    assert is_yes("Yes, send it.", question) and not is_yes("Yes, delete it.", question)


def test_finished_sentences_are_answered():
    for text in ("Tell me about vitamin A.", "That's where I put it.", "Câte zile are un an", "What is plan A"):
        assert not needs_no_answer(text, jarvis_asked=False), text
    assert needs_no_answer("Open the", jarvis_asked=False)
    assert not needs_no_answer("Give me a word that rhymes with the", jarvis_asked=False, typed=True)
    assert needs_no_answer("Okay, thanks", jarvis_asked=False, typed=True)


def test_approvals_that_expire_together():
    gate, declined = ConfirmGate(), []

    async def run():
        return "ran"

    for number in range(3):
        gate.approvals.add(PendingAction(f"Send email {number}?", run, False, source="job", expires_in=0.01,
                                         declined=lambda number=number: declined.append(number)))
    time.sleep(0.05)
    assert gate.pending is None and gate.approvals.open == [] and sorted(declined) == [0, 1, 2]


# The talk key and dictation


async def nothing():
    pass


def with_gate(engine, opened=None):  # noqa: F811
    """The engine with a real gate, whose frames go through the real tags to the dictation switch."""
    engine.ducker = SimpleNamespace(enabled=False, follow=lambda status: None)
    gate = make_gate(opened if opened is not None else [])
    gate.broadcast_interruption = nothing
    typed, asked = [], []
    switch = DictationSwitch(typed.append)

    async def push_frame(pushed, direction=None):
        if isinstance(pushed, TranscriptionFrame):
            asked.append(pushed.text)

    switch.push_frame = push_frame
    engine.gate, engine.dictation = gate, switch

    async def words(text):
        """Speech recognition gives back the words of the oldest recording."""
        heard = TranscriptionFrame(text=text, user_id="", timestamp="")
        engine._on_heard(heard)
        await switch.process_frame(heard, FrameDirection.DOWNSTREAM)

    return gate, words, typed, asked


async def speak(gate):
    for _ in range(20):
        await gate.process_frame(frame(3000), None)


@pytest.mark.parametrize("dictated_first", [True, False])
def test_words_go_where_their_own_key_sent_them(engine, dictated_first):  # noqa: F811
    async def scenario():
        gate, words, typed, asked = with_gate(engine)
        await engine._press(dictate=dictated_first)
        await speak(gate)
        first = asyncio.ensure_future(engine._release())
        await asyncio.sleep(0.02)
        await engine._press(dictate=not dictated_first)  # before the first words are back
        await words("first")
        assert "idle" not in [e.get("value") for e in engine.events]
        await speak(gate)
        second = asyncio.ensure_future(engine._release())
        await asyncio.sleep(0.02)
        await words("second")
        await asyncio.gather(first, second)
        return typed, asked

    typed, asked = engine.run(scenario())
    assert (typed, asked) == ((["first"], ["second"]) if dictated_first else (["second"], ["first"]))
    engine._cancel_transcript_timeout()


def test_a_dictation_without_words_ends_quietly(engine):  # noqa: F811
    async def scenario():
        gate, _, typed, asked = with_gate(engine)
        await engine._press(dictate=True)
        await speak(gate)
        ending = asyncio.ensure_future(engine._release())
        await asyncio.sleep(0.02)
        engine._on_nothing_heard()
        await asyncio.wait_for(ending, 1)
        return typed, asked

    assert engine.run(scenario()) == ([], [])
    assert engine.events[-1] == {"type": "status", "value": "idle"}
    assert not [event for event in engine.events if event["type"] == "error"]


def test_a_tap_that_silences_jarvis_closes_the_microphone(engine):  # noqa: F811
    opened = []

    async def scenario():
        gate, *_ = with_gate(engine, opened)
        engine.barge_in = engine.follow_up = True
        engine._on_audio(BotStartedSpeakingFrame())
        assert gate.follow_up_until == float("inf")
        await engine._press()
        engine._on_audio(BotStoppedSpeakingFrame())  # Jarvis is quiet while the key is still down
        await gate.process_frame(frame(100), None)
        await engine._release()
        gate.vad = FakeVad([VADState.SPEAKING])
        await gate.process_frame(frame(5000), None)
        return gate

    gate = engine.run(scenario())
    assert opened == [] and not gate.held and gate.follow_up_until == 0


async def test_the_moment_before_the_key_is_kept_but_a_tap_stays_a_tap():
    gate = make_gate([])
    gate.broadcast_interruption = nothing
    await speak(gate)
    await gate.press()
    assert sum(len(chunk.audio) // 2 for chunk in gate.chunks) == 3200  # 0.2 s
    await gate.process_frame(frame(3000), None)
    await gate.process_frame(frame(3000), None)
    assert await gate.release() is False  # 0.16 s with the key down
    await gate.press()
    assert gate.chunks == []  # nothing from before the last press comes back


def test_two_phone_questions_are_asked_one_after_the_other(engine):  # noqa: F811
    asked = []

    async def scenario():
        engine.ducker = SimpleNamespace(enabled=False, follow=lambda status: None)
        engine.transcript_tap, engine.status = object(), "idle"

        async def send_text(text, how="typed", request=None):
            asked.append(text)
            engine.remote_turn = request

        engine._send_text = send_text
        for number, text in enumerate(["first", "second"]):
            await engine.manager.bus.publish("ask", {"text": text, "request_id": str(number), "channel": "telegram"})
        await asyncio.sleep(0.05)

    engine.run(scenario())
    assert asked == ["first"] and [one["text"] for one in engine.remote_queue] == ["second"]
    engine.transcript_tap = None


async def test_a_yes_click_while_the_voice_restarts_is_not_lost(engine):  # noqa: F811
    ran = []

    async def run():
        ran.append(1)
        return "Sent."

    action = PendingAction("Send the email?", run, True)
    engine.approvals.add(action)
    await engine._answer_approval(action.id, True)
    assert engine.approvals.open == [action] and ran == []
    assert "Press Yes again" in engine.events[-1]["message"]
    await engine._answer_approval(action.id, False)
    assert engine.approvals.open == [] and ran == []


def test_a_follow_up_with_a_backslash():
    assert follow_ups("Set a timer for 5 minutes", r"and another one for \d minutes") == [r"Set a timer for \d minutes"]
    assert follow_ups("What's the weather in Cluj?", r"and in Ia\si") == [r"What's the weather in Ia\si"]


# Memories


async def test_put_back_never_touches_a_newer_memory(memory):  # noqa: F811
    for fact in ("I live in Cluj", "my sister is Ana", "Ana is my sister's name"):
        memory.remember(fact)
    memory.merge([2, 3], "my sister is called Ana", time.time())
    assert memory.facts()[-1][0] == 4
    memory.forget(4)
    for fact in ("I like tea", "I like chess", "my exam is in June"):
        memory.remember(fact)
    assert memory.facts()[-1][0] == 4 and memory.tidied() == []  # the same number, another fact
    memory.put_back(4)
    assert memory.facts()[-1][2] == "my exam is in June" and len(memory.facts()) == 4


async def test_put_back_still_works_twice_in_a_row(memory):  # noqa: F811
    for fact in ("I like tea", "I like green tea"):
        memory.remember(fact)
    memory.merge([number for number, _, _ in memory.facts()], "I love green tea", time.time())
    memory.remember("tea is my favourite")
    memory.merge([number for number, _, _ in memory.facts()], "green tea is my favourite", time.time())
    memory.put_back(memory.facts()[-1][0])
    assert [text for _, _, text in memory.facts()] == ["I love green tea", "tea is my favourite"]
    memory.put_back(memory.facts()[0][0])
    assert {text for _, _, text in memory.facts()} == {"I like tea", "I like green tea", "tea is my favourite"}


async def test_a_start_keeps_the_lines_removed_in_the_file(memory):  # noqa: F811
    now = time.time()
    memory.remember("I like tea")
    for became in (0, 99):  # removed in About me.md; tidied into a fact that is gone
        memory.ctx.store.execute("INSERT INTO old_facts VALUES (50, ?, 'I like chess', ?, ?, NULL)", (now, became, now))
    await memory.teardown()
    await memory.setup()
    assert [row[0] for row in memory.ctx.store.execute("SELECT became FROM old_facts")] == [0]


async def test_a_memory_file_in_another_encoding_is_left_alone(memory, tmp_path):  # noqa: F811
    path = tmp_path / "vault" / "About me.md"
    path.parent.mkdir()
    path.write_text("- îmi place șah\n", encoding="utf-16")
    before = path.read_bytes()
    memory.ctx.settings.set("folder", str(path.parent))
    await memory.sync_folder()
    assert memory.folder_problem and path.read_bytes() == before


# Devices, the hub, jobs


async def test_a_late_goodbye_of_the_old_connection_keeps_the_laptop_online():
    hub, sent = NodeHub(), []

    async def old(message):
        pass

    async def new(message):
        sent.append(message)
        hub.handle_message("dev-1", {"type": "result", "id": message["id"], "ok": True, "result": "ok"})

    hub.register("dev-1", "Laptop", "laptop", ["lock"], old)
    hub.register("dev-1", "Laptop", "laptop", ["lock"], new)
    hub.unregister("dev-1", old)
    assert hub.find("laptop").online and (await hub.invoke("dev-1", "lock"))["ok"] and len(sent) == 1
    hub.unregister("dev-1", new)
    assert not hub.find("laptop").online


def test_a_long_talk_never_begins_with_a_tool_result():
    session = Session(key="phone:phone")
    session.messages = [{"role": "user", "content": "q"},
                        {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "x", "input": {}}]},
                        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]},
                        {"role": "assistant", "content": "a"}]
    for _ in range(MAX_SESSION_MESSAGES // 2 - 1):
        session.messages += [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}]
    session.trim()
    assert session.messages[0] == {"role": "user", "content": "q"} and len(session.messages) <= MAX_SESSION_MESSAGES


async def test_every_follow_up_gets_the_same_budget(jarvis, monkeypatch):  # noqa: F811
    plugin, _ = tasks_with(jarvis, monkeypatch, [])
    monkeypatch.setattr(plugin, "pump", lambda: None)
    db = plugin.ctx.store
    db.execute("INSERT INTO tasks (goal,status,result,started,finished,checkpoint,scope) "
               "VALUES ('Find a hotel','done','',1,2,'{\"spent\": 2.0}','{\"budget\": 2.0}')")
    budgets = []
    for spent in (4.0, 6.0, 8.0):
        assert not plugin.follow_up(1, "cheaper").is_error
        budgets.append(json.loads(db.execute("SELECT scope FROM tasks").fetchone()[0])["budget"])
        db.execute("UPDATE tasks SET status='done', finished=2, checkpoint=?", (json.dumps({"spent": spent}),))
    assert budgets == [4.0, 6.0, 8.0]


# Small ones


def test_an_alarm_at_twelve_is_the_next_twelve():
    assert clock_time("12", None, datetime(2026, 12, 25, 22, 0)) == datetime(2026, 12, 26, 0, 0)
    assert clock_time("12:30", None, datetime(2026, 12, 25, 9, 0)) == datetime(2026, 12, 25, 12, 30)
    assert clock_time("12", None, datetime(2026, 12, 25, 0, 30)) == datetime(2026, 12, 25, 12, 0)
    assert clock_time("7", None, datetime(2026, 12, 25, 13, 0)) == datetime(2026, 12, 25, 19, 0)


async def test_strange_letters_are_just_a_wrong_pin(jarvis, tmp_path):  # noqa: F811
    telegram = jarvis.manager.plugins["telegram"].plugin
    telegram.approval_pin = lambda: "1234"
    assert telegram.verify_pin("１２３４") == (False, "Wrong PIN (4 tries left).")
    devices = Devices(jarvis.manager.plugins["companion"].plugin.ctx.store)
    devices.new_code()
    assert devices.pair("ăăăăăă", "1234", "Phone") is None


async def test_two_update_requests_start_one_update(jarvis, updates, installed, monkeypatch):  # noqa: F811
    look = updates.look

    async def slow_look():
        await asyncio.sleep(0.05)
        return await look()

    monkeypatch.setattr(updates, "look", slow_look)
    answers = await asyncio.gather(updates.update(), updates.update())
    assert sorted(answer.startswith("Downloading") for answer in answers) == [False, True]
    assert "I'm already updating." in answers
    await finished(updates)
