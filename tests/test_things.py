"""The "My things" page: what it shows, and what each click does."""
from types import SimpleNamespace

import pytest

from core.db import connect
from tests.test_first_plugins import jarvis  # noqa: F401
from ui.things import Things


class Todo:
    """Stands in for the Todoist plugin."""

    def __init__(self):
        self.list = [{"id": "7", "content": "Pay rent", "due": {"date": "2026-12-14"}}]

    def not_ready(self):
        return None

    async def tasks(self):
        if self.list is None:
            raise RuntimeError("I can't reach Todoist right now.")
        return self.list

    async def add(self, text):
        self.list.append({"id": "8", "content": text, "due": None})

    async def finish(self, task_id, name):
        self.list = [task for task in self.list if task["id"] != task_id]


def wait_for(coroutine, timeout=30):
    """These coroutines never really wait, so one step runs them to the end."""
    try:
        coroutine.send(None)
    except StopIteration as end:
        return end.value
    raise AssertionError("it waited")


@pytest.fixture
def things(jarvis, tmp_path):  # noqa: F811
    plugins = {name: jarvis.manager.plugins[name].plugin for name in ("notes", "timers")}
    plugins["todo"] = Todo()
    app = SimpleNamespace(plugin=plugins.get, plugins=plugins, db=connect(tmp_path / "app.db"),
                          engine=SimpleNamespace(run=wait_for))
    timers = plugins["timers"]
    app.timers = lambda: [{"id": row[0], "label": row[3]} for row in timers.alarms()]
    app.cancel_timer = timers.cancel
    return Things(app)


async def test_notes_are_added_changed_and_deleted(things):
    things.change("note", "add", None, "  buy milk ")
    [note] = things.change("note", "add", None, "   ")["notes"]
    assert note["text"] == "buy milk"
    assert things.change("note", "edit", note["id"], "buy oat milk")["notes"][0]["text"] == "buy oat milk"
    assert things.change("note", "delete", note["id"])["notes"] == []


async def test_a_timer_is_cancelled(things):
    things.app.plugins["timers"].start_timer(600, "pasta")
    [timer] = things.all()["timers"]
    assert timer["label"] == "pasta timer"
    assert things.change("timer", "delete", timer["id"])["timers"] == []


async def test_todos_are_shown_added_and_finished(things):
    assert things.all()["has_todos"]
    assert things.todos()["tasks"] == [{"id": "7", "text": "Pay rent", "due": "2026-12-14"}]
    things.change("todo", "add", None, "call Ana")
    things.change("todo", "finish", "7", "Pay rent")
    assert [task["text"] for task in things.todos()["tasks"]] == ["call Ana"]
    things.app.plugins["todo"].list = None
    assert things.todos() == {"tasks": [], "error": "I can't reach Todoist right now."}


async def test_a_missing_plugin_gives_a_message_and_no_crash(things):
    things.app.plugins.clear()
    result = things.change("note", "add", None, "x")
    assert result["message"] and result["notes"] == [] and not result["has_todos"]


async def test_an_answer_is_pinned_once_and_taken_off(things):
    for _ in range(2):
        pins = things.change("pin", "add", "Plan a weekend in Rome", "Saturday: Colosseum")["pins"]
    assert [(pin["title"], pin["text"]) for pin in pins] == [
        ("Plan a weekend in Rome", "Saturday: Colosseum")]
    assert things.change("pin", "add", "", "42")["pins"][0]["title"] == "An answer"
    assert len(things.change("pin", "delete", pins[0]["id"])["pins"]) == 1
