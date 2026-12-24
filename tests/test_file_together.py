"""Working on a file with Jarvis (plugins/documents/lines.py, ui/things.py): suggestions change
nothing, Keep and your own edits do, and Undo gives the file back as it was."""
import json
import os

import pytest
from docx import Document

from plugins.documents import lines
from tests.test_first_plugins import jarvis  # noqa: F401
from ui.made_files import file_id
from ui.things import Things


@pytest.fixture
async def documents(jarvis, tmp_path):  # noqa: F811
    await jarvis.manager.update_setting("documents", "folder", str(tmp_path))
    await jarvis.manager.update_setting("documents", "open_when_done", False)
    return jarvis.manager.plugins["documents"].plugin


@pytest.fixture
def things(jarvis, documents, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr("ui.made_files.documents_folder", lambda: tmp_path / "Documents")

    class App:
        def plugin(self, name):
            info = jarvis.manager.plugins.get(name)
            return info.plugin if info else None
    return Things(App())


TEXT = "# Plan\r\n\r\nTrain at nine.\r\n- Ask for a **quiet** room\r\n- Pack\r\n"


def test_a_text_file_changes_only_in_one_line(tmp_path):
    path = tmp_path / "plan.md"
    path.write_bytes(TEXT.encode())
    assert lines.read(path) == [{"kind": "h1", "text": "Plan"}, {"kind": "p", "text": "Train at nine."},
                                {"kind": "li", "text": "Ask for a **quiet** room"}, {"kind": "li", "text": "Pack"}]
    lines.change(path, "Pack", "Pack light\nBuy water")
    lines.change(path, "Train at nine.", "")
    assert path.read_bytes().decode().replace("\r", "") == \
        "# Plan\n\n- Ask for a **quiet** room\n- Pack light\n- Buy water\n"
    with pytest.raises(lines.Moved):
        lines.change(path, "Train at nine.", "Train at ten.")
    assert [one.name for one in tmp_path.iterdir()] == ["plan.md"]


def test_word_keeps_bold_words_and_tables(tmp_path):
    document = Document()
    document.add_heading("Weekend", 1)
    paragraph = document.add_paragraph("Hotel ")
    paragraph.add_run("Casa Lia").bold = True
    paragraph.add_run(", two nights")
    document.add_table(1, 2).rows[0].cells[0].text = "Price"
    document.add_paragraph("Pack", style="List Bullet")
    path = tmp_path / "w.docx"
    document.save(path)
    assert [line["kind"] for line in lines.read(path)] == ["h1", "p", "fixed", "li"]
    lines.change(path, "Hotel Casa Lia, two nights", "Hotel Casa Lia, three nights\nBreakfast is included")
    found = Document(path).paragraphs
    assert [p.text for p in found[:4]] == ["Weekend", "Hotel Casa Lia, three nights", "Breakfast is included", "Pack"]
    assert [run.text for run in found[1].runs if run.bold] == ["Casa Lia"]
    lines.change(path, "Hotel Casa Lia, three nights", "Hotel Dana, three nights")
    lines.change(path, "Hotel Dana, three nights", "A small hotel")
    lines.change(path, "Pack", "")
    assert [p.text for p in Document(path).paragraphs][1:] == ["A small hotel", "Breakfast is included"]


async def test_a_suggestion_changes_nothing_until_you_keep_it(documents, things, tmp_path):
    path = tmp_path / "plan.md"
    path.write_bytes(TEXT.encode())
    wanted = file_id(path)
    result = await documents.suggest_change({"file": "PLAN.md", "changes": [
        {"old": "Train at nine.", "new": "Train at ten.", "why": "It is cheaper."}, {"old": "Pack", "new": "Pack light"}]})
    assert not result.is_error and result.receipt["kind"] == "change_suggested"
    assert path.read_bytes() == TEXT.encode()
    found = things.work_file("read", wanted)
    first, second = found["changes"]
    assert (first["line"], first["new"], first["why"]) == (1, "Train at ten.", "It is cheaper.") and not found["can_undo"]
    found = things.work_file("undo", wanted, second["id"])
    assert [one["id"] for one in found["changes"]] == [first["id"]] and path.read_bytes() == TEXT.encode()
    found = things.work_file("keep", wanted, first["id"])
    assert found["lines"][1]["text"] == "Train at ten." and found["changes"] == [] and found["can_undo"]
    found = things.work_file("write", wanted, 2, "Ask for a **quiet** room", "Ask for a view")
    assert found["lines"][2]["text"] == "Ask for a view" and found["problem"] == ""
    things.work_file("take_back", wanted)
    assert not things.work_file("take_back", wanted)["can_undo"] and path.read_bytes() == TEXT.encode()


async def test_your_own_change_wins(documents, things, tmp_path):
    path = tmp_path / "plan.md"
    path.write_bytes(TEXT.encode())
    await documents.suggest_change({"file": "plan.md", "changes": [{"old": "Pack", "new": "Pack light"}]})
    found = things.work_file("write", file_id(path), 3, "Pack", "Pack the camera")
    assert found["changes"] == [] and found["lines"][3]["text"] == "Pack the camera"
    assert things.work_file("write", file_id(path), 3, "Pack", "Pack twice")["problem"]
    path.write_text("Somebody else wrote this")
    assert not things.work_file("read", file_id(path))["can_undo"]
    assert "left it alone" in things.work_file("take_back", file_id(path))["problem"]
    assert path.read_text() == "Somebody else wrote this"


async def test_only_files_in_the_folder(documents, things, tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "secret.txt").write_text("no")
    (tmp_path / "budget.csv").write_text("a,b\n1,2\n")
    for name in ("in/secret.txt", "../plan.md", "budget.csv", "nothing.md"):
        assert (await documents.suggest_change({"file": name, "changes": [{"old": "no", "new": "x"}]})).is_error
        assert (await documents.read_lines({"file": name})).is_error
    assert things.work_file("read", "made-up")["error"]
    assert things.work_file("open", file_id(tmp_path / "budget.csv"))["error"]
    assert things.work_file("read", file_id(tmp_path / "budget.csv"))["rows"] == [["a", "b"], ["1", "2"]]
    assert things.with_ids([str(tmp_path / "budget.csv"), str(tmp_path / "gone.md"), "/etc/passwd"]) == [
        {"id": file_id(tmp_path / "budget.csv"), "name": "budget.csv"}]


async def test_a_file_open_in_word_says_so(documents, things, tmp_path, monkeypatch):
    path = tmp_path / "plan.md"
    path.write_bytes(TEXT.encode())

    def locked(*_):
        raise PermissionError
    monkeypatch.setattr(os, "replace", locked)
    found = things.work_file("write", file_id(path), 3, "Pack", "Pack light")
    assert "open in another app" in found["problem"] and path.read_bytes() == TEXT.encode()
    assert not list(tmp_path.glob("*.tmp.*"))


def test_a_task_knows_its_files_also_after_a_follow_up(jarvis, tmp_path):  # noqa: F811
    tasks = jarvis.manager.plugins["tasks"].plugin
    made = {"kind": "file_written", "id": str(tmp_path / "plan.md"), "verified": True, "detail": "", "at": ""}
    tasks.ctx.store.execute("INSERT INTO tasks (id, goal, status, started, finished, scope, checkpoint) VALUES "
                            "(77, 'Plan it', 'done', 1, 2, '{}', ?)", (json.dumps({"actions": [{"receipt": made}]}),))
    assert tasks.thread("task-77")["files"] == [str(tmp_path / "plan.md")]
    tasks.ctx.store.execute("UPDATE tasks SET scope=?, checkpoint='{}' WHERE id=77", (json.dumps({"files": tasks.files_of(77)}),))
    assert tasks.thread("task-77")["files"] == [str(tmp_path / "plan.md")]


async def test_the_scheduled_list(jarvis, things):  # noqa: F811
    routines = jarvis.manager.plugins["routines"].plugin
    routines.ctx.store.execute("INSERT INTO schedules (kind, what, minutes, days) VALUES ('ask', 'What is new?', 1080, '[0,1,2,3,4]')")
    assert {"title": "What is new?", "when": "18:00 on weekdays", "kind": "ask", "run": "What is new?"} in things.scheduled()
