# ruff: noqa: F811  (the imported `jarvis` fixture is used as a test argument)
"""Shared resources are held only around one call (roadmap phase 1, slice 7)."""
import asyncio

from core.resources import busy, hold, holder, resource_for
from tests.test_first_plugins import jarvis  # noqa: F401


def test_tools_map_to_resources():
    assert resource_for("computer__left_click") == "hands"
    assert resource_for("windows-mcp__Type") == "hands"
    assert resource_for("hidden_browser__open", "task-3") == "browser:task-3"
    assert resource_for("google__calendar_add_event") == "calendar"
    assert resource_for("web__search") is None


async def test_one_holder_at_a_time_and_the_other_waits():
    order = []

    async def use(owner, pause):
        async with hold("hands", owner):
            order.append(f"{owner} in")
            await asyncio.sleep(pause)
            order.append(f"{owner} out")

    first = asyncio.create_task(use("job 1", 0.02))
    await asyncio.sleep(0)
    assert busy("hands") and holder("hands") == "job 1"
    await asyncio.gather(first, use("protocol", 0))
    assert order == ["job 1 in", "job 1 out", "protocol in", "protocol out"]
    assert not busy("hands") and holder("hands") is None


async def test_different_resources_run_together():
    async with hold("browser:task-1", "job 1"), hold("browser:task-2", "job 2"):
        assert busy("browser:task-1") and busy("browser:task-2")


async def test_no_resource_holds_nothing():
    async with hold(None, "job 1"):
        pass


async def test_a_job_waiting_for_the_mouse_shows_waiting(jarvis, monkeypatch):
    from core.plugin import ToolResult
    from tests.test_first_plugins import claude_says, tasks_with, text, tool_call

    plugin, _ = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("hidden_browser__open", {"url": "https://x.org"}), stop_reason="tool_use"),
        claude_says(text("Done."))])
    seen = []

    async def run(name, args):
        return ToolResult("Opened.")

    async def show(work):
        seen.append(work["status"])

    monkeypatch.setattr(plugin.ctx, "run_agent_tool", run)
    monkeypatch.setattr("jarvis_plugin_tasks.resource_for", lambda name, job: "hands")
    jarvis.manager.bus.subscribe("work", show)
    async with hold("hands", "a protocol"):
        await plugin.start({"goal": "Open a page"})
        while "waiting" not in seen:
            await asyncio.sleep(0.01)
        assert plugin.latest.progress.counts["waiting_for"] == "hands, used by a protocol"
    await plugin.latest.running
    assert plugin.newest()["status"] in ("done", "partial") and seen[-1] != "waiting"
