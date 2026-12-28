import asyncio
import contextlib
import json
import re
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import webview
from pipecat.frames.frames import InputAudioRawFrame, TTSAudioRawFrame
from pynput import keyboard

from core.db import connect
from core.paths import PROJECT_DIR
from core.settings import DEFAULTS, Settings
from ui.hotkey import DICTATE_KEY_VK, HoldHotkey
from ui.things import Things
from voice.audio import apply_gain, gain_db_for, peak_dbfs
from voice.push_to_talk import PushToTalkGate


def frame(samples: np.ndarray) -> InputAudioRawFrame:
    return InputAudioRawFrame(
        audio=samples.astype(np.int16).tobytes(), sample_rate=16000, num_channels=1
    )


def test_settings_defaults_and_saving(tmp_path):
    db, reopened = connect(tmp_path / "test.db"), connect(tmp_path / "test.db")
    settings = Settings(db)
    assert settings.all() == DEFAULTS
    settings.set("stt", "moonshine-base")
    settings.set("input_device", 4)
    assert Settings(reopened).get("stt") == "moonshine-base"
    assert settings.get("input_device") == 4
    db.close()
    reopened.close()


def test_gain_options():
    quiet = np.full(16000, 3280, dtype=np.int16)
    assert gain_db_for(quiet, "off") == 0.0
    assert gain_db_for(quiet, "12") == 12.0
    boosted = apply_gain(quiet, gain_db_for(quiet, "auto"))
    assert abs(peak_dbfs(boosted) - -3.0) < 0.1


def test_auto_gain_ignores_a_key_click_and_is_capped():
    voice = np.full(16000, 3280, dtype=np.int16)
    clicked = voice.copy()
    clicked[:200] = 32000
    assert abs(gain_db_for(clicked, "auto") - gain_db_for(voice, "auto")) < 0.1
    assert gain_db_for(np.full(16000, 3, dtype=np.int16), "auto") == 30.0


def test_gain_clips_instead_of_wrapping(monkeypatch):
    loud = np.array([30000, -30000], dtype=np.int16)
    # Since the limiter (microphone 06) the part that would pass full scale is turned down to
    # just under it instead of being cut flat there; it still never wraps to the other sign.
    up, down = (int(sample) for sample in apply_gain(loud, 12))
    assert 29000 < up <= 32767 and -32768 <= down < -29000
    monkeypatch.setattr("voice.audio.GAIN_LIMITER", False)
    assert list(apply_gain(loud, 12)) == [32767, -32768]


def test_gate_drops_short_recordings():
    gate = PushToTalkGate(gain="off")
    gate.chunks = [frame(np.zeros(1600))]
    assert gate.recording() is None


def test_gate_joins_chunks_and_applies_gain():
    gate = PushToTalkGate(gain="12")
    gate.chunks = [frame(np.full(4000, 100)), frame(np.full(4000, 100))]
    speech = gate.recording()
    samples = np.frombuffer(speech.audio, dtype=np.int16)
    assert len(samples) == 8000
    assert samples[0] == 398


def press_one(hotkey, message=0x0100):
    from types import SimpleNamespace

    from ui.hotkey import TALK_KEY_VK

    hotkey._filter_talk_key(message, SimpleNamespace(vkCode=TALK_KEY_VK))


def test_hotkey_needs_both_keys_and_ignores_key_repeat():
    events = []
    hotkey = HoldHotkey(lambda: events.append("press"), lambda: events.append("release"))
    hotkey.listener.suppress_event = lambda: None
    press_one(hotkey)
    assert events == []
    hotkey._key_down(keyboard.Key.ctrl_l)
    press_one(hotkey)
    press_one(hotkey)
    assert events == ["press"]
    hotkey._key_up(keyboard.Key.ctrl_l)
    press_one(hotkey, 0x0101)
    assert events == ["press", "release"]


