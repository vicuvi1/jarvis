import asyncio
import os
import time

import pytest

from core.db import connect
from core.paths import PLUGINS_DIR
from core.plugin_manager import PluginManager
from core.settings import Settings
from plugins.memory import folder


@pytest.fixture
async def memory(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    manager = PluginManager(Settings(db), db, plugins_dir=PLUGINS_DIR, data_dir=tmp_path / "d")
    await manager.load_all()
    plugin = manager.plugins["memory"].plugin
    yield plugin
    await manager.teardown_all()
    db.close()


def texts(memory):
    return [text for _, _, text in memory.facts()]


def edit(path, text):
    path.write_text(text, encoding="utf-8")
    later = time.time() + 5
    os.utime(path, (later, later))


async def test_facts_go_to_the_folder(memory, tmp_path):
    vault = tmp_path / "vault" / "Jarvis"
    (tmp_path / "vault").mkdir()
    memory.remember("my sister is Ana")
    memory.remember("my bank password is hunter2")
    memory.ctx.settings.set("folder", str(vault))
    await memory.sync_folder()
    written = (vault / folder.FILE_NAME).read_text(encoding="utf-8")
    assert "- my sister is Ana" in written
    assert "hunter2" not in written


async def test_edits_in_obsidian_come_back(memory, tmp_path):
    memory.ctx.settings.set("folder", str(tmp_path))
    memory.remember("my sister is Ana")
    await memory.sync_folder()
    edit(tmp_path / folder.FILE_NAME, "# About me\n\n- I live in Chișinău\n- I like 21 degrees.\n")
    await memory.sync_folder()
    assert texts(memory) == ["I live in Chișinău",
                             "I like 21 degrees"]


async def test_a_new_fact_survives_an_older_file(memory, tmp_path):
    memory.ctx.settings.set("folder", str(tmp_path))
    memory.remember("my sister is Ana")
    await memory.sync_folder()
    path = tmp_path / folder.FILE_NAME
    edit(path, "- my sister is Ana\n- my brother is Ion\n")
    await asyncio.sleep(0.01)
    memory.remember("I play chess")
    await memory.sync_folder()
    assert sorted(texts(memory)) == ["I play chess", "my brother is Ion", "my sister is Ana"]
    assert "- I play chess" in path.read_text(encoding="utf-8")


async def test_an_existing_file_is_merged_on_first_connect(memory, tmp_path):
    (tmp_path / folder.FILE_NAME).write_text("- I study cybersecurity\n", encoding="utf-8")
    memory.remember("my sister is Ana")
    memory.ctx.settings.set("folder", str(tmp_path))
    await memory.sync_folder()
    assert sorted(texts(memory)) == ["I study cybersecurity", "my sister is Ana"]


async def test_unreachable_folder_does_nothing(memory, tmp_path):
    memory.ctx.settings.set("folder", str(tmp_path / "no" / "such" / "drive"))
    memory.remember("my sister is Ana")
    await memory.sync_folder()
    assert memory.prompt_context()
    assert not (tmp_path / "no").exists()


def test_reading_the_file():
    text = "---\nupdated: x\n---\n# About me\nintro\n- one.\n* two\n- [ ] three\n- ONE\n-\n"
    assert folder.facts_in(text, 300) == ["one", "two", "three"]


def bullets(path):
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("- ")]


async def test_a_file_without_facts_removes_nothing(memory, tmp_path):
    memory.ctx.settings.set("folder", str(tmp_path))
    for fact in ("my sister is Ana", "I live in Cluj", "I like tea"):
        memory.remember(fact)
    await memory.sync_folder()
    path = tmp_path / folder.FILE_NAME
    edit(path, path.read_text(encoding="utf-8").replace("- ", "1. "))
    await memory.sync_folder()
    assert texts(memory) == ["my sister is Ana", "I live in Cluj", "I like tea"]
    edit(path, "")
    await memory.sync_folder()
    assert texts(memory) == ["my sister is Ana", "I live in Cluj", "I like tea"]
    assert len(bullets(path)) == 3


async def test_most_lines_gone_at_once_can_be_put_back(memory, tmp_path):
    memory.ctx.settings.set("folder", str(tmp_path))
    for fact in ("my sister is Ana", "I live in Cluj", "I like tea", "my dog is Rex"):
        memory.remember(fact)
    memory.remember("I promised Alex the slides", kind="commitment", subject="Alex", due="2026-12-30")
    await memory.sync_folder()
    path = tmp_path / folder.FILE_NAME
    edit(path, "- my sister is Ana\n")
    await memory.sync_folder()
    assert texts(memory) == ["my sister is Ana"]
    assert memory.tidied() == [{"id": 0, "ts": memory.tidied()[0]["ts"], "text": "Removed in About me.md",
                                "was": ["I live in Cluj", "I like tea", "my dog is Rex",
                                        "I promised Alex the slides"]}]
    memory.put_back(0)
    edit(path, "- my sister is Ana\n- I play chess\n")
    await memory.sync_folder()
    assert texts(memory) == ["my sister is Ana", "I live in Cluj", "I like tea", "my dog is Rex",
                             "I promised Alex the slides", "I play chess"]
    assert [row["due"] for row in memory.commitments()] == ["2026-12-30"]
    assert memory.tidied() == [] and len(bullets(path)) == 6


