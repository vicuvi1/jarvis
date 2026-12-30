"""Step one runs entirely offline with synthetic talk-log rows."""
import json
import time
from datetime import datetime
from types import SimpleNamespace

import pytest

from core import build, mistakes, retention, usage
from core.db import connect, open_shared
from plugins.growth import purse, report
from plugins.growth.watcher import Watcher
from tests.test_first_plugins import jarvis, say  # noqa: F401
from ui.growth import growth


@pytest.fixture
def room(tmp_path, monkeypatch):
    db = connect(tmp_path / "test.db")
    store = open_shared(tmp_path / "growth.db")
    app = SimpleNamespace(manager=SimpleNamespace(private=False))
    ctx = SimpleNamespace(main_db=db, store=store, is_private=lambda: app.manager.private)
    watcher = Watcher(ctx)
    app.plugin = lambda name: SimpleNamespace(watcher=watcher)
    monkeypatch.setattr(report, "EXAM", tmp_path / "exam.json")
    monkeypatch.setattr(build, "build_id", lambda: "latest")
    yield SimpleNamespace(db=db, store=store, watcher=watcher, app=app)
    store.close()
    db.close()


def sample(db):
    """101 invented turns matching the plan's seven counts and 67 affected turns."""
    ts = time.time() - 100000
    for i in range(101):
        ts += 10 if i in (*range(1, 8), 66, 68) else 3700 if 42 <= i < 50 else 125
        text = str(i) if not 29 <= i < 50 else None
        if i in (66, 68):
            text = "No, I meant tea."
        reply = None if i < 10 or not text else "Google isn't connected." if 50 <= i < 65 else "OK"
        actions = [{"name": "calls__plan", "args": {}, "status": "error"}] if 10 <= i < 16 else []
        db.execute("INSERT INTO turns (ts, how, text, reply, actions, answered_by, build, "
                   "audio_ms, stt_ms, request_ms, answer_text_ms, answer_synthesis_ms) "
                   "VALUES (?, 'voice', ?, ?, ?, ?, ?, ?, 100, 200, 500, 600)",
                   (ts, text, reply, json.dumps(actions), "instant:clock" if i >= 90 else "Claude",
                    "latest" if i >= 15 else "old", 4800 if i < 29 else None))


def test_from_101_turns_to_a_short_list(room):
    sample(room.db)
    room.watcher.check()
    first = growth(room.app, "view")
    assert dict(mistakes.counts(room.db)) == {
        "Slow": 29, "Nothing understood": 21, "Couldn't do it": 15, "Cut off": 7,
        "Action failed": 6, "No answer": 3, "You corrected it": 2}
    assert first["ideas"][0]["current"] > 0 and first["ideas"][-1]["current"] == 0
    assert first["week"]["collapsed"] == 12
    assert first["week"]["total"] == 89 and first["week"]["clean"] == 34
    assert first["week"]["instant"] == 11
    assert first["week"]["timings"]["p90"] == 4800
    assert first["previous"]["total"] == 0
    ideas = {i["title"]: i for i in first["ideas"]}
    assert len(ideas) == 6
    assert ideas["Check setup for Google"]["count"] == 15
    assert ideas["Reduce time spent making the voice"]["current"] == 14
    assert ideas["Check the microphone and background noise"]["count"] == 9
    assert ideas["Check failures in calls · plan"]["count"] == 6
    room.watcher.check()
    assert growth(room.app, "view")["ideas"] == first["ideas"]
    mistakes.review(room.db)
    after = growth(room.app, "view")
    assert after["ideas"] == [] and after["week"] == first["week"]


def test_no_history_just_counts_and_deletion_removes_examples(room):
    sample(room.db)
    room.db.execute("UPDATE turns SET text_kept=0 WHERE id<=29")
    view = growth(room.app, "view")
    assert view["week"]["hidden"] == 29
    assert all(i["category"] != "Slow reply" for i in view["ideas"])
    retention.clear_talk_log_text(room.db)
    view = growth(room.app, "view")
    assert view["ideas"] == [] and view["week"]["hidden"] == 101


