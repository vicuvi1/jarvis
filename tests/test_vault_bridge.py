"""The bridge from the user's notes: one click picks the vault, Jarvis gets its own folder in it,
and a line marked #jarvis in any note is offered as a memory, saved only with a yes."""
import os
import time
from types import SimpleNamespace

import pytest

from brain.confirm import ConfirmGate
from brain.router import Router
from core.db import connect
from core.paths import PLUGINS_DIR
from core.plugin_manager import PluginManager
from core.settings import Settings
from plugins.memory import folder
from tests.test_desktop_app import make_app


@pytest.fixture
async def jarvis(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    manager = PluginManager(Settings(db), db, plugins_dir=PLUGINS_DIR, data_dir=tmp_path / "d")
    await manager.load_all()
    announced = []

    async def on_announce(text):
        announced.append(text)

    manager.bus.subscribe("announce", on_announce)
    vault = tmp_path / "vault"
    vault.mkdir()
    await manager.update_setting("knowledge", "vault_folder", str(vault))
    memory = manager.plugins["memory"].plugin
    yield SimpleNamespace(memory=memory, vault=vault, announced=announced, router=Router(manager, ConfirmGate()))
    await manager.teardown_all()
    db.close()


def note(vault, name, text, later=0):
    path = vault / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    stamp = time.time() + later
    os.utime(path, (stamp, stamp))


def waiting(jarvis):
    return [text for _, text in jarvis.memory.suggestions()]


def saved(jarvis):
    return [text for _, _, text in jarvis.memory.facts()]


def test_a_tagged_line_is_the_fact_without_the_tag():
    text = ("# Family\n- My sister Ana lives in Cluj. #jarvis\n- she likes tea\n"
            "> #Jarvis I prefer 24-hour time\nsee https://example.com/#jarvis and #jarvis-ideas, #jarvis/todo\n")
    assert folder.tagged_facts(text, 300) == ["My sister Ana lives in Cluj", "I prefer 24-hour time"]


def test_a_tag_alone_on_a_line_means_the_whole_note():
    text = "#jarvis\n\n# About my car\nsome words\n- my car is a blue Golf\n- its service is due in May\n"
    assert folder.tagged_facts(text, 300) == ["my car is a blue Golf", "its service is due in May"]


async def test_a_tagged_line_waits_for_a_yes(jarvis):
    note(jarvis.vault, "People/Ana.md", "Ana\n- my sister Ana lives in Cluj #jarvis\n- not for Jarvis\n")
    await jarvis.memory.read_tags()
    assert waiting(jarvis) == ["my sister Ana lives in Cluj"] and saved(jarvis) == []
    assert jarvis.announced == ["I found one thing you marked for me in your notes. Say: review memories."]
    await jarvis.router.answer("save all")
    assert saved(jarvis) == ["my sister Ana lives in Cluj"]
    await jarvis.memory.read_tags()
    assert waiting(jarvis) == [] and len(jarvis.announced) == 1


async def test_a_skipped_line_does_not_come_back(jarvis):
    note(jarvis.vault, "a.md", "I like 21 degrees #jarvis\n")
    await jarvis.memory.read_tags()
    await jarvis.router.answer("skip all")
    note(jarvis.vault, "a.md", "I like 21 degrees #jarvis\nand one more line\n", later=5)
    jarvis.memory.notes_read = 0.0
    await jarvis.memory.read_tags()
    assert waiting(jarvis) == [] and saved(jarvis) == []


async def test_only_a_changed_note_is_read_again(jarvis, monkeypatch):
    note(jarvis.vault, "a.md", "I like 21 degrees #jarvis\n")
    await jarvis.memory.read_tags()
    read = []
    real = folder.tagged_facts
    monkeypatch.setattr(folder, "tagged_facts", lambda text, limit: read.append(text) or real(text, limit))
    await jarvis.memory.read_tags()
    assert read == []
    note(jarvis.vault, "b.md", "my desk is in the attic #jarvis\n", later=5)
    await jarvis.memory.read_tags()
    assert len(read) == 1 and waiting(jarvis) == ["I like 21 degrees", "my desk is in the attic"]


async def test_secrets_hidden_folders_and_jarviss_own_file_are_left_out(jarvis):
    note(jarvis.vault, "bank.md", "my bank password is hunter2 #jarvis\n")
    note(jarvis.vault, ".trash/old.md", "I live in Paris #jarvis\n")
    note(jarvis.vault, "Jarvis/About me.md", folder.as_markdown(["a fact"], time.time()))
    note(jarvis.vault, "list.txt", "I own a boat #jarvis\n")
    await jarvis.memory.read_tags()
    assert waiting(jarvis) == [] and jarvis.announced == []


async def test_more_than_five_wait_their_turn(jarvis):
    note(jarvis.vault, "many.md", "".join(f"- fact number {word} #jarvis\n" for word in
                                           ("one", "two", "three", "four", "five", "six", "seven")))
    await jarvis.memory.read_tags()
    assert len(waiting(jarvis)) == 5
    await jarvis.router.answer("save all")
    await jarvis.memory.read_tags()
    assert waiting(jarvis) == ["fact number six", "fact number seven"]
    assert jarvis.announced[-1].startswith("I found two things")


async def test_nothing_is_read_in_private_chat(jarvis):
    note(jarvis.vault, "a.md", "I like 21 degrees #jarvis\n")
    jarvis.memory.ctx.is_private = lambda: True
    await jarvis.memory.read_tags()
    assert waiting(jarvis) == []


async def test_notes_are_never_changed(jarvis):
    text = "- my sister Ana lives in Cluj #jarvis\n"
    note(jarvis.vault, "a.md", text)
    await jarvis.memory.read_tags()
    await jarvis.router.answer("save all")
    assert (jarvis.vault / "a.md").read_text(encoding="utf-8") == text


def test_one_click_sets_the_vault_and_makes_jarviss_folder(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    app.manager = PluginManager(app.settings, app.db, data_dir=tmp_path / "d")
    app.manager.discover()
    vault = tmp_path / "My vault"
    vault.mkdir()
    picked = [(str(vault),), None]
    app.window = SimpleNamespace(create_file_dialog=lambda kind: picked.pop(0))
    chosen = app.prefs.do("choose_vault")
    own = vault / "Jarvis"
    assert chosen == {"vault": str(vault), "folder": str(own), "error": ""} and own.is_dir()
    assert app.settings.get("plugin.knowledge.vault_folder") == str(vault)
    assert app.settings.get("plugin.memory.folder") == str(own)
    assert app.prefs.do("choose_vault") == {}
    assert "vault_folder" not in app.prefs.settings_data()["plugins"]["knowledge"]


def test_the_button_fills_both_folders_on_the_settings_page():
    playwright_api = pytest.importorskip("playwright.sync_api")
    from scripts.ui_tour import answers
    from tests.desktop_page import chromium, open_page

    chosen = {"vault": "D:\\Notes", "folder": "D:\\Notes\\Jarvis", "error": ""}
    with playwright_api.sync_playwright() as playwright:
        browser = chromium(playwright)
        page, errors = open_page(browser, width=1440, height=900, answers=answers() | {"prefs.choose_vault": chosen})
        page.evaluate("openPlugins.add('memory'); openPlugins.add('knowledge'); openSettings('plugins')")
        page.locator("#plugin-memory button", has_text="Choose your Obsidian vault").click()
        page.wait_for_function("document.querySelector('#plugin-memory [data-key=folder] input').value === 'D:\\\\Notes\\\\Jarvis'")
        assert page.locator("#plugin-knowledge [data-key=vault_folder] input").input_value() == "D:\\Notes"
        assert "Jarvis now works in" in page.locator("body").inner_text()
        assert not errors
        browser.close()
