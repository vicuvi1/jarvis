"""Voice settings 02: the way of listening and the phrasing the user saved survive updates,
nothing listens without the key before the user chose that, and the page says where the
voice's words go."""
import pytest
from playwright import sync_api

from core.db import connect
from core.settings import DEFAULTS, Settings
from tests.desktop_page import chromium, initial_state, open_page
from tests.test_desktop_app import make_app
from ui.settings_tools import SettingsTools


def test_saved_choices_survive_two_updates_and_ask_nothing(tmp_path):
    """A03."""
    settings = Settings(connect(tmp_path / "jarvis.db"))
    settings.set("listen_mode", "push_to_talk")
    settings.set("speech_chunking", "current")
    for _ in range(2):
        settings.update_old_defaults()
        assert settings.get("listen_mode") == "push_to_talk"
        assert settings.get("speech_chunking") == "current"
    assert settings.get("listen_choice") is None
    assert {key for key, in settings.db.execute("SELECT key FROM settings")} >= {"listen_mode"}


def test_an_older_version_still_reads_what_this_one_saves(tmp_path):
    """Going back to 0.9.8: only values it knows, and a key it ignores."""
    settings = Settings(connect(tmp_path / "jarvis.db"))
    settings.update_old_defaults()
    settings.set("listen_choice", "wake_word")
    assert settings.get("listen_mode") in ("push_to_talk", "wake_word")
    assert settings.get("speech_chunking") in ("current", "first_clause")
    assert DEFAULTS["listen_choice"] is None


@pytest.fixture
def app(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    app.restarts = []
    app.settings_changed = lambda keys: app.restarts.append(set(keys))
    return app


def test_a_profile_that_listens_without_having_chosen_is_asked_once(app):
    tools = SettingsTools(app)
    app.settings.db.execute("DELETE FROM settings WHERE key = 'listen_mode'")  # as before 0.9.9
    assert app.settings.get("listen_mode") == "wake_word" and app.settings.get("listen_choice") is None
    app.muted = True
    assert tools.do("listen") == "wake_word"
    assert app.settings.get("listen_choice") == "wake_word" and app.restarts == []
    assert app.muted is True

    assert tools.do("listen", "push_to_talk") == "push_to_talk"
    assert app.settings.get("listen_mode") == "push_to_talk" and app.restarts == [{"listen_mode"}]
    assert tools.do("listen", "everything") == "push_to_talk"
    assert app.muted is True


def test_a_new_profile_holds_the_key_until_the_user_chooses(app):
    assert app.settings.get("guide_done") is False
    assert app.settings.get("listen_mode") == "push_to_talk" and app.settings.get("listen_choice") is None
    app.save_settings({"listen_mode": "wake_word"})
    assert app.settings.get("listen_choice") == "wake_word"


def test_where_the_voice_goes_is_said_from_the_saved_settings(app, monkeypatch):
    monkeypatch.delenv("TTS_ENGINE", raising=False)
    tools = SettingsTools(app)
    app.settings.set("tts_engine", "kokoro")
    app.settings.set("both_languages", True)
    lines = tools.do("voice_route")
    assert lines[0] == "What Jarvis says stays on this PC." and "Romanian" in lines[1]
    app.settings.set("tts_engine", "auto")
    assert "Microsoft's online voices" in tools.do("voice_route")[0]


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as playwright:
        opened = chromium(playwright)
        yield opened
        opened.close()


def calls(page, name):
    return [call[1:] for call in page.evaluate("window.calls") if call[0] == name]


def test_the_review_is_shown_once_and_a_click_is_the_choice(browser):
    page, errors = open_page(browser, reduced=True, state=initial_state(listen_review=True))
    page.wait_for_selector("#first-start[open]")
    assert page.inner_text("#first-start-title") == "How Jarvis listens"
    assert "Now: Jarvis listens for its name." in page.inner_text("#first-start-body")
    page.click("#first-start-body button:has-text('Hold Ctrl+1 to talk')")
    page.wait_for_function("!document.getElementById('first-start').open")
    assert ["listen", "push_to_talk"] in calls(page, "prefs")
    assert errors == []

    kept, errors = open_page(browser, reduced=True, state=initial_state(listen_review=True))
    kept.wait_for_selector("#first-start[open]")
    kept.click("#first-start-next")
    kept.wait_for_function("!document.getElementById('first-start').open")
    assert ["listen"] in calls(kept, "prefs") and errors == []

    quiet, errors = open_page(browser, reduced=True)
    assert not quiet.is_visible("#first-start") and errors == []


def test_the_guide_asks_how_to_talk_before_the_voice(browser):
    state = initial_state(settings={"guide_done": False, "listen_mode": "push_to_talk"})
    page, errors = open_page(browser, reduced=True, state=state)
    page.wait_for_selector("#first-start[open]")
    for _ in range(2):
        page.click("#first-start-next")
    assert page.inner_text("#first-start-title") == "How do you want to talk?"
    assert "only while you hold Ctrl+1" in page.inner_text("#first-start-body")
    page.click("#first-start-body button:has-text('Listen for')")
    page.wait_for_function("window.calls.some(call => call[0] === 'prefs' && call[1] === 'listen' && call[2] === 'wake_word')")
    assert page.is_visible("#first-start") and errors == []


def test_the_voice_card_says_where_the_words_go(browser):
    answers = {"prefs.voice_route": ["What Jarvis says stays on this PC.", "OpenAI has no key on this PC."]}
    page, errors = open_page(browser, reduced=True, answers=answers)
    page.evaluate("openSettings()")
    page.wait_for_function("document.querySelectorAll('#voice-route p').length === 2")
    assert page.inner_text("#voice-route p:first-child") == "What Jarvis says stays on this PC."
    assert errors == []
