"""Background jobs: page reads that fail for a moment, going on after a restart, the budget of a follow-up, the
hands while a job waits for a yes, protocols that start when a job is done, and typed line breaks."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from core import resources
from core.plugin import ToolResult
from plugins.tasks import plugin as tasks
from plugins.tasks.computer import typed_lines
from tests.test_first_plugins import claude_says, jarvis, tasks_with, text, tool_call  # noqa: F401


async def test_a_page_that_does_not_open_does_not_end_the_job(jarvis, monkeypatch):  # noqa: F811
    plugin, sent = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("hidden_browser__open", {"url": "https://example.com"}), stop_reason="tool_use"),
        claude_says(text("Here is what I found."))])

    tried = []

    async def no_network(args):
        tried.append(args)
        raise TimeoutError  # a slow page or a lost connection
    for tool in jarvis.manager.plugins["hidden_browser"].tools:
        if tool.name == "open":
            monkeypatch.setattr(tool, "handler", no_network)
    await plugin.start({"goal": "Compare three laptops"})
    await plugin.latest.running
    job = plugin.newest()
    assert len(tried) == 3 and len(sent) == 2, "tried again, then Claude goes on without that page"
    assert job["status"] == "done" and "what I found" in job["result"], "one page that didn't open costs the job nothing"


async def test_each_follow_up_may_spend_what_the_user_allowed(jarvis, monkeypatch):  # noqa: F811
    plugin, _ = tasks_with(jarvis, monkeypatch, [claude_says(text("One.")), claude_says(text("Two.")),
                                                 claude_says(text("Three."))])
    await plugin.start({"goal": "Research", "budget": 1.0})
    await plugin.latest.running
    number = plugin.latest.task_id
    db = plugin.ctx.store
    budgets = []
    for spent in (0.9, 1.8):  # each round spent 0.90 of the 1.00 allowed
        saved = json.loads(db.execute("SELECT checkpoint FROM tasks WHERE id=?", (number,)).fetchone()[0])
        db.execute("UPDATE tasks SET checkpoint=? WHERE id=?", (json.dumps(saved | {"spent": spent}), number))
        while number in plugin.active:
            await asyncio.sleep(0.01)
        plugin.follow_up(number, "one more thing")
        scope = json.loads(db.execute("SELECT scope FROM tasks WHERE id=?", (number,)).fetchone()[0])
        budgets.append(round(scope["budget"] - spent, 2))
        await plugin.latest.running
    assert budgets == [1.0, 1.0], "what the user allowed, for each round"


async def test_the_hands_are_free_while_a_job_waits_for_a_yes(jarvis, monkeypatch):  # noqa: F811
    from plugins.tasks import computer
    from tests.test_computer_use import FakeDesktop

    monkeypatch.setattr(computer, "STILL_SECS", 0.05)
    monkeypatch.setattr(computer, "SETTLE_SECS", 0)
    click = SimpleNamespace(type="tool_use", toolset_name="computer", id="s1", name="left_click",
                            input={"coordinate": [200, 200]})
    plugin, _ = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("use_computer", {"reason": "send it"}, "u1"), stop_reason="tool_use"),
        claude_says(click, stop_reason="tool_use"), claude_says(text("Done."))])
    desktop = FakeDesktop()
    desktop.names[(400, 400)] = "Send"
    monkeypatch.setattr("jarvis_plugin_tasks.WindowsDesktop", lambda: desktop)
    asked = []

    async def ask_yes(question):
        asked.append(question)
        if len(asked) == 1:
            await question["run"]()  # yes to use_computer; the question about "Send" stays open

    jarvis.manager.bus.subscribe("ask_yes", ask_yes)
    await jarvis.manager.run_tool("tasks__start", {"goal": "Send the form"})
    for _ in range(300):
        if len(asked) == 2:
            break
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.2)
    assert len(asked) == 2 and plugin.latest.progress.status == "needs_you"
    assert not resources.busy("hands"), "a protocol may click meanwhile"
    async with resources.hold("hands", "a protocol"):
        asked[-1]["declined"]()
        await asyncio.sleep(0.05)
        assert resources.holder("hands") == "a protocol" and not plugin.latest.running.done()
    await plugin.latest.running
    assert not resources.busy("hands")


async def test_marking_an_old_job_done_starts_no_protocol(jarvis, monkeypatch):  # noqa: F811
    plugin, _ = tasks_with(jarvis, monkeypatch, [claude_says(text("Hotels found.")), claude_says(text("Laptops compared."))])
    protocols = jarvis.manager.plugins["protocols"].plugin
    protocols.save("job bell", [{"do": "say", "text": "A job is done."}],
                   extra={"triggers": [{"kind": "event", "source": "job", "match": {"status": "done"}}]})
    started = []
    monkeypatch.setattr(protocols, "start", lambda name, trigger="voice", **more: started.append(more["values"]["event_goal"]))
    await plugin.start({"goal": "Find a hotel"})
    await plugin.latest.running
    await plugin.start({"goal": "Compare laptops"})   # ends within 10 minutes of the first: no run for it
    await plugin.latest.running
    await asyncio.sleep(0.05)
    before = list(started)
    protocols.ctx.store.execute("UPDATE protocol_event_runs SET at = at - 3600")  # an hour passes
    await plugin.mark_done({"job": "task-2"})          # an hour later: "the laptop one is fine"
    assert before == started == ["Find a hotel"], "marking it done is not a job that ended now"


async def test_a_job_that_only_read_a_page_is_not_resumed(jarvis, monkeypatch):  # noqa: F811
    monkeypatch.setattr("jarvis_plugin_tasks.RESUME_AFTER_SECS", 0)
    gate = asyncio.Event()

    async def page(args):
        return ToolResult("Laptop A costs 900 euros.", untrusted=True)
    for tool in jarvis.manager.plugins["hidden_browser"].tools:
        if tool.name == "open":
            monkeypatch.setattr(tool, "handler", page)
    plugin, sent = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("hidden_browser__open", {"url": "https://example.com"}), stop_reason="tool_use")])

    async def create(**request):  # Jarvis is closed (an update) while Claude thinks about step 2
        if len(sent) == 0:
            sent.append(request)
            return claude_says(tool_call("hidden_browser__open", {"url": "https://example.com"}), stop_reason="tool_use")
        await gate.wait()
    plugin.client.beta.messages.create = create
    await plugin.start({"goal": "Compare three laptops"})
    for _ in range(200):
        if plugin.latest.journal and plugin.latest.journal[-1]["state"] == "ok":
            break
        await asyncio.sleep(0.01)
    await plugin.teardown()
    await plugin.setup()
    plugin, sent = tasks_with(jarvis, monkeypatch, [claude_says(text("A is cheapest."))])
    await plugin.latest.running
    job = plugin.newest()
    assert job["status"] == "done" and len(sent) == 1 and "A is cheapest" in job["result"]


def test_every_tool_that_only_reads_exists_and_never_asks(jarvis):  # noqa: F811
    tools = jarvis.manager.tools()
    listed = tasks.READS | tasks.CHANGES_NOTHING
    assert not {name for name in listed if name not in tools or tools[name][1].risk != "safe"}


def test_the_same_click_on_another_page_is_not_a_repeated_action():
    assert "hidden_browser__click" in tasks.CHANGES_NOTHING and "hidden_browser__click" not in tasks.READS
    assert "hidden_browser__press_final" not in tasks.CHANGES_NOTHING


@pytest.mark.parametrize("text", ["hi\nyou", "hi\r\nyou", "hi\ryou"])
def test_a_line_break_in_typed_text_is_never_a_plain_enter(text):
    assert typed_lines(text) == ["hi", "you"]
    assert typed_lines("a\tb") == ["a b"], "a tab would jump to the next button"
