"""The files Jarvis made on the "My things" page: the list, the previews and opening one."""
import os
from types import SimpleNamespace

import pytest
from PIL import Image

from ui import made_files
from ui.things import Things


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(made_files, "documents_folder", lambda: tmp_path)
    made = tmp_path / "Jarvis"
    made.mkdir()
    return made


@pytest.fixture
def things(folder):
    return Things(SimpleNamespace(plugin=lambda name: None))


def add(folder, name, age=0, data=b"x"):
    path = folder / name
    path.write_bytes(data)
    os.utime(path, (1_000_000 - age, 1_000_000 - age))
    return path


def test_only_files_jarvis_makes_newest_first(things, folder):
    add(folder, "old.pdf", age=50)
    add(folder, "new.docx")
    for name in ("half.tmp.pdf", "setup.exe", "link.lnk"):
        add(folder, name)
    (folder / "Backups").mkdir()
    assert [path.name for path in things.files()] == ["new.docx", "old.pdf"]
    for number in range(20):
        add(folder, f"{number}.txt")
    assert len(things.files()) == made_files.SHOWN


def test_the_documents_folder_from_the_settings_counts_too(folder, tmp_path):
    other = tmp_path / "Uni"
    other.mkdir()
    add(other, "essay.docx")
    documents = SimpleNamespace(folder=lambda: other)
    assert [p.name for p in made_files.newest(made_files.made_folders(documents))] == ["essay.docx"]
    assert made_files.made_folders(SimpleNamespace(folder=lambda: folder)) == [folder]


def test_an_unreadable_folder_does_not_cost_the_page(things, monkeypatch):
    def refuse(folders):
        raise PermissionError
    monkeypatch.setattr(made_files, "newest", refuse)
    assert things.files() == []


def test_a_preview_of_each_kind(folder):
    picture = folder / "cat.png"
    Image.new("RGBA", (2000, 1000), "red").save(picture)
    shown = made_files.preview(picture)
    assert shown["kind"] == "picture" and shown["src"].startswith("data:image/jpeg;base64,")
    drawing = add(folder, "logo.svg", data=b"<svg xmlns='http://www.w3.org/2000/svg'/>")
    assert made_files.preview(drawing)["src"].startswith("data:image/svg+xml;base64,")
    assert made_files.preview(add(folder, "a.mp4"))["kind"] == "video"
    notes = add(folder, "notes.md", data=("Rome\n\n\n  Book the train\n" + "x" * 5000).encode())
    text = made_files.preview(notes)["text"]
    assert text.startswith("Rome\nBook the train\n") and len(text) <= made_files.PREVIEW_CHARS
    assert made_files.preview(add(folder, "empty.txt", data=b"")) == {}


def test_a_preview_of_office_files(folder):
    from docx import Document
    from openpyxl import Workbook
    from pptx import Presentation

    word = Document()
    word.add_paragraph("Dear landlord")
    word.save(folder / "letter.docx")
    book = Workbook()
    book.active.append(["Rent", 400, "=B1*2"])
    book.save(folder / "budget.xlsx")
    deck = Presentation()
    deck.slides.add_slide(deck.slide_layouts[0]).shapes.title.text = "Trip to Rome"
    deck.save(folder / "trip.pptx")
    texts = [made_files.preview(folder / name)["text"] for name in ("letter.docx", "budget.xlsx", "trip.pptx")]
    assert texts == ["Dear landlord", "Rent · 400", "Trip to Rome"]


def test_the_page_can_only_name_files_from_the_list(things, folder, tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(os, "startfile", opened.append, raising=False)
    path = add(folder, "list.txt", data=b"milk")
    outside = add(tmp_path, "secret.txt", data=b"no")
    assert things.file_preview(made_files.file_id(path)) == {"kind": "text", "text": "milk"}
    assert things.open_file(made_files.file_id(path)) == "" and opened == [path]
    for wanted in (str(path), str(outside), made_files.file_id(outside), "", None):
        assert things.file_preview(wanted) == {}
        assert things.open_file(wanted) == "That file isn't there any more."
    assert opened == [path]


def test_a_broken_file_has_no_preview(things, folder):
    for name in ("broken.png", "broken.pdf", "broken.xlsx"):
        assert things.file_preview(made_files.file_id(add(folder, name))) == {}
