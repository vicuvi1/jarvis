"""The action journal: an outward action runs at most once per key (roadmap phase 1, slice 4)."""
import asyncio

from core import actions as actions_module
from core.actions import STILL_GOING, Actions, action_key
from core.bus import EventBus
from core.db import connect
from core.plugin import Tool, ToolResult
from core.receipts import receipt


def journal(tmp_path, bus=None):
    return Actions(connect(tmp_path / "jarvis.db"), bus)


def sender(calls, delay=0.0, proof=True):
    async def send() -> ToolResult:
        calls.append("send")
        await asyncio.sleep(delay)
        return ToolResult("Sent to alex@x.com.",
                          receipt=receipt("email_sent", "m1", "Email to alex@x.com", proof))
    return send


def test_the_key_depends_on_everything_but_the_order_of_arguments():
    one = action_key("voice", "r1", "google__gmail_send", {"to": "a", "subject": "b"})
    assert one == action_key("voice", "r1", "google__gmail_send", {"subject": "b", "to": "a"})
    assert one != action_key("voice", "r2", "google__gmail_send", {"to": "a", "subject": "b"})
    assert one != action_key("job", "r1", "google__gmail_send", {"to": "a", "subject": "b"})


async def test_a_done_action_never_runs_again(tmp_path):
    book, calls = journal(tmp_path), []
    key = action_key("voice", "r1", "google__gmail_send", {"to": "alex@x.com"})
    first = await book.run_once(key, "google__gmail_send", {}, sender(calls))
    again = await book.run_once(key, "google__gmail_send", {}, sender(calls))
    assert calls == ["send"] and first.content == "Sent to alex@x.com."
    assert again.content == "Already done earlier: Email to alex@x.com." and again.receipt["id"] == "m1"


async def test_an_unknown_action_is_looked_up_never_repeated(tmp_path):
    book, calls, looked = journal(tmp_path), [], []
    key = action_key("job", "task-1", "google__gmail_send", {"to": "alex@x.com"})
    book.db.execute("INSERT INTO actions (key, tool, state) VALUES (?, 'google__gmail_send', "
                    "'running')", (key,))

    async def found(args):
        looked.append(args)
        return receipt("email_sent", "m9", "Email to alex@x.com", True)

    async def missing(args):
        return None

    unsure = await book.run_once(key, "google__gmail_send", {"to": "x"}, sender(calls), missing)
    assert unsure.is_error and unsure.transient and "not sure" in unsure.content
    assert book.state(key)[0] == "unknown"
    settled = await book.run_once(key, "google__gmail_send", {"to": "x"}, sender(calls), found)
    assert settled.content.startswith("Already done earlier") and calls == []
    assert book.state(key) == ("done", settled.receipt) and looked == [{"to": "x"}]


async def test_restart_marks_running_actions_unknown(tmp_path):
    book = journal(tmp_path)
    book.db.execute("INSERT INTO actions (key, tool, state) VALUES ('k', 't', 'running')")
    Actions(book.db)
    assert book.state("k")[0] == "unknown"


async def test_a_slow_send_is_never_called_a_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(actions_module, "WAIT_SECS", 0.01)
    bus, told = EventBus(), []

    async def hear(text):
        told.append(text)

    bus.subscribe("announce", hear)
    book, calls = journal(tmp_path, bus), []
    key = action_key("voice", "r1", "google__gmail_send", {})
    slow = await book.run_once(key, "google__gmail_send", {}, sender(calls, delay=0.05))
    assert slow.content == STILL_GOING and not slow.is_error and "try again" not in slow.content.lower()
    assert book.state(key)[0] == "unknown"
    await asyncio.sleep(0.1)
    assert book.state(key)[0] == "done" and told == ["That's confirmed: Email to alex@x.com."]


async def test_a_failed_action_may_be_tried_again(tmp_path):
    book, calls = journal(tmp_path), []

    async def broken() -> ToolResult:
        calls.append("try")
        return ToolResult("Gmail refused it.", is_error=True)

    key = action_key("voice", "r1", "google__gmail_send", {})
    await book.run_once(key, "google__gmail_send", {}, broken)
    assert book.state(key)[0] == "failed"
    await book.run_once(key, "google__gmail_send", {}, sender(calls))
    assert calls == ["try", "send"] and book.state(key)[0] == "done"


async def test_settle_never_runs_anything(tmp_path):
    book = journal(tmp_path)
    assert await book.settle("nothing", {}) is None
    book.db.execute("INSERT INTO actions (key, tool, state) VALUES ('k', 't', 'unknown')")

    async def found(args):
        return receipt("email_sent", "m1", "Email", True)

    assert (await book.settle("k", {}, found))["id"] == "m1"
    assert book.state("k")[0] == "done"


async def test_a_spoken_yes_twice_in_one_request_runs_once(tmp_path):
    from brain.confirm import ConfirmGate
    from brain.tool_bridge import make_handler
    from tests.test_brain import FakeParams

    ran = []

    class Source:
        db = connect(tmp_path / "jarvis.db")
        actions = Actions(db)

        async def run_tool(self, name, args):
            ran.append(args)
            return ToolResult("Sent.", receipt=receipt("email_sent", "m1", "Email to Ana", True))

    tool = Tool(name="send", description="", input_schema={}, handler=None, risk="confirm",
                confirm_prompt="Send it?")
    gate = ConfirmGate()
    gate.request_id = "r1"
    handler = make_handler("mail__send", tool, Source(), gate, [].append)
    for _ in range(2):
        await handler(FakeParams({"to": "ana"}))
        answer = await gate.take().run()
    assert ran == [{"to": "ana"}] and answer.startswith("Already done earlier: Email to Ana")


async def test_a_confirm_tool_is_never_cut_off_at_the_tool_timeout(tmp_path, monkeypatch):
    from core import plugin_manager

    monkeypatch.setattr(plugin_manager, "TOOL_TIMEOUT_SECS", 0.01)

    async def slow(args):
        await asyncio.sleep(0.05)
        return ToolResult("Sent.")

    manager = plugin_manager.PluginManager.__new__(plugin_manager.PluginManager)
    manager.db = connect(tmp_path / "jarvis.db")
    info = type("Info", (), {"name": "mail", "failures": 0})()
    sender = Tool(name="send", description="", input_schema={}, handler=slow, risk="confirm")
    reader = Tool(name="read", description="", input_schema={}, handler=slow)
    manager.tools = lambda: {"mail__send": (info, sender), "mail__read": (info, reader)}
    assert (await manager.run_tool("mail__send", {})).content == "Sent."
    assert (await manager.run_tool("mail__read", {})).is_error
