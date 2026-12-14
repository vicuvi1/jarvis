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
    memory.remember("my api key is sk-abcdefghijklmnop")
    await memory.sync_folder()
    edit(tmp_path / folder.FILE_NAME, "# About me\n\n- I live in Chișinău\n- I like 21 degrees.\n")
    await memory.sync_folder()
    assert texts(memory) == ["my api key is sk-abcdefghijklmnop", "I live in Chișinău",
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
