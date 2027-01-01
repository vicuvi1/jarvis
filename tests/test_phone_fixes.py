"""What the study of the phone part found (2026-12-25): the call socket's answers, a locked-out
phone, a laptop that connects again, the Telegram PIN, call plans and the headless hub."""
import asyncio
import functools
import json
import sys
import time
from types import SimpleNamespace

import pytest

from brain.calls import CALL_LANGUAGES, PlanError, make_plan
from core import llm
from core.hub import MAX_SESSION_MESSAGES, JarvisHub, Session
from core.loops import spawn
from core.nodes import NodeHub
from tests.test_calls import calls, planned  # noqa: F401
from tests.test_companion import companion, paired  # noqa: F401
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_telegram import keys, owner, telegram  # noqa: F401
from voice.speech import LANGUAGES


async def call_socket(companion, headers):  # noqa: F811
    ticket = (await (await companion.client.post("/api/call/ticket", headers=headers)).json())["ticket"]
    ws = await companion.client.ws_connect(f"/api/call/ws?ticket={ticket}&v=2")  # a page that knows the voice rules
    assert (await ws.receive_json())["state"] == "listening"
    return ws


async def texts_until(ws, kind) -> list[dict]:
    """The socket's text messages up to the first one of this kind."""
    seen = []
    while not seen or seen[-1].get("type") != kind:
        seen.append(await ws.receive_json(timeout=5))
    return seen


@pytest.fixture
async def on_a_call(companion, monkeypatch):  # noqa: F811
    """A paired phone with its call socket and event stream; questions wait in `asked`."""
    headers = await paired(companion, "1111")
    companion.asked = []

    async def on_ask(question):
        companion.asked.append(question)

    async def speak(text, language=""):
        return b""

    monkeypatch.setattr(companion, "speak", speak)
    companion.manager.bus.subscribe("ask", on_ask)
    companion.headers = headers
    companion.ws = await call_socket(companion, headers)
    companion.stream = companion.listen({"id": 1})
    yield companion
    await companion.ws.close()


def on_stream(companion) -> list[dict]:  # noqa: F811
    return [companion.stream.get_nowait() for _ in range(companion.stream.qsize())]


async def answer(companion, text):  # noqa: F811
    await companion.manager.bus.publish("reply", {"text": text, "channel": "phone",
                                                   "request_id": companion.asked[-1]["request_id"]})


async def test_a_call_answer_comes_once_with_its_id_told_before(on_a_call):
    await on_a_call.ws.send_json({"type": "text", "text": "what's next?"})
    before = await texts_until(on_a_call.ws, "asked")
    assert before[-1] == {"type": "asked", "request_id": on_a_call.asked[0]["request_id"]}
    await answer(on_a_call, "The dentist at ten.")
    reply = (await texts_until(on_a_call.ws, "reply_text"))[-1]
    assert reply == {"type": "reply_text", "request_id": before[-1]["request_id"], "text": "The dentist at ten."}
    await texts_until(on_a_call.ws, "audio_end")
    assert on_stream(on_a_call) == [], "the same answer on the event stream showed twice in the chat"


async def test_a_slow_call_answer_is_late_and_comes_on_the_stream(on_a_call, monkeypatch):
    monkeypatch.setattr(on_a_call, "ask_and_wait", functools.partial(on_a_call.ask_and_wait, timeout=0.2))
    await on_a_call.ws.send_json({"type": "text", "text": "plan my week"})
    seen = await texts_until(on_a_call.ws, "late")
    request_id = on_a_call.asked[0]["request_id"]
    assert seen[-1] == {"type": "late", "request_id": request_id}
    assert not [one for one in seen if one["type"] == "error"]
    assert (await on_a_call.ws.receive_json(timeout=5)) == {"type": "status", "state": "listening"}
    await answer(on_a_call, "Here is your week.")
    assert [(one["type"], one["request_id"], one["text"]) for one in on_stream(on_a_call)] == [
        ("reply", request_id, "Here is your week.")]


async def test_an_answer_after_a_dropped_call_socket_comes_on_the_stream(on_a_call):
    await on_a_call.ws.send_json({"type": "text", "text": "what's next?"})
    await texts_until(on_a_call.ws, "asked")
    await on_a_call.ws.close()
    await asyncio.sleep(0.2)
    await answer(on_a_call, "The dentist at ten.")
    assert [one["text"] for one in on_stream(on_a_call)] == ["The dentist at ten."]


