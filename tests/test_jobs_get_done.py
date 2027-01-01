"""Background jobs that used to end badly for no good reason (2027-01-01): one lost connection failed the whole job, a
page that didn't open made a good answer "needs attention", private chat cancelled every running job, a step that
failed once was never allowed again, and jobs of another service asked for a key of Claude."""
import asyncio
import sys
from types import SimpleNamespace

import anthropic
import httpx
import pytest

from core.plugin import ToolResult
from tests.test_first_plugins import claude_says, jarvis, tasks_with, text, tool_call  # noqa: F401

REQUEST = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
OFFLINE = anthropic.APIConnectionError(request=REQUEST)
BUSY = anthropic.RateLimitError("slow down", response=httpx.Response(429, request=REQUEST), body=None)


@pytest.fixture
def job(jarvis, monkeypatch):  # noqa: F811
    """run(goal, *replies): a job with scripted answers of Claude; an exception in the script is a failed call."""
    async def run(goal, *replies, wait=True, tools=None):
        plugin, sent = tasks_with(jarvis, monkeypatch, [])
        script = list(replies)

        async def create(**request):
            sent.append(list(request["messages"]))
            reply = script.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        plugin.client.beta.messages.create = create
        if tools:
            monkeypatch.setattr(plugin.ctx, "run_agent_tool", tools)
        job.plugin, job.sent, job.announced = plugin, sent, jarvis.announced
        started = await plugin.start({"goal": goal})
        assert not started.is_error, started.content
        if wait:
            await plugin.latest.running
        return plugin.newest()

    job = SimpleNamespace(run=run, jarvis=jarvis)
    module = sys.modules[type(jarvis.manager.plugins["tasks"].plugin).__module__]
    monkeypatch.setattr(module, "BACK_AGAIN_SECS", (0.01, 0.01))
    monkeypatch.setattr(module, "PRIVATE_LOOK_SECS", 0.01)
    monkeypatch.setattr(module, "RETRY_DELAYS", ())
    job.module = module
    return job


async def until(ready, secs=5):
    async with asyncio.timeout(secs):
        while not ready():
            await asyncio.sleep(0.01)


async def test_a_job_outlives_a_lost_connection_and_a_busy_service(job):
    seen = []
    job.jarvis.manager.bus.subscribe("work", lambda shot: seen.append((shot["status"], shot["counts"].get("waiting_for"))))
    done = await job.run("Find a hotel", OFFLINE, BUSY, claude_says(text("The Grand.")))
    assert (done["status"], done["result"]) == ("done", "The Grand.")
    assert ("waiting", "Claude") in seen and seen[-1] == ("done", None)


async def test_a_job_paused_while_it_waits_for_the_service_asks_nothing_more(job):
    job.module.BACK_AGAIN_SECS = (0.2, 0.2)
    await job.run("Find a hotel", OFFLINE, claude_says(text("The Grand.")), wait=False)
    await until(lambda: len(job.sent) == 1 and job.plugin.newest()["status"] == "waiting")
    number = job.plugin.newest()["id"]
    assert await job.plugin.desk.pause(number) == ""
    await asyncio.sleep(0.4)
    assert len(job.sent) == 1 and job.plugin.newest()["status"] == "paused"
    assert await job.plugin.desk.resume(number) == ""
    await job.plugin.latest.running
    assert job.plugin.newest()["status"] == "done" and len(job.sent) == 2


async def test_a_service_that_stays_away_ends_the_job_with_the_reason(job):
    done = await job.run("Find a hotel", OFFLINE, OFFLINE, OFFLINE)
    assert done["status"] == "failed" and "Claude couldn't be reached" in done["result"]


async def test_a_page_that_did_not_open_does_not_spoil_a_good_answer(job):
    async def tools(name, args):
        return ToolResult("That page didn't load.", is_error=True)

    done = await job.run("Find a hotel", claude_says(tool_call("hidden_browser__open", {"url": "https://x.example"}), stop_reason="tool_use"),
                         claude_says(text("The Grand, from another page.")), tools=tools)
    assert done["status"] == "done"


