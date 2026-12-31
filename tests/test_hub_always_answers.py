"""The hub without a window: a question from the phone always gets an answer, and one that broke
doesn't break the next ones."""
import threading
import time
from types import SimpleNamespace

from core.plugin import Tool, ToolResult
from tests.test_hub_devices import hub  # noqa: F401


def uses(tool: str):
    return SimpleNamespace(content=[SimpleNamespace(type="tool_use", id="1", name=tool, input={})],
                           stop_reason="tool_use", model="claude-haiku-5-5",
                           usage=SimpleNamespace(input_tokens=1, output_tokens=1))


async def test_a_question_that_breaks_is_answered_and_the_next_one_works(hub, monkeypatch):  # noqa: F811
    async def look(args):
        return ToolResult("fine")

    tool = Tool("look", "x", {"type": "object", "properties": {}}, look)
    monkeypatch.setattr(hub.manager, "tools", lambda: {"files__look": (SimpleNamespace(name="files"), tool)})
    monkeypatch.setattr("core.hub.include_in_voice", lambda *args: True)

    async def breaks(*args):
        raise RuntimeError("no such column")

    answer = hub.model.create

    async def call_first(**kwargs):
        return uses("files__look")

    monkeypatch.setattr(hub.client.beta.messages, "create", call_first)
    monkeypatch.setattr(hub.client.messages, "create", call_first, raising=False)
    monkeypatch.setattr(hub.manager, "run_tool", breaks)
    replies = []
    hub.manager.bus.subscribe("reply", replies.append)
    question = {"text": "Look at it", "request_id": "r1", "channel": "phone", "session_id": "1"}
    await hub._handle_ask_event(question)
    assert replies and replies[0]["request_id"] == "r1" and "went wrong" in replies[0]["text"]
    assert hub.sessions.get("phone", "1").messages == [], "no tool call without its result stays behind"

    monkeypatch.setattr(hub.client.beta.messages, "create", answer)
    monkeypatch.setattr(hub.client.messages, "create", answer, raising=False)
    await hub._handle_ask_event(question | {"request_id": "r2"})
    assert replies[1]["text"] == "Seen."


async def test_notes_that_take_long_dont_hold_up_the_answer(hub):  # noqa: F811
    go_on = threading.Event()
    slow = SimpleNamespace(recall=lambda text: go_on.wait(5) and "")
    context = hub.manager.prompt_context

    async def with_knowledge():
        """The knowledge plugin is there from here on: only its recall matters."""
        found = await context()
        hub.manager.plugins["knowledge"] = SimpleNamespace(plugin=slow, status="loaded", tools=[])
        return found

    hub.manager.prompt_context = with_knowledge
    try:
        started = time.monotonic()
        assert await hub.ask("What did we decide?", channel="phone", session_id="1") == "Seen."
        assert time.monotonic() - started < 2
    finally:
        go_on.set()
        hub.manager.plugins.pop("knowledge", None)