async def test_a_locked_out_phone_loses_its_open_call(on_a_call):
    for _ in range(5):
        await on_a_call.client.post("/api/control/sleep", json={"pin": "0000"}, headers=on_a_call.headers)
    assert on_a_call.phones() == []
    await on_a_call.ws.send_json({"type": "text", "text": "what is the door code?"})
    closed = await on_a_call.ws.receive(timeout=5)
    assert closed.type.name in ("CLOSE", "CLOSING", "CLOSED")
    assert on_a_call.asked == []


async def test_a_laptop_that_connected_again_stays_online_when_the_old_line_closes(companion):  # noqa: F811
    headers = await paired(companion, "1111")
    hello = {"type": "hello", "name": "Laptop", "kind": "laptop", "capabilities": ["info"]}
    old = await companion.client.ws_connect("/api/node/ws", headers=headers)
    await old.send_json(hello)
    await old.receive_json()
    new = await companion.client.ws_connect("/api/node/ws", headers=headers)
    await new.send_json(hello)
    await new.receive_json()
    await old.close()
    await asyncio.sleep(0.3)
    assert [(node["name"], node["online"]) for node in companion.nodes_list()] == [("Laptop", True)]
    await new.close()
    await asyncio.sleep(0.3)
    assert [node["online"] for node in companion.nodes_list()] == [False]


def test_only_the_connection_a_node_has_now_takes_it_offline():
    hub = NodeHub()

    async def old(message):
        pass

    async def new(message):
        pass

    hub.register("dev-1", "Laptop", "laptop", [], old)
    hub.register("dev-1", "Laptop", "laptop", [], new)
    hub.unregister("dev-1", old)
    assert hub.list_nodes()[0].online
    hub.unregister("dev-1", new)
    assert not hub.list_nodes()[0].online


def from_me(update_id: int, text: str) -> dict:
    return {"update_id": update_id, "message": {"chat": {"id": 555, "type": "private"},
                                                "from": {"first_name": "Me"}, "text": text, "date": time.time()}}


async def test_the_owners_telegram_words_are_not_kept_and_old_ones_are_blanked(owner, jarvis):  # noqa: F811
    await jarvis.manager.update_setting("telegram", "approval_pin", "4821")
    owner.ctx.store.execute("INSERT INTO messages VALUES (5, 555, 'Me', '/approve ab12 4821', 1765540000, 0)")
    owner.ctx.store.execute("INSERT INTO messages VALUES (6, 111, 'Ana', 'see you at 4821', 1765540000, 0)")
    owner.updates.clear()
    owner.updates += [from_me(11, "/screen 4821"), from_me(12, "what's the weather?")]
    questions = await owner.fetch()
    assert questions == ["/screen 4821", "what's the weather?"], "Jarvis still gets them"
    assert owner.ctx.store.execute("SELECT text FROM messages WHERE update_id IN (11, 12)").fetchall() == [("",), ("",)]
    await owner.setup()
    owner.task.cancel()
    assert owner.ctx.store.execute("SELECT update_id, text FROM messages WHERE text LIKE '%4821%'").fetchall() == [
        (6, "see you at 4821")]


def test_a_call_plan_takes_only_a_language_the_call_can_speak():
    assert set(CALL_LANGUAGES) == set(LANGUAGES)
    draft = {"to": {"number": "+40 21 123 4567"}, "objective": "Ask when they open."}

    def language(given):
        return make_plan(draft | {"language": given}, user="Ana", max_minutes=5, may_commit_allowed=False)["language"]

    assert (language(None), language("en-US"), language("RO"), language(" ro-RO")) == ("en", "en", "ro", "ro")
    with pytest.raises(PlanError):
        language("klingon")


async def test_keeping_call_transcripts_zero_days_keeps_none(calls):  # noqa: F811
    calls.saved["keep_transcripts_days"] = 0
    calls.ctx.store.execute("INSERT INTO calls (id, plan, created, status) VALUES ('c1', '{}', 0, 'done')")
    columns = [row[1] for row in calls.ctx.store.execute("PRAGMA table_info(call_turns)")]
    values = [time.time() - 3600 if name == "at" else "c1" if name == "call_id" else "x" for name in columns]
    calls.ctx.store.execute(f"INSERT INTO call_turns ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
                            values)
    calls.forget_old()
    assert calls.ctx.store.execute("SELECT COUNT(*) FROM call_turns").fetchone()[0] == 0


