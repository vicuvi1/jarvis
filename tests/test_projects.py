"""Projects: opening one by voice, what goes into it, what Claude sees, and the window's part."""
import pytest

from tests.test_desktop_app import make_app
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_things import wait_for


@pytest.fixture
def projects(jarvis):  # noqa: F811
    return jarvis.manager.plugins["projects"].plugin


async def test_a_project_is_started_opened_and_closed_by_voice(jarvis, projects):  # noqa: F811
    assert (await jarvis.router.answer("Start a project called Rome trip.")).text == "I started the project Rome trip."
    assert (await jarvis.router.answer("Close the project")).text == "I closed Rome trip."
    assert (await jarvis.router.answer("This is for the Rome trip")).text == "Okay, this is for Rome trip."
    assert (await jarvis.router.answer("open the kitchen project")).text == "I started the project kitchen."
    assert [project["name"] for project in projects.overview()] == ["kitchen", "Rome trip"]
    assert projects.overview()[0]["open"]


async def test_other_sentences_are_not_projects(projects):
    for sentence in ("my sister", "the project", "dinner tonight"):
        match = type("Match", (), {"groups": {"name": sentence}})
        assert await projects.open_intent(match) is None
    assert projects.overview() == [] and projects.prompt_context() == ""


async def test_claude_saves_and_sees_what_is_in_the_open_project(projects):
    assert (await projects.save_tool({"kind": "note", "text": "x"})).is_error
    await projects.open_tool({"name": "Rome"})
    await projects.save_tool({"kind": "task", "text": "Book the hotel"})
    await projects.save_tool({"kind": "answer", "title": "Plan", "text": "Saturday: Colosseum"})
    seen = projects.prompt_context()
    assert "Open now: Rome" in seen and "task: Book the hotel" in seen and "Plan: Saturday" in seen
    task = projects.overview()[0]["items"][0]["id"]
    assert not (await projects.finish_tool({"id": task})).is_error
    assert "task (done): Book the hotel" in projects.prompt_context()
    await projects.close()
    assert "Colosseum" not in projects.prompt_context() and "Rome" in projects.prompt_context()
    shown = await projects.show_tool({"name": "the rome project"})
    assert shown.untrusted and "Colosseum" in shown.content


async def test_deleting_needs_a_yes_and_long_projects_are_cut(projects):
    risks = {tool.name: tool.risk for tool in projects.tools()}
    assert risks["delete"] == risks["delete_item"] == "confirm"
    await projects.open("Book")
    for _ in range(20):
        projects.add(projects.current, "note", "", "word " * 200)
    assert len(projects.prompt_context()) < 5000 and "left out" in projects.prompt_context()
    await projects.delete_tool({"name": "Book"})
    assert projects.overview() == [] and projects.current is None


async def test_files_go_into_the_open_project_and_can_be_read_only_while_it_is_open(
        jarvis, projects, tmp_path, monkeypatch):  # noqa: F811
    app = make_app(tmp_path, monkeypatch)
    files = jarvis.manager.plugins["files"].plugin
    monkeypatch.setattr(app, "plugin", {"files": files, "projects": projects}.get)
    jarvis.manager.bus.subscribe("project", app.on_project)
    ticket, map_file, loose = (tmp_path / name for name in ("ticket.txt", "map.txt", "loose.txt"))
    for path in (ticket, map_file, loose):
        path.write_text("x")

    app.give_files([str(ticket)])
    await projects.open("Rome")
    app.give_files([str(map_file)])
    assert [item["title"] for item in projects.items(projects.current)] == ["ticket.txt", "map.txt"]

    await projects.open("Kitchen")
    assert files.given_files() == [] and projects.items(projects.current) == []
    await projects.close()
    app.give_files([str(loose)])
    await projects.open("Rome")
    assert [file["name"] for file in files.given_files()] == ["ticket.txt", "map.txt", "loose.txt"]
    assert len(projects.items(projects.current)) == 3


async def test_the_window_changes_a_project(projects, tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    app.engine = type("Engine", (), {"run": staticmethod(wait_for)})
    monkeypatch.setattr(app, "plugin", {"projects": projects}.get)
    change = app.things.change
    [project] = change("project", "open", None, "Rome")["projects"]
    change("project_item", "task", project["id"], "Book the hotel")
    change("project_item", "keep", "Plan a weekend", "Saturday: Colosseum")
    [task, answer] = change("project_item", "note", project["id"], "  ")["projects"][0]["items"]
    assert (answer["kind"], answer["title"]) == ("answer", "Plan a weekend")
    assert change("project_item", "done", task["id"])["projects"][0]["items"][0]["done"]
    change("project", "close", None)
    assert projects.current is None
    assert change("project", "delete", project["id"])["projects"] == []
