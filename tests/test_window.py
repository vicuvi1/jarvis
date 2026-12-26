"""The window's newer parts: fixing a sentence, the player, the yes card's preview, undo, search
and Mini Jarvis."""
from types import SimpleNamespace

import pytest

from brain.confirm import ConfirmGate, PendingAction
from brain.tool_bridge import preview
from core.db import add_history, connect, find_requests
from tests.test_desktop_app import make_app
from tests.test_first_plugins import FakeSpeakers, jarvis, say  # noqa: F401
from tests.test_plugins_more import FakeMediaSession, use_media_session
from ui.app import Api
from ui.mini import MiniJarvis


def test_search_finds_every_old_request_with_all_the_words(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    for role, text in [("user", "Find a restaurant in Cluj"), ("assistant", "Try Casa in Cluj"),
                       ("user", "A 100% sure restaurant_name"), ("user", "Play jazz")]:
        add_history(db, role, text, 7)
    assert [found["text"] for found in find_requests(db, "CLUJ rest")] == ["Find a restaurant in Cluj"]
    assert [found["text"][:6] for found in find_requests(db, "restaurant")] == ["A 100%", "Find a"]
    assert [found["conversation"] for found in find_requests(db, "0%")] == [7]
    assert find_requests(db, "  ") == []
    add_history(db, "user", "Școala de azi", 8)
    assert [found["text"] for found in find_requests(db, "școala")] == ["Școala de azi"]


def test_a_fixed_sentence_is_learned_and_asked_again(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    sent = []
    monkeypatch.setattr(app, "send_text", sent.append)
    answer = app.fix_heard("Open this code for me", "Open VS Code for me")
    assert answer["learned"]["meant"] == "open VS Code" or answer["learned"]["meant"] == "Open VS Code"
    assert sent == ["Open VS Code for me"] and len(app.settings.get("corrections")) == 1
    app.fix_heard("Play jazz", "Play jazz")
    assert sent[-1] == "Play jazz" and len(app.settings.get("corrections")) == 1


def test_only_web_links_are_opened(monkeypatch):
    opened = []
    monkeypatch.setattr("ui.app.webbrowser.open", opened.append)
    for url in ("https://example.com/a", "file:///C:/secret.txt", "javascript:alert(1)", "calc.exe"):
        Api(None).open_link(url)
    assert opened == ["https://example.com/a"]


def test_the_yes_card_gets_the_whole_email(jarvis):  # noqa: F811
    send = jarvis.manager.tools()["google__gmail_send"][1]
    shown = preview(send, {"to": "ana@example.com", "subject": "Dinner", "body": "At 8?"})
    assert shown == "To: ana@example.com\nSubject: Dinner\n\nAt 8?"
    assert preview(send, {"to": "ana@example.com"}) == ""
    event = jarvis.manager.tools()["google__calendar_add_event"][1]
    assert preview(event, {"title": "Gym", "start": "2026-12-14T18:00"}) == "Title: Gym\nStarts: 2026-12-14 18:00"


async def test_the_yes_card_says_which_note_is_deleted(jarvis):  # noqa: F811
    await say(jarvis, "Note: buy milk")
    note_id = jarvis.manager.plugins["notes"].plugin.newest(1)[0][0]
    assert preview(jarvis.manager.tools()["notes__delete_note"][1], {"id": note_id}) == "buy milk"


def test_the_gate_hands_the_preview_to_the_window():
    seen = []
    gate = ConfirmGate(lambda prompt, shown: seen.append((prompt, shown)))
    gate.ask(PendingAction(prompt="Send it?", run=None, from_tool=False, preview="To: Ana"))
    gate.take()
    assert seen == [("Send it?", "To: Ana"), (None, "")]


async def test_the_undo_button_comes_and_goes(jarvis):  # noqa: F811
    FakeSpeakers.level = 0.5
    seen = []

    async def keep(undo):
        seen.append(undo["what"])

    jarvis.manager.bus.subscribe("can_undo", keep)
    await say(jarvis, "Do not disturb")
    await say(jarvis, "Undo that")
    assert seen == ["do not disturb is off again", None]


async def test_the_player_shows_the_song(jarvis, monkeypatch):  # noqa: F811
    media = jarvis.manager.plugins["media"].plugin
    use_media_session(jarvis, monkeypatch, FakeMediaSession())
    now = await media.playing()
    assert now["title"] and set(now) == {"title", "artist", "paused"}
    use_media_session(jarvis, monkeypatch, None)
    assert await media.playing() is None


async def test_the_volume_slider_leaves_undo_alone(jarvis):  # noqa: F811
    FakeSpeakers.level = 0.5
    system = jarvis.manager.plugins["system"].plugin
    assert await system.volume() == 50
    assert await system.volume(130) == 100
    assert jarvis.manager.plugins["undo"].plugin.step is None


@pytest.fixture
def mini(monkeypatch):
    """Mini Jarvis without windows: front is the handle of the window the user works in."""
    little = MiniJarvis("mini.html", "main", print, print, print)
    little.screen = SimpleNamespace(front=7, full=False, calls=[])
    user32 = SimpleNamespace(
        GetForegroundWindow=lambda: little.screen.front, GetMonitorInfoW=lambda *_: 1,
        MonitorFromWindow=lambda *_: 1, GetWindowRect=lambda *_: 1, SetWindowPos=lambda *_: 1,
        ShowWindow=lambda _, how: little.screen.calls.append(how))
    monkeypatch.setattr("ui.mini.windows", lambda: user32)
    monkeypatch.setattr("ui.mini.handle", lambda window: 1 if window == "main" else 2)
    monkeypatch.setattr("ui.mini.full_screen_in_front", lambda: little.screen.full)
    little.window, little.enabled = "mini", True
    yield little
    if little.hide_timer:
        little.hide_timer.cancel()


def test_mini_jarvis_is_there_only_while_you_work_elsewhere(mini):
    mini.show_or_hide({"type": "status", "value": "listening"})
    assert mini.shown and mini.screen.calls == [4]
    mini.screen.front = 1
    mini.show_or_hide({"type": "status", "value": "speaking"})
    assert not mini.shown
    mini.screen.front, mini.screen.full = 7, True
    mini.show_or_hide({"type": "status", "value": "listening"})
    assert not mini.shown


def test_mini_jarvis_stays_until_a_question_is_answered(mini):
    mini.show_or_hide({"type": "confirm", "prompt": "Close it?"})
    mini.show_or_hide({"type": "status", "value": "idle"})
    assert mini.shown and mini.hide_timer is None
    mini.show_or_hide({"type": "confirm", "prompt": None})
    assert mini.hide_timer is not None


def test_mini_jarvis_can_be_turned_off(mini):
    mini.show_or_hide({"type": "status", "value": "listening"})
    mini.enabled = False
    mini.hide()
    mini.on_event({"type": "status", "value": "listening"})
    assert not mini.shown and mini.events.empty()


def test_mini_dismiss_and_approval_preference(mini):
    mini.show_or_hide({"type": "status", "value": "listening"})
    mini.api.dismiss()
    mini.show_or_hide({"type": "status", "value": "speaking"})
    assert not mini.shown
    mini.approvals_only = True
    mini.show_or_hide({"type": "status", "value": "listening"})
    assert not mini.shown
    mini.show_or_hide({"type": "confirm", "prompt": "Send?"})
    assert mini.shown
    mini.show_or_hide({"type": "confirm", "prompt": None})
    assert not mini.shown


def test_a_long_notice_fits_in_a_windows_notification():
    from ui.tray import LONGEST_NOTICE, fit_notice

    assert fit_notice("Done.") == "Done."
    for message in ("word " * 100, "🙂" * 200):
        short = fit_notice(message)
        assert short.endswith("…") and len(short.encode("utf-16-le")) // 2 <= LONGEST_NOTICE