async def test_a_phone_call_that_was_too_late_to_start_never_dials(calls, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sys.modules[type(calls).__module__], "DIAL_WAIT_SECS", 0.1)

    async def slow_voice(event):
        event["accepted"] = True

        async def later():
            await asyncio.sleep(0.4)
            event["ready"].set()
            while not event["session"].ended:
                await asyncio.sleep(0.02)
            event["done"].set_result(event["session"])

        spawn(later(), "slow voice")

    calls.manager.bus.subscribe("call_start", slow_voice)
    plan_id = await planned(calls)
    result = await calls.place_tool({"plan_id": plan_id})
    assert result.is_error and "didn't start in time" in result.content
    await asyncio.sleep(0.8)
    assert calls.dialled == [], "it said the call didn't start, and then rang them anyway"
    assert calls.session is None
    assert calls.ctx.store.execute("SELECT status FROM calls WHERE id=?", (plan_id,)).fetchone()[0] == "failed"


def said(text: str, tool: str = ""):
    calls_made = [SimpleNamespace(type="tool_use", id="t1", name=tool, input={"device": "AA:BB:CC:DD:EE:FF"})] if tool else []
    return SimpleNamespace(content=calls_made or [SimpleNamespace(type="text", text=text)], tool_calls=calls_made,
                           text=text, model="claude-haiku-5-5")


@pytest.fixture
async def hub(tmp_path, monkeypatch):
    hub = JarvisHub(db_path=tmp_path / "jarvis.db", data_dir=tmp_path / "plugins")
    await hub.start()
    hub.seen = []
    hub.answers = lambda messages: said("Fine.")

    async def complete(messages, **kwargs):
        hub.seen.append(json.loads(json.dumps(messages)))
        return hub.answers(messages)

    monkeypatch.setattr("core.hub.llm.complete", complete)
    yield hub
    await hub.stop()


def test_a_long_session_never_starts_with_a_tools_result():
    session = Session("phone:p1")
    for number in range(30):
        session.messages += [
            {"role": "user", "content": f"question {number}"},
            {"role": "assistant", "content": [{"type": "tool_use", "id": f"t{number}", "name": "clock__now", "input": {}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"t{number}", "content": "12:00"}]},
            {"role": "assistant", "content": [{"type": "tool_use", "id": f"u{number}", "name": "clock__now", "input": {}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"u{number}", "content": "12:00"}]},
            {"role": "assistant", "content": "Noon."}]
        session.trim()
        assert session.messages[0]["role"] == "user" and isinstance(session.messages[0]["content"], str)
        assert len(session.messages) <= MAX_SESSION_MESSAGES
    assert session.messages[-1]["content"] == "Noon." and len(session.messages) > MAX_SESSION_MESSAGES - 6


async def test_a_question_the_ai_could_not_take_leaves_the_session_as_it_was(hub):
    def offline(messages):
        raise llm.LLMUnavailable("offline", "no connection")

    hub.answers = offline
    reply = await hub.ask("Tell me a story", channel="phone", session_id="p1")
    assert reply.startswith("I couldn't reach the AI")
    assert hub.sessions.get("phone", "p1").messages == []
    hub.answers = lambda messages: said("Once upon a time.")
    assert await hub.ask("Tell me a story", channel="phone", session_id="p1") == "Once upon a time."
    assert [one["role"] for one in hub.seen[-1]] == ["user"]


async def test_the_hub_says_at_once_that_a_yes_needs_the_pc(hub):
    hub.answers = lambda messages: (said("That one needs you at the PC.") if isinstance(messages[-1]["content"], list)
                                    else said("", tool="devices__wake"))
    reply = await hub.ask("Please wake my pc", channel="phone", session_id="p1")
    assert reply == "That one needs you at the PC."
    assert "at the PC" in hub.seen[-1][-1]["content"][0]["content"]
    assert hub.manager.approvals.open_list() == []


async def test_each_question_in_the_hub_keeps_its_own_request(hub, monkeypatch):
    seen = {}
    plugin = hub.manager.plugins["clock"].plugin

    async def complete(messages, **kwargs):
        first_word = messages[-1]["content"].split()[0]
        await asyncio.sleep(0.05 if first_word == "phone" else 0.01)
        seen[first_word] = plugin.ctx.current_request()
        return said("Fine.")

    monkeypatch.setattr("core.hub.llm.complete", complete)
    await asyncio.gather(hub.ask("phone question", channel="phone", session_id="p1", request_id="one"),
                         hub.ask("telegram question", channel="telegram", session_id="t1", request_id="two"))
    assert seen == {"phone": {"request_id": "one", "channel": "phone"},
                    "telegram": {"request_id": "two", "channel": "telegram"}}
