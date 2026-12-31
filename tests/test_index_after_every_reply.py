"""The knowledge index is brought up to date after every reply, next to the answers: what a change
costs, and what stays right when a folder is away, a file is locked or Jarvis is closed in the middle."""
import os
import sqlite3
from pathlib import Path

import pytest

from core import knowledge
from core.db import open_shared


@pytest.fixture
def index(tmp_path):
    store = open_shared(tmp_path / "knowledge.db")
    yield knowledge.init_db(store)
    store.close()


def doc(number: int, words: str, source: str = "note", at: float = 0.0) -> knowledge.Document:
    return knowledge.Document(f"{source}:{number}", source, "title", words, updated_at=at)


def words_of(store, word: str) -> list[str]:
    return [one for (one,) in store.execute("SELECT doc_id FROM knowledge_fts WHERE knowledge_fts MATCH ?", (word,))]


def in_step(store) -> bool:
    return (store.execute("SELECT rowid, doc_id FROM knowledge_fts ORDER BY rowid").fetchall()
            == store.execute("SELECT row, doc_id FROM knowledge_words ORDER BY row").fetchall())


def test_one_changed_document_never_reads_the_whole_word_index(index):
    knowledge.upsert_documents(index, [doc(n, f"word{n}") for n in range(50)], replace_sources={"note"})
    statements = []
    index.set_trace_callback(statements.append)
    knowledge.upsert_documents(index, [doc(n, f"word{n}") for n in range(1, 49)] + [doc(49, "zebra")],
                               replace_sources={"note"})
    index.set_trace_callback(None)
    whole = [one for one in statements if "FROM knowledge_fts " in one
             and "rowid = " not in one]
    assert not whole, whole
    assert words_of(index, "zebra") == ["note:49"] and not words_of(index, "word49") and not words_of(index, "word0")
    assert in_step(index)


def test_an_index_from_before_or_changed_by_an_older_version_is_read_once_and_right(index):
    def as_before(number: int, words: str):
        index.execute("INSERT INTO knowledge_docs (doc_id, source, title, body, folded) VALUES (?, 'note', 't', ?, ?)",
                      (f"note:{number}", words, words))
        index.execute("INSERT INTO knowledge_fts (doc_id, source, title, body, folded) VALUES (?, 'note', 't', ?, ?)",
                      (f"note:{number}", words, words))

    as_before(1, "lemon")
    as_before(2, "harbour")
    knowledge.upsert_documents(index, [doc(1, "orange"), doc(2, "harbour")], replace_sources={"note"})
    assert not words_of(index, "lemon") and words_of(index, "orange") == ["note:1"] and in_step(index)
    as_before(3, "giraffe")  # the user went back to the previous version for a while
    knowledge.upsert_documents(index, [doc(1, "orange"), doc(4, "tiger")], replace_sources={"note"})
    assert not words_of(index, "giraffe") and words_of(index, "tiger") == ["note:4"] and in_step(index)


@pytest.mark.parametrize("breaks_at", ["INSERT INTO knowledge_fts", "INSERT INTO knowledge_docs",
                                       "UPDATE knowledge_docs", "DELETE FROM knowledge_words"])
def test_closing_jarvis_in_the_middle_loses_nothing(index, breaks_at):
    knowledge.upsert_documents(index, [doc(1, "lemon")], replace_sources={"note"})
    now = [doc(1, "orange"), doc(2, "tiger")]

    class Closes:
        """The same database, until the statement in the middle."""

        def __getattr__(self, name):
            return getattr(index, name)

        def execute(self, sql, *args):
            if sql.startswith(breaks_at):
                raise sqlite3.OperationalError("closed")
            return index.execute(sql, *args)

        def executemany(self, sql, *args):
            if sql.startswith(breaks_at):
                raise sqlite3.OperationalError("closed")
            return index.executemany(sql, *args)

    with pytest.raises(sqlite3.OperationalError):
        knowledge.upsert_documents(Closes(), now, replace_sources={"note"})
    knowledge.upsert_documents(index, now, replace_sources={"note"})
    assert words_of(index, "orange") == ["note:1"] and words_of(index, "tiger") == ["note:2"]
    assert not words_of(index, "lemon") and in_step(index)


