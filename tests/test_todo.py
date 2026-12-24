"""The Todoist plugin against a small local server that answers like Todoist, and connecting
Google with the downloaded file."""
import json
import os
import sys
from unittest.mock import AsyncMock

import pytest
from aiohttp import web

from tests.test_first_plugins import jarvis, say  # noqa: F401


class FakeTodoist:
    def __init__(self):
        self.tasks = [
            {"id": "1", "content": "Buy milk", "priority": 1, "due": None},
            {"id": "2", "content": "Finish the report", "priority": 4,
             "due": {"date": "2026-12-12", "string": "today"}},
        ]
        self.asked = []

    async def answer(self, request):
        if request.headers.get("Authorization") != "Bearer good":
            return web.Response(status=401)
        self.asked.append((request.method, request.path, dict(request.query)))
        if request.path == "/tasks":
            second = "cursor" in request.query
            return web.json_response({"results": self.tasks[1:] if second else self.tasks[:1],
                                      "next_cursor": None if second else "more"})
        if request.path == "/tasks/filter":
            return web.json_response({"results": self.tasks[1:], "next_cursor": None})
        if request.path == "/tasks/quick":
            return web.json_response({"id": "3", "content": "Call the bank", "due": None})
        return web.Response(status=204)


@pytest.fixture
def keys(monkeypatch):
    stored = {"todo.token": "good"}
    monkeypatch.setattr("core.secrets.keyring.get_password", lambda service, key: stored.get(key))
    monkeypatch.setattr("core.secrets.keyring.set_password",
                        lambda service, key, value: stored.update({key: value}))
    return stored


@pytest.fixture
async def todoist(keys, jarvis, monkeypatch):  # noqa: F811
    fake = FakeTodoist()
    app = web.Application()
    app.router.add_route("*", "/{path:.*}", fake.answer)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    monkeypatch.setattr(sys.modules["jarvis_plugin_todo"], "API", f"http://127.0.0.1:{port}")
    yield fake
    await runner.cleanup()


async def test_reads_the_whole_list_soonest_first(todoist, jarvis):  # noqa: F811
    assert await say(jarvis, "What's on my to-do list?") == (
        "You have 2 things to do: Finish the report and Buy milk.")
    assert await say(jarvis, "What do I have to do today?") == (
        "You have one thing to do: Finish the report.")
    assert todoist.asked[-1][2]["query"] == "today | overdue"


async def test_adds_finishes_and_undoes(todoist, jarvis):  # noqa: F811
    assert await say(jarvis, "Add call the bank tomorrow to my to-do list") == "Added: Call the bank."
    assert await say(jarvis, "I finished the report") == "Nice. Finish the report is done."
    assert todoist.asked[-1][:2] == ("POST", "/tasks/2/close")
    await say(jarvis, "Undo that")
    assert todoist.asked[-1][:2] == ("POST", "/tasks/2/reopen")
    assert await say(jarvis, "I finished my dinner") is None


async def test_deleting_needs_a_yes_and_the_list_is_data(todoist, jarvis):  # noqa: F811
    tools = jarvis.manager.tools()
    assert tools["todo__delete"][1].risk == "confirm"
    result = await jarvis.manager.run_tool("todo__list", {"today": True})
    assert result.untrusted and "[id 2] Finish the report (due 2026-12-12)" in result.content


async def test_says_what_is_wrong_without_the_token(todoist, keys, jarvis):  # noqa: F811
    keys["todo.token"] = "secret-bad"
    answer = await say(jarvis, "What's on my to-do list?")
    assert "didn't accept" in answer and "secret-bad" not in answer
    keys.clear()
    assert "isn't connected" in await say(jarvis, "What's on my to-do list?")
    assert await say(jarvis, "I finished the report") is None


async def test_done_with_an_app_goes_to_claude_when_todoist_is_down(todoist, jarvis, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sys.modules["jarvis_plugin_todo"], "API", "http://127.0.0.1:1")
    assert await say(jarvis, "I'm done with Obsidian and Notion, you can shut both of them") is None
    assert "can't reach Todoist" in await say(jarvis, "What's on my to-do list?")


async def test_a_task_that_could_not_be_ticked_off_is_said(todoist, jarvis, monkeypatch):  # noqa: F811
    plugin = jarvis.manager.plugins["todo"].plugin
    monkeypatch.setattr(plugin, "finish", AsyncMock(
        side_effect=sys.modules["jarvis_plugin_todo"].TodoistError("I can't reach Todoist right now.")))
    assert "can't reach Todoist" in await say(jarvis, "I finished the report")


def test_google_finds_the_downloaded_file(keys, tmp_path, monkeypatch):
    import plugins.google.plugin as google
    from core.secrets import Secrets

    started = []
    plugin = google.GooglePlugin.__new__(google.GooglePlugin)
    plugin.signing_in = False
    secrets = Secrets("google")
    plugin.ctx = type("Ctx", (), {"settings": secrets, "secrets": secrets})
    monkeypatch.setattr(plugin, "sign_in", lambda: started.append(1))
    assert plugin.connect(tmp_path) == google.NO_CLIENT_FILE
    (tmp_path / "client_secret_1.json").write_text("not json")
    good = tmp_path / "client_secret_2.apps.json"
    good.write_text(json.dumps({"installed": {"client_id": "a", "client_secret": "b"}}))
    os.utime(good, (1, 1))
    assert plugin.connect(tmp_path) is None
    assert keys["google.client_id"] == "a" and keys["google.client_secret"] == "b"
