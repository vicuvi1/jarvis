import time
from types import SimpleNamespace

import pytest

import ui.explain
from core.settings import DEFAULTS
from tests.test_desktop_app import make_app
from ui.explain import EXPLAIN_SCREEN, EXPLAIN_SELECTION, explain_request

EDITOR, TERMINAL = 5, 6


@pytest.fixture
def front(monkeypatch):
    """A fake app in front: which window, what is selected, and how often Ctrl+C was sent."""
    state = SimpleNamespace(window=EDITOR, selected="a paragraph", copies=0)

    def copy():
        state.copies += 1
        return state.selected

    monkeypatch.setattr(ui.explain, "front_window", lambda: state.window)
    monkeypatch.setattr(ui.explain, "copy_selection", copy)
    monkeypatch.setattr(ui.explain, "open_windows", lambda: [
        (EDITOR, "notes.txt - Notepad", "notepad"), (TERMINAL, "pwsh", "windowsterminal")])
    return state


def test_selected_text_is_explained_else_the_screen(front):
    assert explain_request(True) == EXPLAIN_SELECTION == "Explain the selected text."
    front.selected = ""
    assert explain_request(True) == EXPLAIN_SCREEN == "Explain what is on my screen."
    front.selected = None
    assert explain_request(True) == EXPLAIN_SCREEN


def test_no_ctrl_c_in_a_terminal_in_jarvis_or_without_the_selection_plugin(front):
    front.window = TERMINAL
    assert explain_request(True) == EXPLAIN_SCREEN
    front.window = None
    assert explain_request(True) == EXPLAIN_SCREEN
    front.window = EDITOR
    assert explain_request(False) == EXPLAIN_SCREEN
    assert front.copies == 0


class FakeHotkey:
    """Stands in for HoldHotkey: no keyboard listener is started."""

    def __init__(self, on_press, on_release, key_vk=0x31):
        self.on_press, self.on_release, self.key_vk = on_press, on_release, key_vk
        self.running = False

    def start(self):
        self.running = True

    def stop(self):
        self.running = False


def app_with_fake_hotkeys(tmp_path, monkeypatch):
    import ui.app

    monkeypatch.setattr(ui.app, "HoldHotkey", FakeHotkey)
    return make_app(tmp_path, monkeypatch)


def test_explain_key_is_ctrl_3_by_default_and_follows_the_setting(tmp_path, monkeypatch):
    assert DEFAULTS["explain_key"] == "3"
    app = app_with_fake_hotkeys(tmp_path, monkeypatch)
    assert app.explain_hotkey is None
    app.set_explain_hotkey()
    first = app.explain_hotkey
    assert first.key_vk == 0x33 and first.running

    app.settings.set("explain_key", "5")
    app.set_explain_hotkey()
    assert not first.running and app.explain_hotkey.key_vk == 0x35

    app.settings.set("explain_key", "off")
    app.set_explain_hotkey()
    assert app.explain_hotkey is None

    app.settings.set("explain_key", "2")
    app.set_explain_hotkey()
    assert app.explain_hotkey is None, "the dictation key keeps Ctrl+2"


def test_pressing_the_key_asks_as_if_the_user_had_said_it(tmp_path, monkeypatch, front):
    import ui.app

    app = app_with_fake_hotkeys(tmp_path, monkeypatch)
    asked = []
    app.set_explain_hotkey()
    app.explain_hotkey.on_press()
    assert asked == [], "no engine yet: nothing happens"

    app.engine = SimpleNamespace(send_text=asked.append)
    monkeypatch.setattr(ui.app, "explain_request", lambda can_read: f"selection plugin: {can_read}")
    app.explain_hotkey.on_press()
    app.explain_hotkey.on_release()
    deadline = time.monotonic() + 2
    while not asked and time.monotonic() < deadline:
        time.sleep(0.01)
    assert asked == ["selection plugin: False"]
