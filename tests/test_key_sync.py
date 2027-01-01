"""The same API keys on all of the user's PCs (ui/key_sync.py): two pretend PCs with a folder in common."""
import json
from contextlib import contextmanager
from types import SimpleNamespace

import keyring
import pytest
from playwright.sync_api import expect

from core import providers
from core.db import connect
from core.secrets import Secrets
from core.settings import CARTESIA_KEY, CLAUDE_KEY, VOICE_KEYS, Settings
from tests.conftest import MemoryKeyring
from tests.desktop_page import open_page
from tests.test_one_design import browser  # noqa: F401
from ui import key_sync
from ui.key_sync import PLUGIN_KEYS, STAYS, KeySync
from voice import cartesia, letters

WORDS = "horse-battery-7"
GROK = {"name": "Grok", "base_url": "https://api.x.ai/v1", "model": "grok-5", "key": "xai-secret-1"}


class Pc:
    """One PC: its own keyring, settings and counts."""

    def __init__(self, name, folder, home, monkeypatch):
        home.mkdir()
        self.name, self.home, self.monkeypatch, self.ring = name, home, monkeypatch, MemoryKeyring()
        self.settings = Settings(connect(home / "jarvis.db"))
        self.restarts, self.sent, self.plugin_settings = [], [], []
        self.app = SimpleNamespace(
            settings=self.settings, api_key=None, engine=SimpleNamespace(status="idle"), send=self.sent.append,
            restart_engine=lambda: self.restarts.append(1), set_plugin_setting=self.set_plugin_setting,
            manager=SimpleNamespace(plugins={plugin: None for plugin, _ in PLUGIN_KEYS}))
        self.keys = KeySync(self.app, lambda: folder)

    def set_plugin_setting(self, plugin, key, value):
        Secrets(plugin).set(key, value) if value else Secrets(plugin).delete(key)
        return {"error": None}

    @contextmanager
    def here(self):
        """Everything in the block happens on this PC."""
        with self.monkeypatch.context() as patch:
            patch.setattr(key_sync, "this_pc", lambda: self.name)
            patch.setattr(letters, "FILE", self.home / "letters.json")
            patch.setattr(cartesia, "FILE", self.home / "cartesia.json")
            before = keyring.get_keyring()
            keyring.set_keyring(self.ring)
            yield
            keyring.set_keyring(before)

    def look(self):
        with self.here():
            return self.keys.look()

    def key(self, name, owner="app"):
        with self.here():
            return Secrets(owner).get(name)

    def save(self, name, value, owner="app"):
        with self.here():
            Secrets(owner).set(name, value) if value else Secrets(owner).delete(name)


@pytest.fixture
def pcs(tmp_path, monkeypatch):
    for name in (CLAUDE_KEY, *VOICE_KEYS.values()):
        monkeypatch.delenv(name, raising=False)
    shared = tmp_path / "shared"
    return [Pc(name, shared, tmp_path / name, monkeypatch) for name in ("Desktop", "Laptop")]


def switch_on(pc, password=WORDS):
    with pc.here():
        return pc.keys.switch_on(password)


def test_a_key_saved_on_one_pc_is_on_the_other(pcs, tmp_path):
    desktop, laptop = pcs
    desktop.save(CLAUDE_KEY, "sk-ant-desktop")
    desktop.save("token", "todo-1", "todo")
    with desktop.here():
        grok = providers.add(desktop.settings, GROK)
    laptop.save(CARTESIA_KEY, "sk_car_laptop")
    assert switch_on(desktop) == "" and switch_on(laptop) == ""
    assert laptop.key(CLAUDE_KEY) == "sk-ant-desktop" == laptop.app.api_key and laptop.restarts == [1]
    assert laptop.key("token", "todo") == "todo-1"
    assert laptop.settings.get("providers") == [grok] and laptop.key(f"provider.{grok['id']}") == "xai-secret-1"
    assert laptop.sent == [{"type": "keys_synced", "count": 3}]
    assert desktop.look() == "" and desktop.key(CARTESIA_KEY) == "sk_car_laptop" and not desktop.restarts, "no voice in its order uses it"

    texts = "".join(path.read_text() for path in (tmp_path / "shared").iterdir())
    for secret in ("sk-ant", "todo-1", "xai", "sk_car", "Grok", WORDS):
        assert secret not in texts
    with laptop.here():
        state = laptop.keys.state()
    assert state["on"] and state["count"] == 4 and [(one["pc"], one["opens"]) for one in state["others"]] == [("Desktop", True)]
    assert "sk-ant" not in json.dumps(laptop.settings.get(key_sync.KNOWN))