def test_moonshine_falls_back_to_whisper_for_other_languages():
    from voice.speech import LANGUAGES, VOICE_SYSTEM_PROMPT
    from voice.stt import stt_for_language, whisper_model

    assert stt_for_language("moonshine-base", "en") == "moonshine-base"
    assert stt_for_language("moonshine-base", "de") == "whisper-small.en"
    assert stt_for_language("parakeet", "de") == "whisper-small.en"
    assert stt_for_language("parakeet", "en") == "parakeet"
    assert whisper_model("whisper-small.en", "en") == "small.en"
    assert whisper_model("whisper-small.en", "de") == "small"
    assert "German" in VOICE_SYSTEM_PROMPT.format(language=LANGUAGES["de"][0])


def test_hotkey_swallows_1_only_while_ctrl_is_held():
    events = []
    hotkey = HoldHotkey(lambda: events.append("press"), lambda: events.append("release"))
    swallowed = []
    hotkey.listener.suppress_event = lambda: swallowed.append(True)

    press_one(hotkey)
    press_one(hotkey, 0x0101)
    assert swallowed == [] and events == []

    hotkey._key_down(keyboard.Key.ctrl_l)
    press_one(hotkey)
    press_one(hotkey)
    press_one(hotkey, 0x0101)
    assert events == ["press", "release"] and len(swallowed) == 3

class FakeTray:
    """Stands in for the real tray icon: pystray never unregisters an icon's window class,
    so many real icons in one test run can clash ("Class already exists")."""

    def __init__(self, *args):
        pass

    def start(self):
        pass

    def stop(self):
        pass

    def notify(self, text):
        pass

    def refresh(self):
        pass


def make_app(tmp_path, monkeypatch):
    import ui.app
    from core.db import connect as real_connect

    monkeypatch.setattr(ui.app, "connect", lambda: real_connect(tmp_path / "jarvis.db"))
    monkeypatch.setattr(ui.app, "Tray", FakeTray)
    return ui.app.JarvisApp()


async def test_the_quit_command_closes_the_window_for_real(tmp_path, monkeypatch):
    import ui.app

    monkeypatch.setattr(ui.app, "GOODBYE_SECS", 0)
    app = make_app(tmp_path, monkeypatch)
    destroyed = threading.Event()
    app.window = SimpleNamespace(destroy=destroyed.set)
    await app.manager.bus.publish("quit")
    assert destroyed.wait(2) and app.on_closing() is True


async def test_the_setup_reminder_goes_away_step_by_step(tmp_path, monkeypatch):
    import keyring

    from core.secrets import Secrets
    from tests.conftest import MemoryKeyring

    before = keyring.get_keyring()
    keyring.set_keyring(MemoryKeyring())
    try:
        app = make_app(tmp_path, monkeypatch)
        app.manager.data_dir = tmp_path / "plugins"
        await app.manager.load_all()
        app.api_key = None
        assert [item["plugin"] for item in app.missing_setup()] == ["claude", "weather", "google", "todo"]
        app.api_key = "test"
        assert [item["plugin"] for item in app.missing_setup()] == ["weather", "google", "todo"]
        app.settings.set("plugin.weather.city", "Chisinau")
        Secrets("todo").set("token", "test")
        for key in ("client_id", "client_secret"):
            Secrets("google").set(key, "test")
        assert [item["text"][:7] for item in app.missing_setup()] == ["Sign in"]
        Secrets("google").set("token", "{}")
        assert app.missing_setup() == []
    finally:
        keyring.set_keyring(before)


