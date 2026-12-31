"""Word lets nobody read a document it has open. The file index came by at that moment (it does every
half hour), kept only the file's name and, as the file didn't change after that, never read it again."""
import builtins
import os
import threading

import pytest

from core.db import open_shared
from plugins.files import plugin as files


@pytest.fixture
def index(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "INDEX_PAUSE_SECS", 0)
    folder = tmp_path / "Documents"
    folder.mkdir()
    store = open_shared(tmp_path / "files.db")
    store.executescript(files.INDEX_TABLES)
    locked = set()
    really_open = builtins.open

    def open_unless_locked(path, *args, **kwargs):
        if os.path.basename(str(path)) in locked:
            raise PermissionError(13, "in use")
        return really_open(path, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", open_unless_locked)

    class Index:
        def __init__(self):
            self.folder, self.locked, self.store = folder, locked, store

        def write(self, name, text, at):
            (folder / name).write_text(text, encoding="utf-8")
            os.utime(folder / name, (at, at))

        def update(self):
            return files.update_index(store, [folder], threading.Event())

        def find(self, word):
            return [os.path.basename(path) for path, _, _ in files.search_index(store, word)]

    yield Index()
    store.close()


def test_a_document_open_in_word_keeps_its_words_and_is_read_after(index):
    index.write("thesis.txt", "about the harbour", 100)
    index.update()
    index.write("thesis.txt", "about the marina", 200)
    index.locked.add("thesis.txt")
    assert index.update() == 0 and index.find("harbour") == ["thesis.txt"]
    index.locked.clear()
    assert index.update() == 1 and index.find("marina") == ["thesis.txt"] and not index.find("harbour")
    assert index.update() == 0


def test_a_new_document_in_use_is_found_by_name_and_read_later(index):
    index.write("thesis.txt", "about the harbour", 100)
    index.locked.add("thesis.txt")
    index.update()
    assert index.find("thesis") == ["thesis.txt"] and not index.find("harbour")
    asked = []
    index.store.set_trace_callback(asked.append)
    assert index.update() == 0
    assert not any("FROM texts" in one for one in asked), "a file that stays in use costs nothing"
    index.store.set_trace_callback(None)
    index.locked.clear()
    assert index.update() == 1 and index.find("harbour") == ["thesis.txt"]