def test_the_newest_change_counts_on_both(pcs):
    desktop, laptop = pcs
    desktop.save(CLAUDE_KEY, "sk-ant-1")
    with desktop.here():
        grok = providers.add(desktop.settings, GROK)
        spare = providers.add(desktop.settings, GROK | {"name": "Kimi", "key": "kimi-1", "base_url": "https://api.moonshot.ai/v1"})
    switch_on(desktop), switch_on(laptop)
    laptop.save(CLAUDE_KEY, "sk-ant-2")
    laptop.look(), desktop.look()
    assert desktop.key(CLAUDE_KEY) == "sk-ant-2"
    with desktop.here():
        providers.replace_key(desktop.settings, grok["id"], "xai-secret-2")
        providers.disconnect(desktop.settings, spare["id"])
    desktop.save(CLAUDE_KEY, None)
    desktop.look(), laptop.look()
    assert laptop.key(CLAUDE_KEY) is None and laptop.key(f"provider.{grok['id']}") == "xai-secret-2"
    assert laptop.settings.get("providers") == [grok] and laptop.key(f"provider.{spare['id']}") is None
    desktop.look(), laptop.look(), desktop.look()
    assert desktop.key(CLAUDE_KEY) is None and desktop.settings.get("providers") == [grok], "what was removed doesn't come back"


def test_a_model_in_use_is_not_taken_away_from_the_other_pc(pcs):
    desktop, laptop = pcs
    with desktop.here():
        grok = providers.add(desktop.settings, GROK)
    switch_on(desktop), switch_on(laptop)
    laptop.settings.set("brain", grok["id"])
    with desktop.here():
        providers.disconnect(desktop.settings, grok["id"])
    desktop.look()
    for _ in range(2):
        laptop.look(), desktop.look()
    assert laptop.settings.get("providers") == [grok] and laptop.key(f"provider.{grok['id']}") == "xai-secret-1"
    assert desktop.settings.get("providers") == []


def test_both_had_a_key_already(pcs):
    desktop, laptop = pcs
    desktop.save(CLAUDE_KEY, "sk-ant-desktop")
    laptop.save(CLAUDE_KEY, "sk-ant-laptop")
    switch_on(desktop), switch_on(laptop), desktop.look()
    assert laptop.key(CLAUDE_KEY) == desktop.key(CLAUDE_KEY) == "sk-ant-desktop"


def test_it_waits_until_nobody_talks(pcs):
    desktop, laptop = pcs
    switch_on(desktop), switch_on(laptop)
    desktop.save(CLAUDE_KEY, "sk-ant-new")
    desktop.look()
    laptop.app.engine.status = "speaking"
    laptop.look()
    assert laptop.key(CLAUDE_KEY) is None and not laptop.restarts
    laptop.app.engine.status = "idle"
    laptop.look()
    assert laptop.key(CLAUDE_KEY) == "sk-ant-new" and laptop.restarts == [1]


def test_the_password(pcs, tmp_path):
    desktop, laptop = pcs
    desktop.save(CLAUDE_KEY, "sk-ant-1")
    assert "at least" in switch_on(desktop, "short") and not (tmp_path / "shared").exists()
    suggested = key_sync.new_password()
    assert len(suggested) == 19 and suggested != key_sync.new_password() and switch_on(desktop, suggested) == ""
    assert "isn't the password from Desktop" in switch_on(laptop, "something else") and laptop.key(CLAUDE_KEY) is None
    with laptop.here():
        assert not laptop.keys.state()["on"]
    assert switch_on(laptop, f" {suggested} ") == "" and laptop.key(CLAUDE_KEY) == "sk-ant-1"
    with laptop.here():
        assert laptop.keys.switch_off() == ""
    assert laptop.key(CLAUDE_KEY) == "sk-ant-1" and [path.name for path in (tmp_path / "shared").iterdir()] == ["Jarvis keys of Desktop.json"]
    (tmp_path / "shared" / "Jarvis keys of Old.json").write_text("{broken")
    assert desktop.look() == "", "a broken file costs nothing"


def test_two_pcs_share_one_free_amount(pcs):
    desktop, laptop = pcs
    switch_on(desktop), switch_on(laptop)
    almost = int(letters.FREE["azure"] * 0.94)
    with desktop.here():
        assert letters.take("azure", "x" * almost) and cartesia.take("x" * 18_500)
        desktop.keys.written_at = 0
        desktop.keys.look()
    with laptop.here():
        assert letters.fits("azure", "x" * 9000) and cartesia.fits("x" * 900)
        laptop.keys.look()
        assert not letters.take("azure", "x" * 9000) and not cartesia.take("x" * 900)
        assert letters.card("azure")["used"] == almost and cartesia.credits()["used"] == 18_500
        assert letters.spoken().get("azure", {"letters": 0})["letters"] == 0, "each PC tells only its own"
    for file in (desktop.keys.folder()).iterdir():
        file.unlink()  # the other PC switched it off, or the cloud drive is away
    with laptop.here():
        laptop.keys.look()
        assert letters.card("azure")["used"] == almost and cartesia.credits()["used"] == 18_500, "they were used all the same"