def test_the_daily_limit_is_announced_once_per_step(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    app.manager.bus = SimpleNamespace(publish=lambda topic, text: said.append(text))
    said = []
    monkeypatch.setattr("ui.app.asyncio.run_coroutine_threadsafe", lambda coroutine, loop: None)
    app.engine = SimpleNamespace(loop=None)
    app.settings.set("daily_limit", 0)
    app.warn_about_spending({"dollars": 5.0})
    assert said == []
    assert app.set_daily_limit("cheap")["error"] and app.set_daily_limit("nan")["error"]
    assert app.set_daily_limit("1") == {"limit": 1.0, "error": None}
    for dollars in (0.5, 0.85, 0.9, 1.2, 1.3):
        app.warn_about_spending({"dollars": dollars})
    assert len(said) == 2 and "80 percent" in said[0] and "reached" in said[1]
    assert app.set_daily_limit("")["limit"] == 0


def test_the_bar_changes_the_microphone_and_listening_mode(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    started = []
    monkeypatch.setattr("ui.app.input_devices", lambda: [{"index": 3, "name": "Buds"}])
    app.engine = SimpleNamespace(start=lambda settings, key: started.append(settings))
    assert app.quick_setting("input_device", 3)["favourite_mic"] == "Buds"
    assert app.quick_setting("listen_mode", "wake_word")["listen_mode"] == "wake_word"
    assert len(started) == 2
    app.quick_setting("input_device", 99)
    app.quick_setting("providers", [])
    assert len(started) == 2 and app.settings.get("favourite_mic") == "Buds", "an unknown number changes nothing"


def test_the_window_still_opens_when_the_sound_system_is_down(tmp_path, monkeypatch):
    def no_sound():
        raise OSError(-9999, "Unanticipated host error")

    app = make_app(tmp_path, monkeypatch)
    monkeypatch.setattr("ui.app.input_devices", no_sound)
    app.engine = SimpleNamespace(start=lambda settings, key: None)
    state = app.initial_state()
    assert state["devices"] == [] and state["settings"]["language"] == "en"
    assert app.quick_setting("listen_mode", "wake_word")["listen_mode"] == "wake_word"


def test_teaching_a_correction_and_forgetting_it(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    assert app.teach("Open the door.", "Open the door.")["error"]
    learned = app.teach("Open the door.", "Open YouTube.")["learned"]
    assert app.settings.get("corrections") == [learned]
    assert app.forget_correction(learned["heard"]) == []


def test_the_bar_counts_only_today(tmp_path, monkeypatch):
    from core.usage import log_usage

    app = make_app(tmp_path, monkeypatch)
    for ts in (1000.0, time.time()):
        app.db.execute("INSERT INTO turns (ts, how, text, error) VALUES (?, 'key', 'Hi', 'Broken')",
                       (ts,))
    log_usage(app.db, "voice", "claude-haiku-5-5", 1_000_000, 0)
    log_usage(app.db, "voice", "claude-haiku-5-5", 1_000_000, 0)
    app.db.execute("UPDATE usage SET ts = 1000 WHERE id = 1")
    today = app.today()
    assert today["questions"] == 0
    assert today["spent"]["calls"] == 1 and today["spent"]["dollars"] == pytest.approx(0.10)


def test_plugin_list_builds_the_settings_form(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    clock = next(p for p in app.plugin_list() if p["name"] == "clock")
    assert clock["enabled"] is True
    field = clock["settings"][0]
    assert field["key"] == "time_format" and field["enum"] == ["24h", "12h"]
    assert field["value"] == "24h"


def test_plugin_settings_are_validated_and_saved_without_engine(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    assert app.set_plugin_setting("clock", "time_format", "13h")["error"]
    assert app.set_plugin_setting("clock", "time_format", "12h") == {"error": None}
    assert app.settings.get("plugin.clock.time_format") == "12h"
    result = app.set_plugin_enabled("clock", False)
    assert next(p for p in result["plugins"] if p["name"] == "clock")["enabled"] is False


def test_activity_lists_tool_calls_and_latency(tmp_path, monkeypatch):
    from core.db import log_tool_call
    from core.latency import record_latency

    app = make_app(tmp_path, monkeypatch)
    log_tool_call(app.db, "clock", "now", {}, "ok")
    record_latency(app.db, "whisper-small.en", {"stt": 200, "audio": 400})
    activity = app.activity()
    assert activity["tool_calls"][0]["tool"] == "now"
    assert activity["latency"][0]["llm_ms"] is None
    assert activity["average"]["turns"] == 1


def test_mute_blocks_the_talk_key(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    calls = []
    app.engine = type("Engine", (), {"press": lambda s: calls.append("press"),
                                      "release": lambda s: calls.append("release"),
                                      "set_muted": lambda s, m: calls.append(f"muted:{m}")})()
    app.toggle_mute()
    app.press()
    assert app.muted and "press" not in calls and "muted:True" in calls
    app.toggle_mute()
    app.press()
    assert calls[-1] == "press"


@pytest.mark.windows_only
def test_window_starts_with_the_conversation_that_goes_on(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    app.remember({"type": "user", "text": "question"})
    app.remember({"type": "assistant", "text": "answer"})
    app.remember({"type": "assistant_end"})
    assert [item["text"] for item in app.initial_state()["history"]] == ["question", "answer"]
    app.conversations.leave()
    assert app.initial_state()["history"] == []


async def test_timers_strip_lists_and_cancels(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    app.manager.data_dir = tmp_path / "plugins"
    assert app.timers() == []
    await app.manager.load_all()
    plugin = app.manager.plugins["timers"].plugin
    plugin.start_timer(300, "pasta")
    timers = app.timers()
    assert [(t["kind"], t["label"]) for t in timers] == [("timer", "pasta timer")]
    assert app.cancel_timer(timers[0]["id"]) == []
    await app.manager.teardown_all()


def test_typed_text_goes_to_the_engine(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    sent = []
    app.engine = type("Engine", (), {"send_text": lambda s, text: sent.append(text)})()
    app.send_text("  what time is it  ")
    app.send_text("   ")
    assert sent == ["what time is it"]


def test_gate_reports_mic_level_while_held():
    levels = []
    gate = PushToTalkGate(gain="off", on_level=levels.append)
    gate.held = True
    gate.report_level(frame(np.full(1600, 3277)))
    gate.report_level(frame(np.full(1600, 3277)))
    assert levels == [-20.0]


async def test_dashboard_without_engine(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    app.manager.data_dir = tmp_path / "plugins"
    await app.manager.load_all()
    data = app.dashboard()
    assert data["weather"] is None and data["timers"] == []
    assert data["google"] is None and data["todos"] is None and data["task"] is None
    assert data["noticed"] == 0 and data["routines"] == []
    assert data["today"] == {"questions": 0, "spent": None, "limit": 6}
    await app.manager.teardown_all()


async def test_the_user_corrects_what_jarvis_knows(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    app.manager.data_dir = tmp_path / "plugins"
    await app.manager.load_all()
    memory = app.plugin("memory")
    memory.ctx.store.execute("INSERT INTO suggestions VALUES (1, 0, 'I have a dog')")
    memory.ctx.store.execute("INSERT INTO suggestions VALUES (2, 0, 'I hate tea')")
    app.change_about_you("save", 1)
    about = app.change_about_you("skip", 2)
    assert [fact["text"] for fact in about["facts"]] == ["I have a dog"] and not about["suggestions"]
    fact = about["facts"][0]["id"]
    assert app.change_about_you("edit", fact, " I have two dogs ")["facts"][0]["text"] == "I have two dogs"
    app.change_about_you("edit", fact, "  ")
    app.change_about_you("save", 9)
    assert len(app.change_about_you("add", None, "I like coffee")["facts"]) == 2
    assert len(app.change_about_you("forget", fact)["facts"]) == 1
    lessons = app.plugin("mistakes")
    await lessons.learn({"lesson": "When the user says X, do Y."})
    assert app.change_about_you("forget_lesson", 1)["lessons"] == []
    await app.manager.teardown_all()


def test_only_known_pages_are_opened(monkeypatch):
    from ui.app import Api

    opened = []
    monkeypatch.setattr("ui.app.webbrowser.open", opened.append)
    api = Api(None)
    api.open_setup_page("todoist")
    api.open_setup_page("https://evil.example")
    assert len(opened) == 1 and opened[0].startswith("https://app.todoist.com/")


def test_kokoro_falls_back_to_piper_for_other_languages():
    from voice.speech import tts_for_language

    assert tts_for_language("kokoro", "en") == "kokoro"
    assert tts_for_language("kokoro", "de") == "piper"
    assert tts_for_language("piper", "de") == "piper"


def test_kokoro_settings_have_good_defaults():
    from voice.speech import KOKORO_VOICES, TTS_OPTIONS

    assert DEFAULTS["tts"] in TTS_OPTIONS
    assert DEFAULTS["kokoro_voice"] in KOKORO_VOICES


@pytest.mark.needs_models
async def test_kokoro_speaks_the_first_clause_first():
    from pipecat.services.kokoro.tts import KOKORO_CACHE_DIR

    from voice.speech import KOKORO_MODEL_FILE, FirstClauseAggregator, make_tts

    if not (KOKORO_CACHE_DIR / KOKORO_MODEL_FILE).exists():
        pytest.skip("Kokoro model not downloaded")
    tts = make_tts("en", "kokoro", "am_michael")
    assert isinstance(tts._text_aggregator, FirstClauseAggregator)
    frames = [frame async for frame in tts.run_tts("Hello there.", "test")]
    assert any(isinstance(frame, TTSAudioRawFrame) for frame in frames)


def test_events_reach_the_page_without_waiting_for_it(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    page = threading.Event()
    sent = []

    def slow_evaluate_js(script):
        page.wait(5)
        sent.append(script)

    app.window = SimpleNamespace(evaluate_js=slow_evaluate_js)
    started = time.monotonic()
    app.send({"type": "status", "value": "thinking"})
    assert time.monotonic() - started < 0.5
    page.set()
    deadline = time.monotonic() + 5
    while not sent and time.monotonic() < deadline:
        time.sleep(0.01)
    assert sent == ['jarvis.onEvent({"type": "status", "value": "thinking"})']


def test_dictate_hotkey_is_ctrl_2_and_leaves_1_alone():
    events, swallowed = [], []
    hotkey = HoldHotkey(lambda: events.append("press"), lambda: events.append("release"),
                        DICTATE_KEY_VK)
    hotkey.listener.suppress_event = lambda: swallowed.append(True)
    hotkey._key_down(keyboard.Key.ctrl_l)
    press_one(hotkey)
    assert events == [] and swallowed == []
    hotkey._filter_talk_key(0x0100, SimpleNamespace(vkCode=DICTATE_KEY_VK))
    assert events == ["press"] and swallowed == [True]


def test_dictated_text_is_typed_only_after_ctrl_is_let_go(monkeypatch):
    import ui.hotkey as hotkey_module

    typed = []
    keys = SimpleNamespace(type=typed.append, tap=lambda key: typed.append(key),
                           pressed=lambda key: contextlib.nullcontext())
    monkeypatch.setattr(hotkey_module.keyboard, "Controller", lambda: keys)
    held = iter([True, True, False])
    assert hotkey_module.type_text("Hello.", lambda: next(held)) is True
    assert typed == ["Hello. "]
    monkeypatch.setattr(hotkey_module, "WAIT_FOR_CTRL_SECS", 0.05)
    assert hotkey_module.type_text("Again.", lambda: True) is False
    assert typed == ["Hello. "]
    typed.clear()
    monkeypatch.setattr(hotkey_module, "WAIT_FOR_CTRL_SECS", 3)
    hotkey_module.type_text("Dear Ana,\n\nthanks\n", lambda: False)
    enter = keyboard.Key.enter
    assert typed == ["Dear Ana,", enter, enter, "thanks", enter]
    assert hotkey_module.number_key_vk("2") == DICTATE_KEY_VK
    assert set(hotkey_module.DICTATION_KEYS) == {"off", *"23456789"}


def test_window_shows_and_controls_routines_task_and_do_not_disturb(monkeypatch):
    import ui.app as app_module

    class Protocols:
        saved = ({"name": "work mode", "steps": ["open app", "set volume"]},)

        def overview(self):
            return list(self.saved)

        async def run_and_tell(self, name):
            return f"{name.capitalize()}: done." if self.saved else None

        def delete_named(self, name):
            self.saved = ()

    class Tasks:
        status = "running"

        def newest(self):
            return {"goal": "Find flights", "status": self.status, "result": "", "started": 1.0}

        async def cancel(self, args):
            self.status = "cancelled"

    class Watchers:
        until = 0.0

        def disturb_until(self):
            return self.until

        def set_do_not_disturb(self, seconds):
            self.until = 0.0 if seconds is None else time.time() + seconds

    plugins = {"protocols": Protocols(), "tasks": Tasks(), "watchers": Watchers()}
    app = SimpleNamespace(plugin=plugins.get, engine=SimpleNamespace(
        run=lambda coroutine, timeout=30: asyncio.run(coroutine), submit=asyncio.run))
    for name in ("automation", "cancel_task", "set_do_not_disturb"):
        setattr(app, name, getattr(app_module.JarvisApp, name).__get__(app))
    app.timers = list
    things = Things(app)
    things.pins = list

    state = app.automation()
    assert things.all()["routines"][0]["steps"] == ["open app", "set volume"]
    assert state["task"]["status"] == "running"
    assert state["quiet"] == {"available": True, "on": False, "until": 0.0}
    assert things.change("routine", "run", "work mode")["message"] == "Work mode: done."
    assert app.cancel_task()["task"]["status"] == "cancelled"
    assert app.set_do_not_disturb(True)["quiet"] == {"available": True, "on": True, "until": None}
    assert json.dumps(app.automation())
    assert app.set_do_not_disturb(False)["quiet"]["on"] is False
    assert things.change("routine", "delete", "work mode")["routines"] == []
    assert things.change("routine", "run", "work mode")["message"] == "That protocol is gone."

    plugins.clear()
    assert app.automation() == {"task": None,
                                "quiet": {"available": False, "on": False, "until": 0.0}}


def test_google_cards_show_meetings_and_unread_email(tmp_path, monkeypatch):
    from datetime import date

    from core.plugin import ToolResult

    app = make_app(tmp_path, monkeypatch)
    results = {
        "google__calendar_today": ToolResult(f"{date.today()}:\n  14:30: Dentist [id e1]"),
        "google__gmail_search": ToolResult(
            "[id m1]\nFrom: Ana Pop <ana@example.com>\nSubject: Dinner\nDate: today\nPreview: hi"),
    }
    calls = []

    async def run_safe_tool(name, args):
        calls.append((name, args))
        return results[name]

    app.plugin = lambda name: object()
    app.manager.run_safe_tool = run_safe_tool
    app.engine = SimpleNamespace(run=lambda coroutine, timeout=30: asyncio.run(coroutine))
    assert app.google() == {"events": [{"time": "14:30", "title": "Dentist"}],
                            "emails": [{"sender": "Ana Pop", "subject": "Dinner"}]}
    assert all(args["background"] for _, args in calls)
    app.google()
    assert len(calls) == 2

    app.google_cache = (0.0, None)
    results["google__gmail_search"] = ToolResult("Not signed in to Google.", is_error=True)
    # Phase 07: a failure used to hide the cards (None); now they keep what could be read and
    # give one short reason and one action.
    assert app.google() == {"events": [{"time": "14:30", "title": "Dentist"}], "emails": [],
                            "error": "Gmail couldn't be read.", "action": "retry"}


def test_pywebview_does_not_overwrite_our_functions():
    """Its scripts run in our page and set global names ("element"), which broke the page once."""
    package = Path(webview.__file__).parent
    scripts = "".join(file.read_text("utf-8") for file in
                      [package / "window.py", *(package / "dom").glob("*.py")])
    theirs = set(re.findall(r"\b(?:var|let|const) (\w+)", scripts))
    ours = {name for page in (PROJECT_DIR / "ui" / "web").glob("*.js") for name in re.findall(
        r"^(?:async )?(?:function|let|const|var) (\w+)", page.read_text("utf-8"), re.MULTILINE)}
    assert "element" in theirs
    assert "make" in ours
    assert not ours & theirs


def test_the_window_scripts_never_share_a_top_level_name():
    """The window loads several scripts into one page: the last one wins a shared name
    (protocols.js once replaced app.js's stepRow, and every work card broke)."""
    page = (PROJECT_DIR / "ui" / "web" / "index.html").read_text("utf-8")
    seen: dict[str, str] = {}
    for script in re.findall(r'<script src="(\w+\.js)"', page):
        text = (PROJECT_DIR / "ui" / "web" / script).read_text("utf-8")
        for name in re.findall(r"^(?:async )?(?:function|let|const|var) (\w+)", text, re.MULTILINE):
            assert name not in seen, f"{name} is in both {seen[name]} and {script}"
            seen[name] = script
    assert {"app.js", "protocols.js"} <= set(seen.values())


def test_a_restarted_engine_gets_the_open_conversation_back():
    import queue

    import ui.app as app_module

    recalled = []
    app = SimpleNamespace(
        claude_knows=7, engine=SimpleNamespace(recall=recalled.append),
        manager=SimpleNamespace(private=False), to_page=queue.Queue(),
        conversations=SimpleNamespace(current=7, last=time.time(),
                                      recall_note=lambda number: f"conversation {number}"),
        remember=lambda event: None, mini=None, hotkey=None)
    for name in ("send", "recall_after_restart"):
        setattr(app, name, getattr(app_module.JarvisApp, name).__get__(app))
    app.send({"type": "status", "value": "loading"})
    assert app.claude_knows is None and recalled == []
    app.send({"type": "status", "value": "idle"})
    assert recalled == ["conversation 7"] and app.claude_knows == 7
    app.send({"type": "status", "value": "idle"})
    assert recalled == ["conversation 7"]


def test_saving_settings_restarts_the_engine_only_when_needed():
    import ui.app as app_module

    started, live = [], []
    values = {"intelligence": "standard", "pronunciations": "", "trust_youtube": False,
              "trust_wikipedia": False, "graphics": "full", "input_device": None, "language": "en",
              "stt": "parakeet", "gain": 1.0, "listen_mode": "push", "tts": "kokoro",
              "kokoro_voice": "a", "piper_voice": "b", "custom_words": "", "dictation_key": "2",
              "dictation_cleanup": False, "follow_up": True, "barge_in": True,
              "quiet_music": True, "explain_key": "3"}
    stored = dict(values)
    app = SimpleNamespace(
        settings=SimpleNamespace(all=lambda: dict(stored), set=stored.__setitem__),
        engine=SimpleNamespace(start=lambda settings, key: started.append(settings),
                               apply_live=lambda settings: live.append(settings)),
        api_key="k", claude_knows=1, set_dictate_hotkey=lambda: None,
        set_explain_hotkey=lambda: None)
    app.choose_microphone = lambda index: None
    app.settings_changed = app_module.JarvisApp.settings_changed.__get__(app)
    save = app_module.JarvisApp.save_settings.__get__(app)
    save(values | {"dictation_key": "4", "graphics": "minimal"})
    assert started == [] and app.claude_knows == 1
    save(values | {"intelligence": "adaptive", "trust_youtube": True, "barge_in": False})
    assert started == [] and len(live) == 1 and app.claude_knows == 1
    save(values | {"stt": "whisper"})
    assert len(started) == 1 and app.claude_knows is None


def test_mini_handoff_respects_privacy_preferences_and_restores_on_failure():
    from ui.app import Api

    calls = []
    window = SimpleNamespace(minimize=lambda: calls.append("minimize"),
                             restore=lambda: calls.append("restore"))
    mini = SimpleNamespace(enabled=False, approvals_only=False, asking=False, shown=False,
                           window=SimpleNamespace(native=True), show=lambda: calls.append("show"))
    app = SimpleNamespace(manager=SimpleNamespace(private=True), mini=mini, window=window)
    api = Api(app)
    assert api.enter_mini() == "unavailable"
    app.manager.private = False
    assert api.enter_mini() == "settings"
    mini.enabled = mini.approvals_only = True
    assert api.enter_mini() == "settings"
    assert not calls
    mini.approvals_only = False
    assert api.enter_mini() == "unavailable"
    assert calls == ["minimize", "show", "restore"]
    calls.clear()
    mini.show = lambda: setattr(mini, "shown", True)
    assert api.enter_mini() == "shown"
    assert calls == ["minimize"]