def test_private_and_off_do_not_even_read_the_log(room):
    statements = []
    room.db.set_trace_callback(statements.append)
    room.app.manager.private = True
    for action in ("view", "toggle", "add", "limits"):
        assert growth(room.app, action, "private") == {"private": True}
    room.watcher.check()
    room.app.manager.private = False
    assert growth(room.app, "toggle", False) == {"enabled": False}
    restarted = Watcher(room.watcher.ctx)
    restarted.check()
    assert restarted.page("add", "secret") == {"enabled": False}
    assert not statements
    assert growth(room.app, "toggle", True)["enabled"]
    assert statements


def test_choices_persist_without_copying_user_words(room, monkeypatch):
    assert "error" in growth(room.app, "keep", "yes")
    assert "error" in growth(room.app, "add", "  ")
    idea = growth(room.app, "add", "Make tea")["ideas"][0]
    assert growth(room.app, "later", idea["key"])["ideas"] == []
    future = time.time() + report.WEEK + 1
    monkeypatch.setattr(time, "time", lambda: future)
    assert growth(room.app, "view")["ideas"] == [idea]
    assert growth(room.app, "never", idea["key"])["ideas"] == []
    assert growth(room.app, "add", "MAKE   TEA!")["ideas"] == []
    assert "tea" not in str(room.store.execute("SELECT * FROM ideas").fetchall()).lower()


def test_settling_and_first_sound(room):
    now = time.time()
    for age, how in ((20, "voice"), (300, "voice"), (600, "typed"), (700, "jarvis")):
        room.db.execute("INSERT INTO turns (ts, how, text, reply, audio_ms, output_ms, endpoint_ms) "
                        "VALUES (?, ?, 'time', 'noon', 300, 410, 210)", (now - age, how))
    week = growth(room.app, "view")["week"]
    assert week["total"] == 2 and week["timings"]["median"] == 620
    assert week["timings"]["n"] == 1


def test_growth_checks_worst_case_and_does_not_spend_the_normal_budget(room):
    now = time.time()
    model = "claude-haiku-5-5"
    settings = {"daily_limit": 0.5, "pause_paid_jobs": True}
    usage.log_usage(room.db, "growth", model, 5_000_000, 0)
    assert not usage.budget_reached(room.db, settings)
    usage.log_usage(room.db, "voice", model, 6_000_000, 0)
    assert usage.budget_reached(room.db, settings)
    assert usage.spend_report(room.db, 0, include_growth=False)["total"]["dollars"] == 0.6
    assert growth(room.app, "view")["budget"]["today"] == 0.5
    purse.check(room.db, room.store, now, model, 1_000_000, 800_000)
    with pytest.raises(ValueError, match="daily"):
        purse.check(room.db, room.store, now, model, 1_000_000, 800_001)
    for unknown in ("unpriced", "claude-haiku-new"):
        with pytest.raises(ValueError, match="known"):
            purse.check(room.db, room.store, now, unknown, 100, 100)
    growth(room.app, "limits", {"daily": 1, "monthly": 0.5})
    with pytest.raises(ValueError, match="monthly"):
        purse.check(room.db, room.store, now, model, 1, 1)
    assert room.db.execute("SELECT count(*) FROM usage").fetchone()[0] == 2


def test_local_midnight_and_unpriced_usage(room):
    now = datetime(2026, 5, 2, 10).timestamp()
    for date in (datetime(2026, 4, 30), datetime(2026, 5, 1), datetime(2026, 5, 2)):
        room.db.execute("INSERT INTO usage(ts,source,provider,dollars) VALUES (?, 'growth','test',0.3)",
                        (date.timestamp(),))
    amounts = purse.balance(room.db, room.store, now)
    assert amounts["today"] == 0.3 and amounts["month"] == 0.6
    room.db.execute("UPDATE usage SET dollars=NULL")
    with pytest.raises(ValueError, match="no price"):
        purse.check(room.db, room.store, now, "claude-haiku-5-5", 5, 5)


@pytest.mark.parametrize("bad", [True, -1, 0.005, None, "1", float("inf"), float("nan")])
def test_limits_cannot_be_bypassed_with_bad_input(room, bad):
    assert "error" in growth(room.app, "limits", {"daily": 0, "monthly": bad})
    assert growth(room.app, "view")["budget"]["daily"] == 1


def test_exam_belongs_to_the_running_build(room):
    for name in ("old", "latest"):
        report.EXAM.write_text(json.dumps({"build": name, "correct": 5, "total": 6}))
        assert bool(growth(room.app, "view")["exam"]) == (name == "latest")


