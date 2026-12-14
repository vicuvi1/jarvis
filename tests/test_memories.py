"""Roadmap phase 3, slice 4: memories with where they came from, picked per question."""
import sqlite3
import time

import pytest

from core.continuity import pin, pinned
from core.db import connect
from core.paths import PLUGINS_DIR
from core.plugin_manager import PluginManager
from core.settings import Settings
from plugins.memory import folder
from plugins.memory.plugin import MEMORIES, migrate_facts, pick_relevant


@pytest.fixture
async def memory(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    manager = PluginManager(Settings(db), db, plugins_dir=PLUGINS_DIR, data_dir=tmp_path / "d")
    await manager.load_all()
    plugin = manager.plugins["memory"].plugin
    yield plugin
    await manager.teardown_all()
    db.close()


def test_old_facts_move_to_memories_once():
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.execute("CREATE TABLE facts (id INTEGER PRIMARY KEY, ts REAL, text TEXT)")
    db.execute("CREATE TABLE old_facts (id INTEGER, ts REAL, text TEXT, became INTEGER, tidied REAL)")
    db.executemany("INSERT INTO facts VALUES (?, ?, ?)", [(4, 100.0, "my sister is Ana"),
                                                         (9, 200.0, "I like tea")])
    db.execute(MEMORIES)
    migrate_facts(db)
    migrate_facts(db)
    rows = db.execute("SELECT id, text, source, created, updated FROM memories ORDER BY id").fetchall()
    assert rows == [(4, "my sister is Ana", "said", 100.0, 100.0), (9, "I like tea", "said", 200.0, 200.0)]
    assert not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'facts'").fetchone()


async def test_each_memory_says_where_it_came_from(memory):
    memory.remember("my sister is Ana")
    memory.ctx.store.execute("INSERT INTO suggestions VALUES (1, ?, 'I like tea')", (time.time(),))
    await memory.save_one_intent(type("M", (), {"groups": {"which": "first"}})())
    sources = {row["text"]: (row["source"], row["why"]) for row in memory.memories()}
    assert sources["my sister is Ana"] == ("said", "You asked me to remember it")
    assert sources["I like tea"] == ("suggested", "You said yes to my suggestion")


def test_the_question_picks_the_memories():
    rows = [{"id": number, "text": text, "subject": "", "last_used": None, "created": number}
            for number, text in enumerate(["my sister is Ana", "I like green tea",
                                           "my car is a red Skoda", "I work at Bosch"], start=1)]
    shown = pick_relevant(rows, "What colour is my car?", set(), 1)
    assert [row["id"] for row in shown] == [3]
    shown = pick_relevant(rows, "What colour is my car?", {1}, 1)
    assert [row["id"] for row in shown] == [1, 3]


async def test_past_the_limit_only_fitting_memories_are_sent(memory):
    memory.ctx.settings.set("prompt_limit", 5)
    for number in range(12):
        memory.remember(f"filler fact number {number}")
    memory.remember("my dentist is Dr Popescu")
    first = memory.memories()[0]["id"]
    pin(memory.ctx.store, first, True)
    await memory.on_heard("Who is my dentist?")
    prompt = memory.prompt_context()
    assert "Dr Popescu" in prompt
    assert "filler fact number 0" in prompt
    assert "facts are not shown" in prompt


async def test_while_under_the_limit_everything_is_sent(memory):
    for number in range(3):
        memory.remember(f"fact {number}")
    await memory.on_heard("anything")
    first = memory.prompt_context()
    await memory.on_heard("something else entirely")
    assert memory.prompt_context() == first


async def test_project_memories_show_only_in_their_project(memory):
    await memory.on_project({"name": "Thesis", "files": []})
    saved = await memory.remember_tool({"fact": "the deadline is in May", "for_project": True})
    assert not saved.is_error
    assert "(project Thesis) the deadline is in May" in memory.prompt_context()
    await memory.on_project(None)
    assert "deadline" not in memory.prompt_context()
    refused = await memory.remember_tool({"fact": "x", "for_project": True})
    assert refused.is_error


async def test_a_pin_and_the_history_survive_tidying(memory):
    memory.remember("my sister is Ana")
    memory.remember("Ana lives in Cluj")
    one, two = [row["id"] for row in memory.memories()]
    pin(memory.ctx.store, one, True)
    memory.merge([one, two], "my sister Ana lives in Cluj", time.time())
    merged = memory.memories()[0]
    assert merged["source"] == "tidied" and merged["id"] in pinned(memory.ctx.store)
    memory.put_back(merged["id"])
    back = memory.memories()
    assert [(row["id"], row["source"]) for row in back] == [(one, "said"), (two, "said")]


async def test_the_reply_never_waits_for_the_folder(memory, tmp_path, monkeypatch):
    memory.ctx.settings.set("folder", str(tmp_path))
    looked = []
    monkeypatch.setattr(folder, "memory_file", lambda path: looked.append(path))
    memory.remember("my sister is Ana")
    memory.prompt_context()
    assert looked == []
    await memory.sync_folder()
    assert str(tmp_path) in looked
