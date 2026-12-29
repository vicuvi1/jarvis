"""The file index of a big folder (0.20.0): one new file must not read the text of all the others.
In a real profile with 12,000 files, 4,450 new ones kept a whole processor busy for 22 minutes."""
import os
import threading

from core.db import open_shared
from plugins.files import plugin as files


def index_of(tmp_path, monkeypatch, count: int):
    monkeypatch.setattr(files, "INDEX_PAUSE_SECS", 0)
    folder = tmp_path / "Documents"
    folder.mkdir()
    for number in range(count):
        (folder / f"note {number}.txt").write_text(f"word{number} and something else", encoding="utf-8")
    store = open_shared(tmp_path / "files.db")
    store.executescript(files.INDEX_TABLES)
    statements = []
    store.set_trace_callback(statements.append)
    return folder, store, statements


def update(store, folder) -> int:
    return files.update_index(store, [folder], threading.Event())


def test_files_that_changed_came_or_went_are_right_in_the_index(tmp_path, monkeypatch):
    folder, store, _ = index_of(tmp_path, monkeypatch, 5)
    assert update(store, folder) == 5 and update(store, folder) == 0
    (folder / "note 0.txt").write_text("only zebra now", encoding="utf-8")
    os.utime(folder / "note 0.txt", (1, 1))
    (folder / "note 1.txt").unlink()
    (folder / "new.txt").write_text("a giraffe", encoding="utf-8")
    assert update(store, folder) == 2
    found = {word: [os.path.basename(path) for path, _, _ in files.search_index(store, word)]
             for word in ("zebra", "word0", "word1", "giraffe", "word2")}
    assert found == {"zebra": ["note 0.txt"], "word0": [], "word1": [], "giraffe": ["new.txt"], "word2": ["note 2.txt"]}
    assert store.execute("SELECT COUNT(*) FROM texts").fetchone() == store.execute("SELECT COUNT(*) FROM indexed").fetchone() == (5,)


def test_all_texts_are_gone_through_once_and_only_when_something_changed(tmp_path, monkeypatch):
    folder, store, statements = index_of(tmp_path, monkeypatch, 30)

    def through_all_texts() -> int:
        count = sum("FROM texts" in one and "WHERE rowid" not in one for one in statements)
        statements.clear()
        return count

    update(store, folder)
    assert through_all_texts() == 1
    update(store, folder)
    assert through_all_texts() == 0
    for number in range(10):
        os.utime(folder / f"note {number}.txt", (number + 1, number + 1))
        if number % 2:
            (folder / f"note {number + 10}.txt").unlink()
    assert update(store, folder) == 10 and through_all_texts() == 1