def test_a_service_without_its_key_never_overwrites_the_key(pcs):
    """Settings went from PC to PC without keys: that PC has the service and no key for it."""
    desktop, laptop = pcs
    with desktop.here():
        grok = providers.add(desktop.settings, GROK)
    laptop.settings.set("providers", [grok])
    switch_on(laptop), switch_on(desktop)
    laptop.look(), desktop.look()
    assert desktop.key(f"provider.{grok['id']}") == laptop.key(f"provider.{grok['id']}") == "xai-secret-1"
    assert not laptop.keys.fits(f"account.{grok['id']}", {"gone": False, "value": {"key": "no-key", "models": [grok]}})


def test_an_older_list_of_services_takes_no_key_away(pcs):
    desktop, laptop = pcs
    with desktop.here():
        grok = providers.add(desktop.settings, GROK)
    switch_on(desktop), switch_on(laptop)
    laptop.settings.set("providers", [])  # an older settings file was imported
    for _ in range(2):
        laptop.look(), desktop.look()
    assert desktop.settings.get("providers") == [grok] and desktop.key(f"provider.{grok['id']}") == "xai-secret-1"


def test_a_voice_comes_with_its_key(pcs):
    desktop, laptop = pcs
    desktop.save(VOICE_KEYS["azure"], "azure-1")
    desktop.settings.set("voice_room", {"azure": {"region": "northeurope", "voice": "en-US-AvaNeural", "voice_ro": "ro-RO-EmilNeural", "speed": 80}})
    switch_on(desktop), switch_on(laptop)
    assert laptop.settings.get("voice_room") == {"azure": {"region": "northeurope", "voice": "en-US-AvaNeural", "voice_ro": "ro-RO-EmilNeural"}}
    laptop.settings.set("voice_room", {"azure": {"region": "northeurope", "voice": "en-GB-SoniaNeural"}})
    desktop.save(VOICE_KEYS["azure"], "azure-2")
    desktop.settings.set("voice_room", {"azure": {"region": "westus", "voice": "en-US-AvaNeural"}})
    desktop.look(), laptop.look()
    assert laptop.settings.get("voice_room")["azure"] == {"region": "westus", "voice": "en-GB-SoniaNeural"}, "its own choice stays"


def test_another_folder_gets_the_file_and_the_old_one_keeps_none(pcs, tmp_path):
    desktop, _ = pcs
    desktop.save(CLAUDE_KEY, "sk-ant-1")
    folder = [tmp_path / "one"]
    desktop.keys.folder = lambda: folder[0]
    switch_on(desktop)
    with desktop.here():
        desktop.keys.leave_folder()
        folder[0] = tmp_path / "two"
        desktop.keys.look()
    assert not list((tmp_path / "one").iterdir()) and len(list((tmp_path / "two").iterdir())) == 1


def test_every_key_of_a_plugin_is_sorted(pcs):
    """A new plugin's key either goes to the other PC or stays: somebody decided it."""
    found = {(path.parent.name, key) for path in key_sync.Path("plugins").glob("*/plugin.json")
             for key, field in json.loads(path.read_text(encoding="utf-8"))["settings"].items() if field.get("secret")}
    assert found == {*PLUGIN_KEYS, *STAYS}


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_the_switch_in_settings(browser, theme):  # noqa: F811
    care = {"backup": {"on": True, "copy": "", "last": None, "suggested": []},
            "sync": {"folder": "G:\\My Drive\\Jarvis sync", "suggested": [], "pc": "Desktop", "others": []}}
    off = {"on": False, "others": [], "last": 0, "error": "", "suggested": "hq4m-7tzp-w3ke-9rcd", "count": 0}
    on = off | {"on": True, "count": 6, "others": [{"pc": "Laptop", "when": 1798761600, "opens": True}], "suggested": ""}
    page, errors = open_page(browser, answers={"prefs.care": care | {"keys": off}})
    page.evaluate("theme => document.body.classList.toggle('light', theme === 'light')", theme)
    page.evaluate("$('settings-button').click()")
    page.click('.settings-tabs [data-tab="models"]')
    page.click("#keys-everywhere")
    row = page.locator("#care-rows .setting", has_text="The same keys on all my PCs")
    expect(row.locator("input")).to_be_focused()
    row.get_by_text("Make one").click()
    assert row.locator("input").input_value() == off["suggested"]
    page.evaluate("care => { sampleAnswers['prefs.key_sync'] = care; }",
                  care | {"keys": off | {"error": "This isn't the password from Laptop. Type the one you chose there."}})
    row.get_by_text("Switch on").click()
    expect(row).to_contain_text("isn't the password from Laptop")
    for keys, words in ((on, "On. 6 keys, shared with Laptop."),
                        (on | {"others": [on["others"][0] | {"opens": False}]}, "Laptop uses another password")):
        page.evaluate("keys => renderCare({ ...sampleAnswers['prefs.care'], keys })", keys)
        expect(row).to_contain_text(words)
        assert row.evaluate("node => node.scrollWidth <= node.clientWidth")
    assert not errors
    page.close()
