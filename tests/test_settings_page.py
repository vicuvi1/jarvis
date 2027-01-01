"""The settings page: find a setting, what was changed, connections, modes and the night voice,
settings as a file, the first-start guide."""
import json
from datetime import datetime, time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from core import modes
from core.plugin import ToolResult
from core.plugin_manager import PluginManager
from core.settings import CLAUDE_KEY
from tests.test_desktop_app import make_app
from tests.test_first_plugins import jarvis, say  # noqa: F401
from ui.settings_tools import fits

ROOT = Path(__file__).parents[1]


@pytest.fixture
def app(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    app.manager = PluginManager(app.settings, app.db, data_dir=tmp_path / "d")
    app.manager.discover()
    monkeypatch.setattr("ui.settings_tools.made_folders", lambda documents: [tmp_path / "Jarvis"])
    return app


# What was changed

def test_only_what_differs_is_listed_and_can_be_put_back(app):
    assert app.prefs.do("changed") == []
    app.settings.set("graphics", "minimal")
    app.set_plugin_setting("tasks", "max_steps", 60)
    changed = app.prefs.do("changed")
    assert [(one["plugin"], one["key"], one["value"], one["default"]) for one in changed] == [
        ("", "graphics", "minimal", "balanced"), ("tasks", "max_steps", 60, 40)]
    assert len(app.prefs.do("reset", "", "graphics")) == 1
    assert app.prefs.do("reset", "tasks", "max_steps") == []
    app.prefs.do("reset", "", "keep_recordings")
    app.prefs.do("reset", "telegram", "token")


def test_a_secret_is_never_listed_or_saved(app, tmp_path):
    secret = next((name, key) for name, schema, _ in app.prefs.plugin_forms() for key, field in schema.items() if field.get("secret"))
    app.set_plugin_setting(*secret, "zqx-secret")
    assert not any(one["key"] == secret[1] and one["plugin"] == secret[0] for one in app.prefs.do("changed"))
    saved = app.prefs.do("export")
    assert "zqx-secret" not in (tmp_path / "Jarvis" / saved["name"]).read_text(encoding="utf-8")


# As a file

def test_settings_travel_in_a_file(app, tmp_path):
    app.settings.set("graphics", "minimal")
    app.settings.set("custom_words", "Ana")
    app.set_plugin_setting("tasks", "max_steps", 60)
    path = tmp_path / "Jarvis" / app.prefs.do("export")["name"]
    app.settings.set("graphics", "full")
    app.settings.set("custom_words", "")
    app.set_plugin_setting("tasks", "max_steps", 20)
    assert app.prefs.read_file(path) == {"count": 3}
    assert app.settings.get("graphics") == "minimal" and app.settings.get("custom_words") == "Ana"
    assert app.prefs.read_file(path) == {"count": 0}


def test_a_strange_file_changes_nothing(app, tmp_path):
    path = tmp_path / "x.json"
    for text in ("", "[]", "{}", json.dumps({"kind": "other", "app": {}, "plugins": {}, "enabled": {}})):
        path.write_text(text)
        assert app.prefs.read_file(path)["error"]
    path.write_text(json.dumps({"kind": "jarvis-settings", "enabled": {"nothing": True}, "plugins": {"tasks": {"max_steps": 9999, "x": 1}, "y": 3},
                                "app": {"graphics": 5, "keep_recordings": True, "unknown": 1, "barge_in": "yes"}}))
    assert app.prefs.read_file(path) == {"count": 0}
    assert app.settings.get("keep_recordings") is False, "a file can't switch recording on"


@pytest.mark.parametrize("value, default, good", [
    (True, False, True), (1, False, False), (True, 1, False), (2, 1.5, True), ("a", "b", True), ("a", ["b"], False), (3, None, True)])
def test_a_value_must_be_of_the_same_kind(value, default, good):
    assert fits(value, default) is good


# Connections

def test_connections_say_what_is_missing(app, monkeypatch):
    monkeypatch.setattr("ui.settings_tools.env_var", lambda name: "sk-ant-x" if name == CLAUDE_KEY else None)
    monkeypatch.setattr(app, "missing_setup", lambda: [{"plugin": "google", "text": "Sign in to Google"}])
    ready = SimpleNamespace(not_ready=lambda: None, problem=lambda: None)
    broken = SimpleNamespace(not_ready=lambda: None, problem=lambda: "Telegram refused the token.")
    monkeypatch.setattr(app, "plugin", {"google": ready, "weather": ready, "telegram": broken}.get)
    states = {one["key"]: (one["state"], one["text"]) for one in app.prefs.do("connections")}
    assert states["claude"] == ("untried", "Ready, not used yet") and states["weather"][0] == "untried" and states["todo"][0] == "off"
    assert states["google"] == ("missing", "Sign in to Google")
    assert states["telegram"] == ("trouble", "Telegram refused the token.")


def test_the_test_button_tells_the_truth(app, monkeypatch):
    results = [ToolResult("Nothing today."), ToolResult("Google is offline.\nmore", is_error=True)]
    app.engine = SimpleNamespace(run=lambda wanted: wanted)
    monkeypatch.setattr(app, "plugin", lambda name: object())
    monkeypatch.setattr(app.manager, "run_tool", lambda name, args: results.pop(0))
    assert app.prefs.do("test", "google") == {"ok": True, "text": "It works."}
    assert app.prefs.do("test", "google") == {"ok": False, "text": "Google is offline."}


# Modes

def test_normal_puts_everything_back_even_after_two_modes(app):
    settings = app.settings
    settings.set("alerts_voice", "off")
    assert modes.switch(settings, "study") == {"quiet": True, "protocol": ""}
    modes.switch(settings, "night")
    assert (settings.get("voice_volume"), settings.get("short_answers"), settings.get("mode")) == (35, True, "night")
    modes.switch(settings, "normal")
    assert (settings.get("voice_volume"), settings.get("short_answers"), settings.get("alerts_voice")) == (100, False, "off")


def test_a_mode_only_takes_values_that_exist(app):
    modes.save(app.settings, "work", {"quiet": "yes", "volume": 500, "alerts_voice": "loud", "protocol": "  study  ", "x": 1})
    modes.save(app.settings, "party", {})
    assert modes.all_modes(app.settings)["work"] == modes.FIRST["work"] | {"volume": 100, "protocol": "study"}
    assert set(modes.all_modes(app.settings)) == {"work", "study", "night"}


async def test_the_app_does_what_the_mode_says(app, monkeypatch):
    done = []
    watchers = SimpleNamespace(set_do_not_disturb=lambda secs: done.append(("quiet", secs)))
    protocols = SimpleNamespace(find=lambda name: {"name": name}, start=lambda name, by: done.append((name, by)))
    monkeypatch.setattr(app, "plugin", {"watchers": watchers, "protocols": protocols}.get)
    modes.save(app.settings, "study", {"protocol": "study"})
    event = {"name": "study", "done": False}
    await app.on_mode(event)
    assert done == [("quiet", float("inf")), ("study", "mode")] and event["done"]
    await app.on_mode({"name": "normal"})
    assert done[2:] == [("quiet", None)]
    await app.on_mode({"name": "work"})
    await app.on_mode({"name": "normal"})
    assert len(done) == 3, "quiet the user asked for by itself stays"


async def test_modes_by_voice(jarvis):  # noqa: F811
    asked = []

    async def app_does_it(event):
        asked.append(event["name"])
        event["done"] = True

    jarvis.manager.bus.subscribe("mode", app_does_it)
    assert await say(jarvis, "Study mode") == "Study mode is on."
    assert await say(jarvis, "Switch to night mode please") == "Night mode is on."
    assert await say(jarvis, "Turn off night mode") == "Back to normal."
    assert await say(jarvis, "Normal mode") == "Back to normal."
    assert asked == ["study", "night", "normal", "normal"]
    assert (await jarvis.manager.run_tool("modes__switch", {"mode": "party"})).is_error


async def test_the_night_voice_begins_and_ends_by_itself(jarvis):  # noqa: F811
    plugin, told = jarvis.manager.plugins["modes"].plugin, []

    async def engine(event):
        told.append(event["volume"])

    jarvis.manager.bus.subscribe("night_voice", engine)
    late, noon = datetime(2026, 12, 24, 23, 0), datetime(2026, 12, 24, 12, 0)
    assert not plugin.is_night(late) and plugin.prompt_context() == ""
    plugin.ctx.settings.set("night_voice", True)
    assert plugin.is_night(late) and plugin.is_night(datetime(2026, 12, 24, 6, 59)) and not plugin.is_night(noon)
    plugin.is_night = lambda now=None: True
    await plugin.look()
    await plugin.look()
    assert "one short sentence" in plugin.prompt_context()
    plugin.is_night = lambda now=None: False
    await plugin.look()
    assert told == [40, None]


def test_hours_over_midnight():
    from plugins.modes.plugin import between, clock

    assert clock("22:30") == time(22, 30) and clock("late") is None
    assert between(time(1), time(22), time(7)) and not between(time(8), time(22), time(7))
    assert between(time(9), time(8), time(10)) and not between(time(10), time(8), time(10))


async def test_a_quieter_voice_changes_only_jarviss_own_sound(monkeypatch):
    from pipecat.frames.frames import OutputAudioRawFrame, TTSAudioRawFrame
    from pipecat.transports.local.audio import LocalAudioOutputTransport

    from voice.echo import EchoCancellingOutput

    output = EchoCancellingOutput.__new__(EchoCancellingOutput)
    heard = []
    output.echo = SimpleNamespace(played=lambda audio, rate: heard.append(audio))
    output.volume, output.on_first_write, output.last_write, output.on_level, output.on_gap = 0.5, None, None, None, None

    async def written(self, frame):
        heard.append(frame.audio)
        return True

    monkeypatch.setattr(LocalAudioOutputTransport, "write_audio_frame", written)
    sound = np.array([1000, -2000], dtype=np.int16).tobytes()
    await output.write_audio_frame(TTSAudioRawFrame(sound, 16000, 1))
    assert [np.frombuffer(one, np.int16).tolist() for one in heard] == [[500, -1000]] * 2, "the echo canceller hears the same"
    await output.write_audio_frame(OutputAudioRawFrame(sound, 16000, 1))
    assert heard[-1] == sound


# The first start

def test_only_a_new_profile_gets_the_guide_and_still_records_nothing(tmp_path, monkeypatch):
    new = make_app(tmp_path, monkeypatch)
    assert new.settings.get("guide_done") is False and new.settings.get("keep_recordings") is False
    new.prefs.do("guide_done")
    assert new.settings.get("guide_done") is True
    new.db.close()
    again = make_app(tmp_path, monkeypatch)
    assert again.settings.get("guide_done") is True


# Models and API keys (round 4 / 01)

DUMMY = "sk-dummy-ROUND4-0123456789abcdef"
OPENROUTER = {"name": "OpenRouter", "base_url": "https://openrouter.ai/api/v1", "model": "vendor/text-model", "key": DUMMY}


@pytest.fixture
def vault(monkeypatch):
    import keyring

    from tests.conftest import MemoryKeyring

    before = keyring.get_keyring()
    keyring.set_keyring(MemoryKeyring())
    for name in (CLAUDE_KEY, "DEEPGRAM_API_KEY", "OPENAI_API_KEY", "CARTESIA_API_KEY", "TTS_ENGINE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("core.settings.winreg", None)
    yield keyring.get_keyring()
    keyring.set_keyring(before)


def test_the_dummy_key_is_in_the_keyring_and_nowhere_else(app, vault, tmp_path):
    """One key for two models, changed once, and never in what the page gets, the settings, the log, a backup,
    the settings file or the report for Claude."""
    import zipfile

    from loguru import logger

    from core.backup import make_backup
    from ui import broken

    log = tmp_path / "jarvis.log"
    sink = logger.add(log, level="DEBUG")
    app.restart_engine = lambda: None
    seen = [app.add_provider(OPENROUTER)]
    first = seen[0]["providers"][0]["id"]
    seen.append(app.add_provider({"account": first, "model": "vendor/vision-model"}))
    seen.append(app.add_provider({"account": first, "model": " "}))  # a wrong form
    assert seen[-1]["error"] and len(seen[-1]["providers"]) == 2
    seen.append(app.replace_provider_key(first, DUMMY + "-second"))
    seen.append(app.replace_provider_key(first, ""))
    assert seen[-1]["error"] == "Paste the new key."
    seen.append(app.provider_list())
    [account] = seen[-1]["accounts"]
    assert account["has_key"] and [one["used_for"] for one in account["models"]] == [[], []]
    assert set(vault.passwords) == {("jarvis", f"app.provider.{first}")}
    assert vault.passwords[("jarvis", f"app.provider.{first}")] == DUMMY + "-second"

    logger.error("Something else went wrong")
    logger.remove(sink)
    app.db.commit()
    backup = make_backup(app.db, tmp_path / "d", tmp_path / "backups")
    with zipfile.ZipFile(backup) as archive:
        packed = b"".join(archive.read(name) for name in archive.namelist())
    places = {
        "what the page gets": json.dumps(seen), "settings": json.dumps(app.settings.all()),
        "the settings file": json.dumps(app.prefs.settings_data()), "the services list": json.dumps(app.prefs.do("services")),
        "the log": log.read_text(encoding="utf-8"), "the database": (tmp_path / "jarvis.db").read_bytes().decode("latin-1"),
        "the backup": packed.decode("latin-1"),
        "the report for Claude": broken.report("The voice part stopped", app.settings, [], log),
    }
    for place, text in places.items():
        assert "sk-dummy" not in text, place


def test_removing_a_model_first_says_what_it_changes(app, vault):
    app.restart_engine = lambda: None
    listed = app.add_provider(OPENROUTER)
    first = listed["providers"][0]["id"]
    second = app.add_provider({"account": first, "model": "vendor/vision-model"})["providers"][1]["id"]
    app.settings.set("brain", first)
    app.settings.set("jobs_brain", first)
    asked = app.remove_provider(first)
    assert asked["affected"] == {"roles": ["brain", "jobs_brain"], "growth": []} and len(asked["providers"]) == 2
    assert app.settings.get("brain") == first, "nothing happened yet"
    half = app.remove_provider(first, {"brain": "claude"})
    assert half["error"].startswith("Choose who") and len(half["providers"]) == 2
    done = app.remove_provider(first, {"brain": second, "jobs_brain": "pause"})
    assert "affected" not in done and [one["id"] for one in done["providers"]] == [second]
    assert done["brain"] == second and done["jobs_brain"] == first, "paused, not handed to Claude"
    assert done["accounts"][0]["has_key"] and done["accounts"][0]["models"][0]["used_for"] == ["answers your questions"]

    last = app.disconnect_account(first)
    assert last["affected"]["roles"] == ["brain"]
    assert app.disconnect_account(first, {"brain": "claude"})["accounts"] == [] and vault.passwords == {}
    assert app.remove_provider("gone")["providers"] == []


def test_a_growth_job_that_used_a_removed_model_waits_and_is_never_handed_on(app, vault):
    from plugins.growth import models, reviewer

    listed = app.add_provider(OPENROUTER | {"price_in": "1", "price_out": "2"})
    provider = listed["providers"][0]
    watcher = SimpleNamespace(ctx=SimpleNamespace(store=app.db))  # Growth's own store, here the test's database
    models.create(watcher.ctx.store)
    reviewer.create(watcher.ctx.store)  # the reviewers' own tables (the service's listed prices), as the watcher makes them
    app.plugin = lambda name: SimpleNamespace(watcher=watcher) if name == "growth" else None
    route = next(one for one in models.routes(app.settings.all()) if one["provider"] == provider["id"])
    models.decide(watcher.ctx.store, app.settings.all(), 1.0, {"job": "code_review", "kind": "paid", "mark": route["mark"], "most": 0.5})
    before = (app.settings.get("brain"), app.settings.get("jobs_brain"), app.settings.get("tts_engine"), app.settings.get("stt"))
    assert app.provider_list()["accounts"][0]["models"][0]["used_for"] == ["Review Jarvis's code"]
    assert models.choice(watcher.ctx.store, "ui_review")["kind"] == "rules", "one reviewer's choice is not the other's"

    asked = app.remove_provider(provider["id"])
    assert asked["affected"] == {"roles": [], "growth": ["Review Jarvis's code"]} and len(asked["providers"]) == 1
    app.remove_provider(provider["id"], {})
    saved, route, blocked = models.current(watcher.ctx.store, app.settings.all(), "code_review")
    assert (saved["kind"], route, blocked) == ("paid", None, "gone"), "it waits for a new choice"
    with pytest.raises(models.Blocked):
        models.permit(app.db, watcher.ctx.store, app.settings.all(), 2.0, "code_review")
    assert before == (app.settings.get("brain"), app.settings.get("jobs_brain"), app.settings.get("tts_engine"), app.settings.get("stt"))


def test_the_list_of_services_says_where_each_key_really_is(app, vault, monkeypatch):
    app.add_provider(OPENROUTER)
    app.add_provider({"name": "Ollama (this PC)", "base_url": "http://localhost:11434/v1", "model": "llama3.2:3b"})
    monkeypatch.setenv("DEEPGRAM_API_KEY", "dg-from-the-environment")
    groups = {one["group"]: {row["name"]: row for row in one["rows"]} for one in app.prefs.do("services")}
    assert list(groups) == ["Chat models", "Speech recognition", "Speech output", "Integrations"]
    chat = groups["Chat models"]
    assert (chat["Claude"]["state"], chat["Claude"]["source"]) == ("missing", "No key yet")
    assert chat["OpenRouter"]["source"] == "Windows Credential Manager" and chat["OpenRouter"]["used"] == "Saved, not used for anything"
    assert (chat["Ollama (this PC)"]["state"], chat["Ollama (this PC)"]["kind"]) == ("none", "On this PC")
    deepgram = groups["Speech recognition"]["Deepgram"]
    assert deepgram["state"] == "ready" and deepgram["source"] == "Environment variable DEEPGRAM_API_KEY on this PC"
    assert not any("deepgram" in name.lower() for _, name in vault.passwords), "never copied into the vault"
    assert "dg-from-the-environment" not in json.dumps(app.prefs.do("services"))
    assert groups["Speech output"]["Cartesia"]["state"] == "missing" and groups["Speech output"]["Cartesia"]["source"] == "No key yet"
    assert groups["Speech output"]["Microsoft's online voices"]["used"] == "Speaks"
    assert groups["Integrations"]["Google Calendar and Gmail"]["kind"] == "Sign-in with Google (OAuth)"
    monkeypatch.setenv(CLAUDE_KEY, "sk-ant-from-the-environment")
    claude = app.prefs.do("services")[0]["rows"][0]
    assert claude["source"] == f"Environment variable {CLAUDE_KEY} on this PC" and claude["used"] == "Answers your questions, background jobs"
    assert vault.passwords.get(("jarvis", f"app.{CLAUDE_KEY}")) is None


# In the window

playwright_api = pytest.importorskip("playwright.sync_api")
from scripts.ui_tour import answers
from tests.desktop_page import chromium, initial_state, open_page, press, send


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        browser = chromium(playwright)
        yield browser
        browser.close()


def prefs_calls(page):
    return page.evaluate("window.calls.filter(call => call[0] === 'prefs').map(call => call.slice(1))")


def test_finding_a_setting_goes_right_to_it(browser):
    page, errors = open_page(browser, width=1440, height=900, answers=answers())
    press(page, "#settings-button")
    page.wait_for_selector(".plugin-line", state="attached")
    page.fill("#settings-find", "mic gain")
    page.keyboard.press("Enter")
    assert page.locator("#gain").is_visible() and page.evaluate("document.activeElement.id") == "gain"
    page.fill("#settings-find", "most steps")
    page.keyboard.press("Enter")
    assert page.locator("#plugin-tasks [data-key=max_steps] input").is_visible()
    page.fill("#settings-find", "zzz")
    assert "No setting" in page.locator("#settings-found").inner_text()
    page.keyboard.press("Escape")
    assert page.locator("#settings").is_visible(), "Escape empties the search first"
    assert not errors


def test_plugins_are_one_line_each_until_opened(browser):
    page, errors = open_page(browser, width=1440, height=900, answers=answers())
    page.evaluate("openSettings('plugins')")
    page.wait_for_selector(".plugin-line")
    assert page.locator(".plugin-line").nth(3).bounding_box()["height"] < 56
    page.click("#plugin-timers .plugin-name")
    page.locator("#plugin-timers .idea").first.click()
    assert page.evaluate("window.calls.find(call => call[0] === 'send_text')")[1] == "Set a timer for 5 minutes"
    assert not errors


def test_connections_modes_and_resets_ask_python(browser):
    page, errors = open_page(browser, width=1440, height=900, answers=answers())
    page.evaluate("openSettings('connections')")
    assert page.locator(".connections-group").all_inner_texts() == [
        "Needs attention", "Works", "Ready, not used yet", "Not connected", "Switched off"]
    page.locator(".connection.works").first.get_by_text("Test").click()
    page.wait_for_function("document.querySelector('.connection.works .connection-state').textContent === 'Claude answers.'")
    page.click("#connections-test")
    page.wait_for_function("window.calls.filter(call => call[1] === 'connections').length >= 2")
    tested = [call[1] for call in prefs_calls(page) if call[0] == "test"]
    assert tested == ["claude", "telegram", "calls", "claude", "weather", "media"]
    page.evaluate("showSettingsTab('modes')")
    page.locator("#mode-now").get_by_text("Night").click()
    page.evaluate("showSettingsTab('general')")
    page.locator(".changed-row").nth(1).get_by_text("Reset").click()
    page.wait_for_function("window.calls.some(call => call[1] === 'reset')")
    calls = prefs_calls(page)
    assert ["test", "claude"] in calls and ["switch_mode", "night"] in calls and ["reset", "tasks", "max_steps"] in calls
    assert not errors


def test_the_guide_opens_once_and_hears_the_first_words(browser):
    page, errors = open_page(browser, state=initial_state(settings={"guide_done": False}), answers=answers())
    assert page.locator("#first-start").is_visible()
    page.click("#first-start-next")
    send(page, {"type": "user", "text": "What time is it?", "spoken": True})
    assert page.locator("#guide-heard").inner_text() == "I heard: “What time is it?”"
    page.click("#first-start-next")
    assert page.locator("#first-start-title").inner_text() == "How do you want to talk?"
    page.click("#first-start-next")
    page.click("#first-start-next")
    page.click("#first-start-next")
    assert page.locator("#first-start").is_hidden() and ["guide_done"] in prefs_calls(page)
    assert not errors


def saving_answers():
    return answers() | {"save_settings": initial_state()["settings"]}


def saves(page):
    return page.evaluate("window.calls.filter(call => call[0] === 'save_settings').map(call => call[1])")


def test_a_change_saves_itself_and_only_itself(browser):
    page, errors = open_page(browser, width=1440, height=900, answers=saving_answers())
    page.evaluate("openSettings('voice')")
    page.wait_for_selector(".plugin-line", state="attached")
    page.uncheck("#follow-up", force=True)
    page.uncheck("#quiet-music", force=True)
    page.wait_for_function("window.calls.some(call => call[0] === 'save_settings')")
    assert saves(page) == [{"follow_up": False, "quiet_music": False}], "two quick changes are saved once"
    page.fill("#custom-words", "Ana, Obsidian")
    page.keyboard.press("Escape")
    page.wait_for_function("window.calls.filter(call => call[0] === 'save_settings').length === 2")
    assert saves(page)[1] == {"custom_words": "Ana, Obsidian"}, "typed and closed at once: still saved"
    assert page.locator("#settings").is_hidden() and not errors


def test_the_page_says_when_the_voice_starts_again_or_nothing_was_saved(browser):
    page, errors = open_page(browser, width=1440, height=900, answers=saving_answers())
    page.evaluate("openSettings('voice')")
    page.wait_for_selector(".plugin-line", state="attached")
    line = page.locator("#settings-saved")
    page.evaluate("showSettingsTab('room')")
    page.evaluate("$('edge-rate').value = -10; $('edge-rate').dispatchEvent(new Event('input')); $('edge-rate').dispatchEvent(new Event('change'))")
    assert page.locator("#edge-rate-now").inner_text() == "10% slower"
    page.wait_for_function("document.getElementById('settings-saved').textContent === 'Saved.'")
    assert saves(page) == [{"edge_rate": "-10%"}]
    send(page, {"type": "status", "value": "loading"})
    assert "gets ready again" in line.inner_text()
    send(page, {"type": "status", "value": "idle"})
    assert line.inner_text() == "Saved. Jarvis is ready again."
    page.evaluate("window.pywebview = {api: new Proxy({}, {get: () => () => Promise.reject(new Error('no'))})}; saveSoon('follow_up'); void saveSettings()")
    page.wait_for_function("document.getElementById('settings-saved').classList.contains('failed')")
    assert not errors


def test_every_plugin_has_its_group_on_the_settings_page(browser):
    page, _ = open_page(browser)
    listed = [name for names in page.evaluate("Object.values(PLUGIN_GROUPS)") for name in names]
    there = {folder.parent.name for folder in (ROOT / "plugins").glob("*/plugin.json")}
    assert sorted(listed) == sorted(there), "a new plugin goes into PLUGIN_GROUPS in ui/web/settings.js"


def test_a_plugins_settings_show_what_they_mean(browser):
    page, errors = open_page(browser, width=1440, height=900, answers=answers())
    page.evaluate("openPlugins.add('second_opinion'); openSettings('plugins')")
    field = page.locator("#plugin-second_opinion [data-key=model]")
    field.wait_for()
    assert field.locator("select option").all_inner_texts() == ["Claude Opus 5.6", "Claude Sonnet 5.6"]
    assert len(field.locator(".note").inner_text()) > 10
    assert not errors


def test_the_modes_stand_next_to_each_other_in_one_table(browser):
    page, errors = open_page(browser, width=1440, height=900, answers=answers())
    page.evaluate("openSettings('modes')")
    page.wait_for_selector(".modes-table")
    page.get_by_label("Night: Jarvis's voice").select_option("60")
    page.wait_for_function("window.calls.some(call => call[1] === 'save_mode')")
    saved = next(call for call in prefs_calls(page) if call[0] == "save_mode")
    assert saved[1] == "night" and saved[2]["volume"] == 60, "a number: Python ignores a text"
    assert not errors


def test_saving_one_setting_leaves_the_others_alone(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    app.engine = None
    app.settings.set("language", "ro")
    app.save_settings({"follow_up": False})
    assert app.settings.get("follow_up") is False and app.settings.get("language") == "ro"