async def test_claude_hears_once_what_is_still_open(job):
    plan = [{"text": "Look for hotels", "done": True}, {"text": "Compare them", "done": False}]
    done = await job.run(
        "Find a hotel", claude_says(tool_call("update_plan", {"steps": plan}), stop_reason="tool_use"),
        claude_says(text("The Grand.")),
        claude_says(tool_call("update_plan", {"steps": [{**step, "done": True} for step in plan]}), stop_reason="tool_use"),
        claude_says(text("The Grand, the cheaper one.")))
    assert (done["status"], done["result"]) == ("done", "The Grand, the cheaper one.")
    reminder = job.sent[2][-1]["content"]
    assert "- step: Compare them" in reminder and "Look for hotels" not in reminder


@pytest.mark.parametrize("first", [claude_says(text("Half an ans"), stop_reason="max_tokens"), claude_says()])
async def test_a_cut_or_empty_answer_is_asked_for_again(job, first):
    done = await job.run("Find a hotel", first, claude_says(text("The Grand.")))
    assert (done["status"], done["result"]) == ("done", "The Grand.")
    assert job.sent[1][-1]["role"] == "user"
    roles = [message["role"] for message in job.sent[1]]
    assert all(message["content"] for message in job.sent[1]) and roles[0] == "user"


async def test_a_step_that_failed_may_be_tried_again_but_never_one_that_worked(job):
    ran = []

    async def tools(name, args):
        ran.append(name)
        return ToolResult("The disk is full.", is_error=True) if len(ran) == 1 else ToolResult("Saved.")

    note = {"text": "The Grand"}
    await job.run("Note the hotel", *(claude_says(tool_call("notes__add_note", note, f"c{n}"), stop_reason="tool_use") for n in range(3)),
                  claude_says(text("Noted.")), tools=tools)
    assert ran == ["notes__add_note"] * 2, "the third one would have been a second note"


async def test_private_chat_only_holds_a_job_back(job, monkeypatch):
    private = []
    manager = job.jarvis.manager
    answers = [claude_says(tool_call("clock__now", {}), stop_reason="tool_use"), claude_says(text("The Grand."))]
    plugin = manager.plugins["tasks"].plugin
    monkeypatch.setattr(plugin.ctx, "pause_reason", lambda: "Private." if private else "")

    async def tools(name, args):
        private.append(True)
        return ToolResult("It is nine.")

    await job.run("Find a hotel", *answers, wait=False, tools=tools)
    worker = plugin.latest
    await until(lambda: worker.progress.status == "paused")
    await asyncio.sleep(0.05)
    assert len(job.sent) == 1, "nothing goes to Claude during private chat"
    private.clear()
    await worker.running
    assert plugin.newest()["status"] == "done"


async def test_without_an_answer_at_the_daily_limit_the_job_waits(job, monkeypatch):
    monkeypatch.setattr(job.module, "ASK_WAIT_SECS", 0.05)
    limit = []
    plugin = job.jarvis.manager.plugins["tasks"].plugin
    monkeypatch.setattr(plugin.ctx, "pause_reason", lambda: job.module.LIMIT_REACHED if limit else "")

    async def tools(name, args):
        limit.append(True)
        return ToolResult("It is nine.")

    await job.run("Find a hotel", claude_says(tool_call("clock__now", {}), stop_reason="tool_use"),
                  claude_says(text("The Grand.")), wait=False, tools=tools)
    worker = plugin.latest
    await until(lambda: worker.paused)
    assert len(job.sent) == 1 and worker.progress.status == "paused"
    limit.clear()
    await worker.go_on()
    await worker.running
    assert plugin.newest()["status"] == "done"


async def test_jobs_of_another_service_need_no_key_of_claude(job, monkeypatch):
    plugin = job.jarvis.manager.plugins["tasks"].plugin
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(job.module, "env_var", lambda name: "")
    refused = await plugin.start({"goal": "Find a hotel"})
    assert refused.is_error and "Settings" in refused.content and "ANTHROPIC" not in refused.content
    other = {"id": "p1", "name": "Groq", "base_url": "https://api.groq.example", "model": "m", "price_in": 0, "price_out": 0}
    monkeypatch.setattr(plugin.ctx, "jobs_provider", lambda: other)

    async def complete(messages, **options):
        assert options["provider"] == other
        return SimpleNamespace(content=[text("The Grand.")], stop_reason="end_turn", dollars=0, model="m",
                               usage=SimpleNamespace(input_tokens=1, output_tokens=1))

    monkeypatch.setattr(job.module.llm, "complete", complete)
    assert not (await plugin.start({"goal": "Find a hotel"})).is_error
    await plugin.latest.running
    assert plugin.newest()["status"] == "done"