async def test_one_deleted_line_is_simply_forgotten(memory, tmp_path):
    memory.ctx.settings.set("folder", str(tmp_path))
    for fact in ("my sister is Ana", "I live in Cluj", "I like tea"):
        memory.remember(fact)
    await memory.sync_folder()
    edit(tmp_path / folder.FILE_NAME, "- my sister is Ana\n- I like tea\n")
    await memory.sync_folder()
    assert texts(memory) == ["my sister is Ana", "I like tea"] and memory.tidied() == []


async def test_a_changed_line_changes_its_own_memory(memory, tmp_path):
    memory.ctx.settings.set("folder", str(tmp_path))
    memory.remember("I promised Alex the slides", kind="commitment", subject="Alex", due="2026-12-30")
    memory.remember("use the blue design", kind="decision", project="Thesis")
    await memory.sync_folder()
    path = tmp_path / folder.FILE_NAME
    edit(path, path.read_text(encoding="utf-8").replace("the slides", "the final slides")
         .replace("use the blue", "Use the Blue"))
    await memory.sync_folder()
    assert [(row["id"], row["kind"], row["subject"], row["due"], row["project"], row["source"], row["text"])
            for row in memory.memories()] == [
        (1, "commitment", "Alex", "2026-12-30", None, "said", "I promised Alex the final slides"),
        (2, "decision", "", None, "Thesis", "said", "Use the Blue design")]
    assert bullets(path) == ["- I promised Alex the final slides", "- Use the Blue design"]


async def test_a_line_added_in_the_file_can_be_deleted_there(memory, tmp_path):
    memory.ctx.settings.set("folder", str(tmp_path))
    memory.remember("my sister is Ana")
    await memory.sync_folder()
    path = tmp_path / folder.FILE_NAME
    edit(path, "- my sister is Ana\n- I live in Cluj\n")
    await memory.sync_folder()
    assert texts(memory) == ["my sister is Ana", "I live in Cluj"]
    edit(path, "- my sister is Ana\n")
    os.utime(path, (time.time() + 10, time.time() + 10))
    await memory.sync_folder()
    assert texts(memory) == ["my sister is Ana"] and bullets(path) == ["- my sister is Ana"]


async def test_a_file_in_another_encoding_is_left_alone(memory, tmp_path):
    memory.ctx.settings.set("folder", str(tmp_path))
    memory.remember("my sister is Ana")
    await memory.sync_folder()
    path = tmp_path / folder.FILE_NAME
    saved = "- soția mea e Ana\n".encode("utf-16")
    path.write_bytes(saved)
    await memory.sync_folder()
    assert texts(memory) == ["my sister is Ana"] and path.read_bytes() == saved
    assert "UTF-8" in memory.folder_problem


async def test_put_back_after_the_tidied_fact_was_forgotten(memory):
    memory.remember("my sister is Ana")
    memory.remember("my sister Ana lives in Cluj")
    memory.merge([1, 2], "my sister Ana lives in Cluj", time.time())
    memory.forget(3)
    memory.remember("I like tea")
    assert memory.tidied() == []
    memory.put_back(3)
    assert texts(memory) == ["I like tea"]


async def test_put_back_when_an_old_number_is_taken(memory):
    memory.remember("my sister is Ana")
    memory.remember("I like tea")
    memory.merge([1, 2], "my sister Ana likes tea", time.time())
    memory.ctx.store.execute("INSERT INTO memories (id, text, created, updated) VALUES (2, 'my dog is Rex', 1, 1)")
    memory.put_back(3)
    assert sorted(texts(memory)) == ["I like tea", "my dog is Rex", "my sister is Ana"]


async def test_removed_lines_are_kept_for_a_month(memory):
    for days in (31, 1):
        memory.ctx.store.execute("INSERT INTO old_facts VALUES (1, 1, ?, 0, ?, NULL)",
                                 (f"gone {days} days ago", time.time() - days * 86400))
    await memory.teardown()
    await memory.setup()
    assert [change["was"] for change in memory.tidied()] == [["gone 1 days ago"]]
