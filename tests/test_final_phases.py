from types import SimpleNamespace

from brain.confirm import ConfirmGate
from brain.pipeline import build_brain
from brain.tool_bridge import make_handler, routine_navigation
from core import log, mistakes
from core.db import connect
from core.latency import reliability
from core.plugin import Tool, ToolResult
from core.usage import log_usage
from plugins.memory.plugin import fresh_suggestions
from tests.test_brain import FakeParams
from tests.test_conversations import talk
from tests.test_desktop_app import make_app
from tests.test_engine import engine  # noqa: F401
from tests.test_first_plugins import jarvis, say  # noqa: F401


async def test_weather_follow_ups_preserve_day_and_city_until_topic_changes(jarvis, monkeypatch):  # noqa: F811
    await jarvis.manager.update_setting("weather", "city", "Home")
    cities = []

    async def forecast(city):
        cities.append(city)
        return city, {"current": {"temperature_2m": 10, "weather_code": 0},
                      "daily": {"weather_code": [0, 0], "temperature_2m_max": [12, 15],
                                "temperature_2m_min": [4, 6], "precipitation_probability_max": [0, 0]}}

    monkeypatch.setattr(jarvis.manager.plugins["weather"].plugin, "forecast", forecast)
    assert "10 degrees" in await say(jarvis, "What's the weather in London?")
    assert "high 15" in await say(jarvis, "And tomorrow?")
    assert "high 15" in await say(jarvis, "What about here?")
    assert cities == ["London", "London", "Home"]
    await say(jarvis, "What time is it?")
    assert await say(jarvis, "And tomorrow?") is None


async def test_only_known_navigation_bypasses_confirmation(tmp_path):
    db = connect(tmp_path / "nav.db")
    gate = ConfirmGate()
    ran = []

    async def run(name, args):
        ran.append(args)
        return ToolResult("Back", untrusted=True)

    tool = Tool("Shortcut", "", {}, None, risk="confirm", confirm_prompt="Press {shortcut}?")
    call = make_handler("windows_mcp__Shortcut", tool, SimpleNamespace(db=db, run_tool=run), gate, print)
    await call(FakeParams({"shortcut": "alt+left"}))
    assert not gate.pending
    await call(FakeParams({"shortcut": "enter"}))
    assert gate.pending
    await call(FakeParams({"shortcut": "alt+right"}))
    assert ran == [{"shortcut": "alt+left"}]
    assert routine_navigation("windows_mcp__App", {"mode": "switch", "name": "Edge"})
    assert routine_navigation("windows_mcp__Scroll", {"direction": "down", "wheel_times": 3})
    for name, args in [("App", {"mode": "launch", "name": "Edge"}),
                       ("App", {"mode": "switch", "name": "Edge", "args": ["extra"]}),
                       ("Scroll", {"direction": "down", "wheel_times": 999}),
                       ("Click", {}), ("Type", {"text": "test"}),
                       ("Shortcut", {"shortcut": "alt+left", "extra": 5})]:
        assert not routine_navigation("windows_mcp__" + name, args)
    db.close()


def test_private_session_clears_context_and_skips_turns(engine, tmp_path, monkeypatch):  # noqa: F811
    db = connect(tmp_path / "private.db")
    engine.manager.db = db
    engine.manager.app_settings = SimpleNamespace(get=lambda key: True)
    engine.started_with = ({}, "")
    engine.turns.folder = tmp_path / "recordings"
    engine.reply_text = "old"
    engine.last_sent = ("typed", "old")

    async def start(*args):
        pass

    monkeypatch.setattr(engine, "_start", start)
    try:
        engine.run(engine._change_privacy(True))
        assert engine.private and engine.manager.private and not log.keep_log({})
        engine.turns.begin("voice", bytes(4800))
        engine.turns.set(text="not retained")
        assert not engine.turns.folder.exists()
        assert not db.execute("SELECT 1 FROM turns").fetchone()
        engine.run(engine._change_privacy(False))
        assert not engine.private and not engine.reply_text and engine.last_sent == ("", "")
        engine.turns.begin("typed")
        assert db.execute("SELECT count(*) FROM turns").fetchone()[0] == 1
    finally:
        log.PRIVATE_SESSION = False
        db.close()


async def test_private_chat_skips_history_plugins_and_actions(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    app.manager.private = True
    talk(app, "secret")
    assert not app.db.execute("SELECT 1 FROM history").fetchone()
    brain = build_brain(app.manager, "fake", lambda text: None)
    assert brain.router.private
    assert "private chat" in brain.llm._settings.system_instruction
    assert not await brain.router.handle("Remember that my name is Test")
    assert not brain.router.confirm.pending
    assert app.manager.pause_reason()
    app.manager.private = False
    talk(app, "public")
    assert app.db.execute("SELECT text FROM history ORDER BY id LIMIT 1").fetchone()[0] == "public"


async def test_optional_budget_blocks_new_paid_jobs_and_memory(jarvis):  # noqa: F811
    manager = jarvis.manager
    manager.app_settings.set("daily_limit", 0.01)
    manager.app_settings.set("pause_paid_jobs", False)
    log_usage(manager.db, "tasks", "claude-opus", 100000, 1000)
    assert not manager.pause_reason()
    manager.app_settings.set("pause_paid_jobs", True)
    reason = manager.pause_reason()
    assert "limit" in reason
    assert (await manager.plugins["tasks"].plugin.start({"goal": "report"})).is_error
    assert manager.plugins["second_opinion"].plugin.start("question") == reason
    assert (await say(jarvis, "What time is it?")).startswith("It's ")


def test_suggestions_remove_duplicates_and_credentials():
    assert fresh_suggestions(["My dog is Sam", " My dog is Sam.", "My password is private",
                              "I like apples!"], ["I like apples"]) == ["My dog is Sam"]


def test_reliability_separates_user_and_background(tmp_path):
    db = connect(tmp_path / "stats.db")
    now = 2_000_000
    db.executemany("INSERT INTO turns(ts, how, text, error, answered_by) VALUES (?,?,?,?,?)", [
        (now - 500, "jarvis", "job", "failed", None),
        (now - 400, "voice", "time", None, "instant: clock"),
        (now - 8 * 86400, "typed", "task", "failed", None)])
    db.execute("INSERT INTO tool_calls(ts, status) VALUES (?, 'ok')", (now - 400,))
    mistakes.collect(db, now)
    assert not db.execute("SELECT 1 FROM mistakes WHERE said='job'").fetchone()
    latest, previous = reliability(db, now)
    assert latest["errors"] == 0 and latest["background"] == 1
    assert latest["instant"] == latest["success"] == 100
    assert previous["errors"] == 1 and previous["success"] is None
    db.close()


def test_shutdown_cancels_the_transcript_timeout(engine):  # noqa: F811
    async def stop():
        timer = engine.loop.call_later(60, engine._transcript_missing, {})
        engine.transcript_timeout = timer
        await engine._stop()
        assert timer.cancelled() and engine.transcript_timeout is None

    engine.run(stop())


async def test_service_failures_store_only_the_service_name(jarvis):  # noqa: F811
    manager = jarvis.manager
    manager.plugins["tasks"].plugin.ctx.service_error()
    manager.private = True
    manager.plugins["memory"].plugin.ctx.service_error()
    assert manager.db.execute("SELECT service FROM service_errors").fetchall() == [("tasks",)]
    assert reliability(manager.db)[0]["background"] == 1