async def test_voice_opens_the_room_locally_and_stops_it(jarvis):  # noqa: F811
    opened = []

    async def show(_):
        opened.append(True)

    jarvis.manager.bus.subscribe("open_growth", show)
    assert await say(jarvis, "Open Growth") == "Here's Growth."
    assert opened == [True]
    assert await say(jarvis, "Stop growing") == "Growth is off."
    plugin = jarvis.manager.plugins["growth"].plugin
    await plugin.tick()
    assert plugin.watcher.checked is None and not plugin.tools()


def test_desktop_growth_navigation_and_privacy(room):
    from playwright.sync_api import sync_playwright

    from tests.desktop_page import chromium, open_page, press, send

    text = "<img src=x onerror=alert(1)>"
    data = growth(room.app, "add", text)
    with sync_playwright() as pw:
        browser = chromium(pw)
        page, errors = open_page(browser, width=800, height=720, answers={"growth": data})
        page.set_default_timeout(4000)
        press(page, "#growth-button")
        page.wait_for_selector("#growth-list article")
        assert page.is_hidden("#things") and page.inner_text("#growth h4") == text
        assert page.locator("#growth img").count() == 0
        page.click("#growth-edit")
        page.fill("#growth-daily", "0.50")
        page.click("#growth-limits button")
        assert ["growth", "limits", {"daily": 0.5, "monthly": 10}] in page.evaluate("window.calls")
        page.keyboard.press("Control+h")
        assert page.is_hidden("#growth")
        page.keyboard.press("Control+g")
        page.wait_for_selector("#growth-switch")
        page.evaluate("window.sampleAnswers.growth = {enabled:false}")
        page.click("#growth-switch")
        page.wait_for_selector("#growth-content", state="hidden")
        assert ["growth", "toggle", False] in page.evaluate("window.calls")
        page.evaluate("data => window.sampleAnswers.growth = data", data)
        send(page, {"type": "open_growth"}, {"type": "assistant", "text": "Here's Growth."})
        page.wait_for_selector("#growth-list article")
        send(page, {"type": "privacy", "enabled": True})
        assert page.is_hidden("#growth") and not page.text_content("#growth-list")
        page.keyboard.press("Control+g")
        assert "Paused" in page.inner_text("#growth-status") and not errors
        browser.close()


def test_a_group_is_named_by_its_code_and_source_not_by_its_words(room):
    from plugins.growth import issues

    sample(room.db)
    groups = growth(room.app, "view")["ideas"]
    assert {(one["code"], one["source"]) for one in groups} >= {("slow", "desk_wake"), ("not_understood", "desk_wake"),
                                                                ("setup", "desk_wake")}
    for one in groups:
        detail = {"slow": one["stage"], "setup": "Google", "action_failed": "calls__plan"}.get(one["code"], "")
        assert one["key"] == issues.stable_key(one["code"], one["source"], detail)
        assert one["finding"].endswith(f"on {one['count']} of {one['eligible']} replies.") and one["eligible"] == 89
        assert one["before"] == {"affected": 0, "eligible": 0} and one["reported"] == 0


def test_learning_restarts_voice_once_and_rejects_duplicate_payload(room):
    from core.settings import Settings

    changed, messages = [], []
    room.app.settings = Settings(room.db)
    room.app.settings.set("edge_rate", "+0%")
    room.app.settings_changed = changed.append
    room.app.send = messages.append
    rule = next(r for r in growth(room.app, "overview")["proposals"] if r["kind"] == "voice_speed")
    for _ in range(2):
        assert growth(room.app, "apply_learning", {"operation_id": "one", "rule": rule})["applied"]
    assert changed == [{"edge_rate"}]
    assert messages[-1]["learned"] == {"edge_rate": "+10%"}
    assert "error" in growth(room.app, "apply_learning", {"rule": rule})
    assert growth(room.app, "undo_learning", {"id": rule["id"]})["undone"]
    assert messages[-1]["learned"] == {"edge_rate": "+0%"}


def test_local_voice_does_not_offer_edge_tuning(room):
    from core.settings import Settings

    settings = Settings(room.db)
    settings.set("edge_rate", "+0%")
    settings.set("voice_order", ["local"])
    assert not growth(room.app, "overview")["proposals"]