# The indexed files

def files_store(tmp_path):
    files = sqlite3.connect(tmp_path / "files.db")
    files.executescript("CREATE TABLE indexed (path TEXT PRIMARY KEY, changed REAL);"
                        "CREATE VIRTUAL TABLE texts USING fts5(path UNINDEXED, body);")
    files.execute("INSERT INTO indexed VALUES ('boat.txt', 1.0)")
    files.execute("INSERT INTO texts VALUES ('boat.txt', ?)", ("harbour " * 600,))
    files.commit()
    return files


def test_a_file_saved_again_with_the_same_text_is_read_once(index, tmp_path):
    files = files_store(tmp_path)
    knowledge.sync_local(index, tmp_path, include_conversations=False)
    files.execute("UPDATE indexed SET changed = 2.0")
    files.commit()
    assert len(knowledge._read_files_index(tmp_path, "this-pc", index)[0]) == 3
    knowledge.sync_local(index, tmp_path, include_conversations=False)
    assert knowledge._read_files_index(tmp_path, "this-pc", index)[0] == []


def test_a_file_that_is_only_half_in_the_index_is_read_again(index, tmp_path):
    files_store(tmp_path)
    docs, _ = knowledge._read_files_index(tmp_path, "this-pc", index)
    knowledge.upsert_documents(index, docs[:2])  # closed before the third piece
    assert len(knowledge._read_files_index(tmp_path, "this-pc", index)[0]) == 3


# The vault

def vault_sync(index, vault):
    return knowledge.sync_local(index, None, None, vault_folders=[vault], include_conversations=False)


@pytest.fixture
def vault(tmp_path):
    folder = tmp_path / "My Drive" / "Vault"
    (folder / "sub").mkdir(parents=True)
    (folder / "a.md").write_text("the harbour contract", encoding="utf-8")
    (folder / "sub" / "b.md").write_text("lemon cake", encoding="utf-8")
    return folder


def test_a_cloud_drive_that_isnt_there_yet_doesnt_empty_the_index(index, vault):
    vault_sync(index, vault)
    vault.parent.rename(vault.parent.with_name("away"))
    assert vault_sync(index, vault).removed == 0 and words_of(index, "harbour")
    vault.parent.with_name("away").rename(vault.parent)
    assert vault_sync(index, vault) == knowledge.SyncStats(0, 0, 0, 2)
    (vault / "a.md").unlink()
    (vault / "sub" / "b.md").unlink()
    (vault / "sub").rmdir()
    vault.rmdir()  # the user deleted the folder: its drive is still there
    assert vault_sync(index, vault).removed == 2


def test_a_locked_file_keeps_its_old_words_until_it_can_be_read(index, vault, monkeypatch):
    vault_sync(index, vault)
    (vault / "a.md").write_text("the marina contract", encoding="utf-8")
    os.utime(vault / "a.md", (5, 5))
    read = Path.read_text

    def locked(self, *args, **kwargs):
        raise PermissionError("in use")

    monkeypatch.setattr(Path, "read_text", locked)
    assert vault_sync(index, vault).removed == 0 and words_of(index, "harbour")
    monkeypatch.setattr(Path, "read_text", read)
    vault_sync(index, vault)
    assert words_of(index, "marina") and not words_of(index, "harbour")


def test_a_vault_file_counts_as_known_only_once_its_words_are_in(index, vault, monkeypatch):
    vault_sync(index, vault)
    (vault / "a.md").write_text("the marina contract", encoding="utf-8")
    os.utime(vault / "a.md", (5, 5))
    save = knowledge.upsert_documents

    def closed(*args, **kwargs):
        raise sqlite3.OperationalError("closed")

    monkeypatch.setattr(knowledge, "upsert_documents", closed)
    with pytest.raises(sqlite3.OperationalError):
        vault_sync(index, vault)
    monkeypatch.setattr(knowledge, "upsert_documents", save)
    vault_sync(index, vault)
    assert words_of(index, "marina")
