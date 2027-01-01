"""Jarvis desktop app: pywebview window + tray icon + push-to-talk voice engine.

Run with:  .venv\\Scripts\\pythonw -m ui.app   (or the "Jarvis" shortcut)
"""
import asyncio
import contextlib
import importlib
import json
import os
import queue
import threading
import time
import webbrowser
from collections import Counter
from datetime import datetime
from pathlib import Path

import webview
from loguru import logger
from webview.dom import DOMEventHandler

from brain.mcp_servers import START_TIMEOUT_SECS, McpManager
from brain.pipeline import IDLE_RESET_SECS
from core import alerts, backup, growth_start, llm, mistakes, modes, problems, providers, retention
from core.clipboard import set_clipboard_text
from core.continuity import pin, pinned
from core.conversations import Conversations, write_titles
from core.db import (
    add_history,
    connect,
    find_requests,
    recent_tool_calls,
    replace_last_question,
)
from core.failures import ACCOUNT_REASONS, REASONS
from core.full_speed import ask_for_full_speed
from core.latency import (
    average_latency,
    explain_slow,
    performance,
    recent_latency,
    record_latency,
    record_performance,
    reliability,
    why_slow,
)
from core.log import setup_logging
from core.loops import spawn
from core.paths import LOG_DIR, PLUGINS_DIR, PROJECT_DIR
from core.plugin import PluginSettings
from core.plugin_manager import PluginManager
from core.questions import open_questions, settle
from core.replies import spoken_part
from core.secrets import Secrets
from core.settings import CLAUDE_KEY, Settings, env_var
from core.turns import RECORDINGS_DIR, load_recording
from core.usage import log_usage, spend_report
from core.usual import usually_now
from core.what_works import newest_use
from core.work import ACTIVE
from plugins.memory.plugin import MAX_FACT_LENGTH
from plugins.selection.plugin import front_window
from plugins.updates.install import say_running
from plugins.watchers.plugin import emails, meetings_today
from ui import STARTED_AT, autostart, broken, since, single_instance
from ui.appearance import save_appearance
from ui.box import boxed_picture
from ui.bubble import Bubble
from ui.chat_tools import ChatTools
from ui.dictated import Dictated
from ui.everything import catalog
from ui.explain import explain_request, selected_text
from ui.growth import growth
from ui.hotkey import DICTATION_KEYS, TALK_BUTTONS, HoldButton, HoldHotkey, number_key_vk
from ui.made_files import file_id, preview_url, video_url
from ui.mini import MiniJarvis, other_app_full_screen
from ui.phone_control import PhoneControl
from ui.protocols import ProtocolPage
from ui.results import review_result
from ui.settings_tools import SettingsTools
from ui.talk_page import TalkPage
from ui.things import Things
from ui.toast import Toasts
from ui.tray import Tray
from voice import room
from voice.audio import input_devices, is_real_microphone, is_sound_mapper, microphone_choice
from voice.cartesia import CARTESIA_VOICES, RECOMMENDED, is_voice_id
from voice.corrections import add_correction, learn
from voice.custom_words import parse_words
from voice.edge import EDGE_VOICES, EDGE_VOICES_RO
from voice.edge import PITCH as EDGE_PITCH
from voice.edge import RATE as EDGE_RATE
from voice.profiles import check_microphone, check_sound
from voice.speech import (
    ENGLISH_ONLY_TTS,
    KOKORO_VOICES,
    LANGUAGES,
    PIPER_VOICES,
    SPEECH_CHUNKING,
    TTS_OPTIONS,
)
from voice.speech_plan import order_from, order_of, voice_places
from voice.stt import ENGLISH_ONLY, available_stt_options
from voice.takes import Takes

WEB_DIR = PROJECT_DIR / "ui" / "web"
ICON = PROJECT_DIR / "ui" / "jarvis.ico"
GAIN_OPTIONS = {"off": "Off", "auto": "Auto (recommended)", "12": "+12 dB", "20": "+20 dB",
                "28": "+28 dB"}
MISSING_KEY_MESSAGE = "Paste your Claude API key in Connect and Jarvis can start."
LISTEN_MODES = {"push_to_talk": "Push-to-talk (hold Ctrl+1)",
                "wake_word": "Wake word: start with \"Jarvis\""}
WEATHER_EVERY_SECS = 600
GOOGLE_EVERY_SECS = 300
GOOGLE_ERROR_SECS = 15
UNREAD_EMAIL = "in:inbox is:unread newer_than:2d"
SPEED_DAYS = 7
QUESTIONS_EVERY_SECS = 300
MAX_NAME_LENGTH = 30
LIMIT_WARNINGS = (100, 80)
GOODBYE_SECS = 2.5
CLOSE_WITHIN_SECS = 4  # the window; Windows sometimes needs a minute or more to close its browser
HELD_CHECK_SECS = 5  # alerts that wait while something is full screen
HELD_SAID = 5
NOTHING_SELECTED = "Select some text first, then press the read key."
DICTATION_NOT_TYPED = "Nothing was typed: let go of Ctrl after dictating."
# The only pages the Connect buttons may open.
SETUP_PAGES = {
    "claude": "https://console.anthropic.com/settings/keys",
    "google_project": "https://console.cloud.google.com/projectcreate",
    "google_calendar": "https://console.cloud.google.com/apis/library/calendar-json.googleapis.com",
    "google_gmail": "https://console.cloud.google.com/apis/library/gmail.googleapis.com",
    "google_consent": "https://console.cloud.google.com/auth/overview",
    "google_client": "https://console.cloud.google.com/auth/clients/create",
    "todoist": "https://app.todoist.com/app/settings/integrations/developer",
    "cartesia": "https://play.cartesia.ai/keys",
    "cartesia_plan": "https://play.cartesia.ai/subscription",
}
STILL_RUNNING_MESSAGE = "Jarvis is still running here. Ctrl+1 works; Quit is in this menu."


def load_voice_code():
    """While the window opens: the first import of the voice engine takes a few seconds."""
    import voice.engine  # noqa: F401


def main_screen():
    """The Windows main display: the one whose top-left corner is at 0,0."""
    return next((screen for screen in webview.screens if screen.x == 0 and screen.y == 0),
                webview.screens[0])


# Settings the voice engine doesn't need a restart for: the hotkeys are set again on their
# own, the graphics are the page's, and the rest are read when they are used. LIVE ones are
# handed to the running engine. Any other change restarts it (Claude then gets the open
# conversation again, as after any restart).
NO_RESTART = {"quiet_full_screen", "box_key", "sync_folder", "live_words", "talk_button", "read_key", "dictation_key",
              "explain_key", "stop_key", "graphics", "intelligence",
              "trust_youtube", "trust_wikipedia", "speak_phone_questions", "phone_own_voice", "alerts_phone", "custom_words",
              "alerts_voice", "alerts_desktop", "short_answers", "modes", "mode", "mode_before", "layout", "talk_look",
              "mini_mode", "mini_corner", "mini_seconds", "mini_window", "guide_done", "daily_limit", "pause_paid_jobs",
              "corrections", "keep_history", "providers", "provider_tests", "brain", "jobs_brain", "instant_commands", "never_upgrade",
              "offline_model", "listen_choice", "confirm_simple"}
PHONE_WAIT_SECS = 120  # the first certificate from Tailscale can take over a minute
LIVE = {"follow_up", "barge_in", "quiet_music", "voice_volume"}


def voice_draft(values) -> dict:
    """The voice fields of the settings page as they are shown, for a preview. Only what the
    page could have picked: anything else is left out, so the saved value is used."""
    values = values if isinstance(values, dict) else {}
    draft = {key: values[key] for key, allowed in (
        ("edge_voice", EDGE_VOICES), ("edge_voice_ro", EDGE_VOICES_RO),
        ("speech_chunking", SPEECH_CHUNKING)) if values.get(key) in allowed}
    for key, form in (("edge_rate", EDGE_RATE), ("edge_pitch", EDGE_PITCH)):
        if isinstance(values.get(key), str) and form.fullmatch(values[key].strip()):
            draft[key] = values[key].strip()
    if order := order_from(values.get("voice_order")):
        draft["voice_order"] = list(order)
    for key in CARTESIA_VOICES:
        if is_voice_id(values.get(key)):
            draft[key] = values[key]
    for key, allowed in (("tts", TTS_OPTIONS), ("kokoro_voice", KOKORO_VOICES), ("piper_voice", PIPER_VOICES)):
        if values.get(key) in allowed:
            draft[key] = values[key]
    if isinstance(values.get("voice_room"), dict):
        draft["voice_room"] = room.clean(values["voice_room"])
    return draft


def google_card(calendar, inbox) -> dict:
    """The Today and Mail cards: today's events and unread emails, or, when Google couldn't be
    read, one short reason and one action ("connect" or "retry"). Never an empty day then."""
    card = {
        "events": [] if calendar.is_error else [
            {"time": start.strftime("%H:%M"), "title": title}
            for start, title in meetings_today(calendar.content, datetime.now())],
        "emails": [] if inbox.is_error else [
            {"sender": sender, "subject": subject} for _, sender, subject in emails(inbox.content)],
    }
    for result, service in ((calendar, "Google Calendar"), (inbox, "Gmail")):
        if result.is_error:
            reason = REASONS.get(result.reason)
            service = "Google" if result.reason in ACCOUNT_REASONS else service
            card["error"] = (reason.say.format(service=service) if reason
                             else f"{service} couldn't be read.")
            card["action"] = (reason.action or "retry") if reason else "retry"
            break
    return card


class Api:
    """Methods the web page calls through window.pywebview.api."""

    def __init__(self, app: "JarvisApp"):
        self._app = app

    def ready(self) -> dict:
        logger.info(f"Startup: window ready {time.perf_counter() - STARTED_AT:.1f} s after launch")
        say_running()
        self._app.window_ready = round(time.perf_counter() - STARTED_AT, 1)
        state = self._app.initial_state()
        threading.Thread(target=self._app.start_engine, daemon=True).start()
        self._app.prefs.keys.start()
        return state

    def page_error(self, text: str, place: str):
        """An error in the window's own code, which nobody would see otherwise (ui/web/errors.js)."""
        logger.error("The window, {}: {}", str(place)[:200], str(text)[:1000])

    def press(self):
        self._app.press()

    def release(self):
        self._app.release()

    def send_text(self, text: str):
        self._app.send_text(text)

    def open_offline_brief(self):
        from ui.offline_brief import create_window

        create_window()

    def answer_button(self, answer: str):
        self._app.answer_button(answer)

    def replay_speech(self):
        """ "Say it again": the voice broke off; speak the cut phrase with the local voice."""
        if self._app.engine:
            self._app.engine.replay_speech()

    def mark(self, name: str):
        """The page drew "thinking" right after the user stopped talking (latency report)."""
        if self._app.engine and name == "ack":
            self._app.engine.mark(name)

    def timers(self) -> list[dict]:
        return self._app.timers()

    def cancel_timer(self, alarm_id: int) -> list[dict]:
        return self._app.cancel_timer(alarm_id)

    def audio_profile(self):
        pair = self._app.engine.pair if self._app.engine else ""
        return {"pair": pair, "saved": pair in self._app.settings.get("audio_profiles")}

    def reset_audio_profile(self, pair):
        engine = self._app.engine
        if engine and engine.pair == pair and not engine.checking and engine.status == "idle":
            profiles = self._app.settings.get("audio_profiles")
            profiles.pop(pair, None)
            self._app.settings.set("audio_profiles", profiles)
            self._app.restart_engine()
            return True
        return False

    def sound_check(self, language, mode, voice, calibrate=False, names="", cloud=False, draft=None):
        """draft: what the voice fields show now, saved or not; only values this app offers."""
        engine = self._app.engine
        if not engine or language not in LANGUAGES or mode not in TTS_OPTIONS or voice not in KOKORO_VOICES | PIPER_VOICES:
            return {"error": "Select a voice and wait for Jarvis to start."}
        try:
            return engine.run(check_sound(engine, language, mode, voice, calibrate is True,
                                          names, cloud is True, voice_draft(draft)),
                              timeout=120)
        except ValueError as problem:
            return {"error": str(problem)}
        except Exception:  # noqa: BLE001
            engine.cancel_check = True
            logger.exception("Sound check failed")
            return {"error": "Check your microphone, speakers and voice model, then try again."}

    def microphone_check(self):
        """ "Check my microphone": seven seconds of listening, one plain result. Saves nothing."""
        engine = self._app.engine
        if not engine:
            return {"error": "Wait until Jarvis is ready."}
        try:
            return engine.run(check_microphone(engine), timeout=30)
        except Exception:  # noqa: BLE001
            engine.cancel_check = True
            logger.exception("Microphone check failed")
            return {"error": "The microphone check didn't finish. Try again."}

    def stop_sound_check(self):
        if self._app.engine:
            self._app.engine.cancel_check = True

    def save_settings(self, values: dict) -> dict:
        return self._app.save_settings(values)

    def set_conversation(self, on: bool):
        self._app.set_conversation(on)

    def about_you(self) -> dict:
        return self._app.about_you()

    def change_about_you(self, action: str, item: int | None, text: str = "") -> dict:
        return self._app.change_about_you(action, item, text)

    def open_setup_page(self, name: str):
        if name in SETUP_PAGES:
            webbrowser.open(SETUP_PAGES[name])

    def connect_google(self) -> dict:
        return self._app.connect_google()

    def connect_claude(self, key: str) -> dict:
        return self._app.connect_claude(key)

    def connect_todoist(self, token: str) -> dict:
        return self._app.connect_todoist(token)

    def toggle_mute(self):
        self._app.toggle_mute()

    def open_link(self, url: str):
        if url.startswith(("https://", "http://")):
            webbrowser.open(url)

    def open_media(self, number: int):
        """Open a picture or video the chat shows, by its number: never a path from the page."""
        if isinstance(number, int) and 0 <= number < len(self._app.media):
            os.startfile(self._app.media[number])

    def copy_text(self, text: str) -> bool:
        return set_clipboard_text(text)

    def find_requests(self, query: str) -> list[dict]:
        return find_requests(self._app.db, query)

    def conversations(self, project_id: str | None = None) -> list[dict]:
        return self._app.conversations.newest(project_id=project_id)

    def open_conversation(self, conversation: int) -> list[dict]:
        return self._app.open_conversation(conversation)

    def leave_conversation(self):
        self._app.leave_conversation()

    def pick_file(self):
        self._app.pick_file()

    def take_back_file(self, path: str):
        self._app.take_back_files(path)

    def fix_heard(self, heard: str, meant: str) -> dict:
        return self._app.fix_heard(heard, meant)

    def player(self) -> dict | None:
        return self._app.player()

    def control_player(self, action: str) -> dict | None:
        return self._app.control_player(action)

    def set_volume(self, level: int):
        self._app.set_volume(level)

    def set_mini_window(self, on: bool):
        self._app.set_mini_window(on)

    def enter_mini(self) -> str:
        """Hand off to the existing no-focus window without changing notification preferences."""
        app = self._app
        mini = app.mini
        if app.manager.private or not mini or not app.window:
            return "unavailable"
        if not mini.enabled or mini.approvals_only:
            return "settings"
        if mini.asking or not mini.window or not mini.window.native:
            return "unavailable"
        app.window.minimize()
        try:
            mini.dismissed = False
            mini.show()
            return "shown" if mini.shown else "unavailable"
        finally:
            if not mini.shown:
                app.window.restore()

    def set_alert(self, key: str, value):
        app = self._app
        if key == "alerts_until" and value in (0, 15, 60, 240):
            value = int(time.time()) + value * 60 if value else 0
        elif key == "mini_window" and isinstance(value, bool):
            app.set_mini_window(value)
            return value
        elif key == "alerts_phone":
            if not (isinstance(value, list) and set(value) <= set(alerts.CATEGORIES)):
                raise ValueError("Unknown alert option")
            value = [c for c in alerts.CATEGORIES if c in value]
        elif key in ("speak_phone_questions", "phone_own_voice", "quiet_full_screen") and isinstance(value, bool):
            pass
        elif value not in alerts.OPTIONS.get(key, ()):
            raise ValueError("Unknown alert option")
        app.settings.set(key, value)
        if key.startswith("mini_") and app.mini:
            app.mini.configure(app.settings)
        return value

    def set_start_with_windows(self, enabled: bool) -> bool:
        autostart.set_enabled(enabled)
        return autostart.is_enabled()

    def backup_data(self) -> dict:
        try:
            path = backup.export_backup()
            return {"path": str(path), "error": None}
        except OSError as error:
            return {"path": "", "error": str(error)}

    def updates(self, action: str = "") -> dict | None:
        return self._app.updates(action)

    def phone(self, action: str = "", device_id: int | None = None) -> dict | None:
        return self._app.phone(action, device_id)

    def update_notes_seen(self):
        if plugin := self._app.plugin("updates"):
            plugin.notes_seen()

    def plugins(self) -> list[dict]:
        return self._app.plugin_list()

    def set_plugin_enabled(self, name: str, enabled: bool) -> dict:
        return self._app.set_plugin_enabled(name, enabled)

    def set_plugin_setting(self, name: str, key: str, value) -> dict:
        return self._app.set_plugin_setting(name, key, value)

    def mcp_servers(self) -> list[dict]:
        return self._app.mcp_list()

    def set_mcp_enabled(self, name: str, enabled: bool) -> dict:
        return self._app.set_mcp_enabled(name, enabled)

    def performance(self) -> dict:
        engine = self._app.engine
        endings = Counter(capture["ended_by"] for capture in engine.captures) if engine else {}
        return {**performance(self._app.db), "weeks": reliability(self._app.db), "endings": dict(endings),
                "start": {"window": self._app.window_ready, **(engine.stages if engine else {})}}

    def why_slow(self) -> list[str]:
        """The largest measured part of the recent answers, per route. No words, only times."""
        return explain_slow(why_slow(self._app.db))

    def private_local_question(self, question: str) -> str:
        from core.offline import private_answer

        return private_answer(question, self._app.settings.get("offline_model"))

    def set_private(self, enabled: bool):
        if self._app.engine and type(enabled) is bool:
            self._app.engine.set_private(enabled)

    def pause_paid_jobs(self, enabled: bool):
        if type(enabled) is bool:
            self._app.settings.set("pause_paid_jobs", enabled)

    def activity(self) -> dict:
        return self._app.activity()

    def automation(self) -> dict:
        return self._app.automation()

    def things(self) -> dict:
        return self._app.things.all()

    def everything(self) -> list[dict]:
        return catalog(self._app.manager)

    def todo_list(self) -> dict:
        return self._app.things.todos()

    def file_preview(self, wanted: str) -> dict:
        return self._app.things.file_preview(wanted)

    def use_made_file(self, wanted: str) -> str:
        """ "Ask about it": like dropping that file on the window. Returns what is wrong, or ""."""
        path = self._app.things.file(wanted)
        if not path:
            return "That file isn't there any more."
        self._app.give_files([str(path)])
        return ""

    def file(self, action: str, wanted: str, *args) -> dict:
        """A file of a task, read or worked on in its panel (ui/things.py work_file)."""
        return self._app.things.work_file(action, wanted, *args)

    def scheduled(self) -> list[dict]:
        return self._app.things.scheduled()

    def open_made_file(self, wanted: str) -> str:
        return self._app.things.open_file(wanted)

    def change_thing(self, kind: str, action: str, item=None, text: str = "") -> dict:
        return self._app.things.change(kind, action, item, text)

    def protocols(self) -> dict:
        return self._app.protocols.all()

    def save_protocol(self, number: int | None, name: str, steps: list,
                      triggers: list | None = None) -> dict:
        return self._app.protocols.save(number, name, steps, triggers)

    def test_protocol(self, name: str) -> dict:
        return self._app.protocols.test_run(name)

    def protocol_history(self, number: int) -> dict:
        return self._app.protocols.history(number)

    def protocol_versions(self, number: int) -> dict:
        return self._app.protocols.versions(number)

    def restore_protocol(self, number: int, version: int) -> dict:
        return self._app.protocols.restore(number, version)

    def add_protocol_template(self, key: str) -> dict:
        return self._app.protocols.add_template(key)

    def copy_protocol(self, number: int) -> dict:
        return self._app.protocols.copy(number)

    def delete_protocol(self, number: int) -> dict:
        return self._app.protocols.delete(number)

    def run_protocol(self, name: str) -> dict:
        return self._app.protocols.run(name)

    def try_protocol_step(self, step: dict) -> dict:
        return self._app.protocols.try_step(step)

    def pick_protocol_spot(self) -> dict:
        return self._app.protocols.pick()

    def record_protocol(self) -> dict:
        return self._app.protocols.record()

    def cancel_task(self, task_id=None) -> dict:
        return self._app.cancel_task(task_id)

    def save_appearance(self, data: dict) -> bool:
        return save_appearance(self._app.settings, data)

    def review_result(self, kind: str, fields: dict) -> dict:
        if not self._app.engine:
            return {"error": "Jarvis is still starting."}
        return self._app.engine.run(review_result(self._app.manager, kind, fields))

    def answer_approval(self, approval_id: str, yes: bool):
        self._app.answer_approval(approval_id, yes)

    def prioritize_task(self, task_id: str) -> dict:
        plugin = self._app.plugin("tasks")
        if plugin and self._app.engine:
            self._app.engine.run(plugin.prioritize(task_id))
        return self._app.automation()

    def show_report(self, task_id=None) -> bool:
        return self._app.show_report(task_id)

    def tasks_list(self) -> list[dict]:
        return self._app.tasks_list()

    def task_thread(self, task_id: str) -> dict | None:
        return self._app.task_thread(task_id)

    def message_task(self, task_id: str, text: str) -> dict:
        return self._app.message_task(task_id, text)

    def task(self, action: str, *args):
        """What the user does with a job on the list (plugins/tasks/desk.py ACTIONS)."""
        return self._app.task(action, *args)

    def drop_on_task(self, task_id=None):
        """The job a dragged file is over right now, or None."""
        self._app.drop_task = str(task_id) if task_id else None

    def review_task(self, task_id: str, done: bool = True) -> list[dict]:
        return self._app.review_task(task_id, bool(done))

    def look_at_task(self, task_id=None):
        self._app.look_at_task(task_id)

    def board_closed(self):
        self._app.board_closed()

    def wake_up(self, snooze: bool = False):
        self._app.wake_up_button(snooze)

    def rate_sleep(self, rating: int):
        self._app.rate_sleep_button(rating)

    def set_big_screen(self, on: bool) -> bool:
        return self._app.set_big_screen(on)

    def set_do_not_disturb(self, on: bool) -> dict:
        return self._app.set_do_not_disturb(on)

    def dashboard(self) -> dict:
        return self._app.dashboard()

    def growth(self, action: str, value=None) -> dict:
        return growth(self._app, action, value)

    def talk_log(self) -> dict:
        return self._app.talk_log()

    def talk(self, action: str, *args):
        """Everything the talk log page does (ui/talk_page.py ACTIONS)."""
        return self._app.talk.do(action, *args)

    def chat(self, action: str, *args):
        """What the chat does besides talking (ui/chat_tools.py ACTIONS)."""
        return self._app.chat.do(action, *args)

    def prefs(self, action: str, *args):
        """The settings page's helpers (ui/settings_tools.py ACTIONS)."""
        return self._app.prefs.do(action, *args)

    def recording(self, turn_id: int) -> dict | None:
        return load_recording(turn_id, self._app.recordings)

    def set_keep_recordings(self, keep: bool) -> dict:
        return self._app.set_keep_recordings(keep)

    def set_keep_history(self, keep: bool) -> dict:
        return self._app.set_keep_history(keep)

    def plan_deletion(self, scope: str) -> dict:
        return self._app.plan_deletion(scope)

    def delete_saved(self, scope: str, token: str) -> dict:
        return self._app.delete_saved(scope, token)

    def questions(self) -> list[dict]:
        return self._app.questions()

    def answer_question(self, key: str, answer: str) -> dict:
        return self._app.answer_question(key, answer)

    def copy_mistakes(self) -> bool:
        return self._app.copy_mistakes()

    def broken_report(self) -> str:
        return self._app.broken_report()

    def copy_broken(self) -> bool:
        return set_clipboard_text(self._app.broken_report())

    def restart_voice(self):
        self._app.restart_engine()

    def teach(self, heard: str, meant: str) -> dict:
        return self._app.teach(heard, meant)

    def corrections(self) -> list[dict]:
        return self._app.settings.get("corrections")

    def forget_correction(self, heard: str) -> list[dict]:
        return self._app.forget_correction(heard)

    def save_layout(self, changes: dict) -> dict:
        """What the user arranged in the window (ui/web/layout.js): one value per name."""
        kept = {**self._app.settings.get("layout"), **changes}
        kept = {str(key)[:40]: value for key, value in kept.items() if value is not None}
        if len(json.dumps(kept)) < 20_000:
            self._app.settings.set("layout", kept)
        return self._app.settings.get("layout")

    def quick_setting(self, key: str, value) -> dict:
        return self._app.quick_setting(key, value)

    def set_daily_limit(self, dollars: str) -> dict:
        return self._app.set_daily_limit(dollars)

    def spending(self, since: float) -> dict:
        return spend_report(self._app.db, since)

    def providers(self) -> dict:
        return self._app.provider_list()

    def add_provider(self, values: dict) -> dict:
        return self._app.add_provider(values)

    def remove_provider(self, provider_id: str, instead: dict | None = None) -> dict:
        return self._app.remove_provider(provider_id, instead)

    def replace_provider_key(self, account_id: str, key: str) -> dict:
        return self._app.replace_provider_key(account_id, key)

    def disconnect_account(self, account_id: str, instead: dict | None = None) -> dict:
        return self._app.disconnect_account(account_id, instead)

    def choose_brain(self, brain: str) -> dict:
        return self._app.choose_brain(brain)

    def choose_jobs_brain(self, brain: str) -> dict:
        return self._app.choose_jobs_brain(brain)

    def test_provider(self, provider_id: str) -> dict:
        return self._app.test_provider(provider_id)


class JarvisApp:
    """Connects the window, tray, hotkey, settings, plugins and the voice engine."""

    def __init__(self):
        self.db = connect()
        self.settings = Settings(self.db)
        self.recordings = RECORDINGS_DIR
        used_before = retention.used_before(self.db, self.recordings)  # before anything is written
        retention.settle_recordings(self.db, self.settings, self.recordings)
        if not used_before:
            self.settings.set("guide_done", False)
            if not self.settings.saved("listen_mode"):
                # Nothing listens without the key before the user chose that in the guide.
                self.settings.set("listen_mode", "push_to_talk")
        self.settings.update_old_defaults()
        self.conversations = Conversations(self.db)
        self.claude_knows = self.conversations.current
        self.manager = PluginManager(self.settings, self.db)
        self.manager.conversation_id = lambda: self.conversations.current
        self.manager.discover()
        self.held_alerts: list[str] = []
        self.open_approvals: list[dict] = []
        alerts.full_screen = self.full_screen
        self.manager.bus.subscribe("announce", self.notify)
        self.manager.bus.subscribe("found_files", self.show_found)
        self.manager.bus.subscribe("shared_picture", self.on_shared_picture)
        self.manager.bus.subscribe("phone_control", PhoneControl(self).answer)
        self.manager.bus.subscribe("quit", self.quit_after_goodbye)
        self.manager.bus.subscribe("update_state", self.show_update)
        self.manager.bus.subscribe("work", self.show_work)
        self.manager.bus.subscribe("draft", self.show_draft)
        self.manager.bus.subscribe("made_file", self.show_made_file)
        self.manager.bus.subscribe("approvals", self.show_approvals)
        self.manager.bus.subscribe("board", self.show_board)
        self.manager.bus.subscribe("show_media", self.show_media)
        self.media: list[Path] = []
        self.manager.bus.subscribe("board_focus", self.focus_card)
        self.manager.bus.subscribe("stage", self.show_stage)
        self.manager.bus.subscribe("open_growth", self.open_growth)
        self.manager.bus.subscribe("growth_stopped", self.growth_stopped)
        self.manager.bus.subscribe("growth_voice_restored", self.growth_voice_restored)
        self.manager.bus.subscribe("make_room", self.make_room)
        from ui.live_overlay import LiveOverlay
        self.live_overlay = LiveOverlay(self.answer_approval)
        self.manager.bus.subscribe("live_indicator", self.live_overlay.update)
        self.manager.bus.subscribe("wakeup", self.show_wakeup)
        self.manager.bus.subscribe("can_undo", self.show_undo)
        self.manager.bus.subscribe("mode", self.on_mode)
        self.manager.bus.subscribe("learn_words", self.on_learn_words)
        self.manager.bus.subscribe("memories_used", self.show_memories_used)
        self.manager.bus.subscribe("project", self.on_project)
        self.mcp = McpManager(self.settings, self.db)
        self.reply = ""
        self.last_channel = ""
        self.api_key = env_var(CLAUDE_KEY)
        self.window = None
        self.mini: MiniJarvis | None = None
        self.to_page = queue.Queue()
        threading.Thread(target=self.send_to_page, daemon=True).start()
        self.engine = None
        self.starting = threading.Lock()
        self.window_ready = 0.0
        self.broken = ""  # the error that stopped the voice part last
        self.muted = False
        self.visible = True
        self.big_screen = False
        self.quitting = False
        self.window_closed: threading.Event | None = None  # there while run() runs
        self.stopping, self.stopped = threading.Lock(), False
        self.told_about_tray = False
        self.weather_cache: tuple[float, dict | None] = (0.0, None)
        self.google_cache: tuple[float, dict | None] = (0.0, None)
        self.todo_cache: tuple[float, list[str] | None] = (0.0, None)
        self.things = Things(self)
        self.talk = TalkPage(self)
        self.chat = ChatTools(self)
        self.prefs = SettingsTools(self)
        self.takes = Takes()
        self.drop_task: str | None = None  # the job a dragged file is over
        self.protocols = ProtocolPage(self)
        self.project_files: list[str] = []
        self.question_cache: tuple[float, list[dict]] = (0.0, [])
        self.limit_warned = ("", 0)
        self.hotkey = HoldHotkey(self.press, self.release)
        self.dictate_hotkey: HoldHotkey | None = None
        self.explain_hotkey: HoldHotkey | None = None
        self.read_hotkey: HoldHotkey | None = None
        self.box_hotkey: HoldHotkey | None = None
        self.talk_button: HoldButton | None = None
        self.dictated = Dictated(front_window)
        self.bubble = Bubble()
        self.stop_hotkey: HoldHotkey | None = None
        self.tray = Tray(ICON, self.toggle_window, self.toggle_mute, lambda: self.muted, self.quit,
                         self.tray_facts, self.toggle_private, self.run_protocol_from_tray, self.growth_from_tray)
        self.toasts = Toasts(ICON, self.answer_approval, self.show_window)
        self.last_answer = ""

    def run(self):
        self.problem_log = problems.ProblemLog(self.db, self.settings)
        self.window_closed = threading.Event()
        look = self.settings.get("layout") or {}
        ground = "#fafafa" if look.get("theme") == "light" else "#111112"
        self.window = webview.create_window(
            "Jarvis", str(WEB_DIR / "index.html"), js_api=Api(self),
            width=1280, height=820, min_size=(760, 560), fullscreen=False,
            screen=main_screen(), background_color=ground,
        )
        self.window.events.closing += self.on_closing
        self.window.events.loaded += self.accept_drops
        threading.Thread(target=load_voice_code, daemon=True).start()
        self.mini = MiniJarvis(str(WEB_DIR / "mini.html"), self.window, self.answer_button,
                               self.answer_approval, self.open_mini_chat, self.timers)
        self.mini.configure(self.settings)
        self.mini.set_enabled(self.settings.get("mini_window"))
        self.tray.start()
        webview.start(icon=str(ICON))
        self.window_closed.set()
        self.stop_everything()

    def stop_everything(self):
        """Stops the voice, the plugins, the keys and the tray, once. Whoever comes second waits."""
        with self.stopping:
            if self.stopped:
                return
            self.stopped = True
            try:
                if self.engine:
                    self.engine.stop()
            except Exception as error:  # noqa: BLE001 - Jarvis closes anyway
                logger.warning(f"The voice engine didn't stop: {error!r}")
            for listener in (
                self.hotkey,
                self.dictate_hotkey,
                self.explain_hotkey,
                self.stop_hotkey,
                self.read_hotkey,
                self.box_hotkey,
                self.talk_button,
            ):
                if listener:
                    listener.stop()
            self.tray.stop()
            self.problem_log.close()

    def on_closing(self):
        """Closing the window hides it to the tray; only Quit ends Jarvis."""
        if self.quitting:
            return True
        self.window.hide()  # whatever `visible` says: a second start shows the window behind our back
        self.visible = False
        if not self.told_about_tray and alerts.allowed(self.settings, "alerts_desktop", STILL_RUNNING_MESSAGE):
            self.told_about_tray = True
            self.tray.notify(STILL_RUNNING_MESSAGE)
        return False

    def accept_drops(self):
        """Only the drop event that pywebview handles itself knows the full path of a file."""
        self.window.dom.document.events.drop += DOMEventHandler(
            self.on_drop, prevent_default=True, stop_propagation=True)

    def on_drop(self, event: dict):
        files = event.get("dataTransfer", {}).get("files", [])
        paths = [file["pywebviewFullPath"] for file in files if "pywebviewFullPath" in file]
        task, self.drop_task = self.drop_task, None
        if not task:
            return self.give_files(paths)
        for path in paths:
            problem = self.task("give_file", task, path)
            if problem:
                self.send({"type": "error", "message": problem})

    def pick_file(self):
        chosen = self.window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True)
        self.give_files(chosen or [])

    def give_files(self, paths: list[str]):
        """The user dropped or picked files: from now on "this file" means them."""
        plugin = self.plugin("files")
        if not plugin:
            self.send({"type": "error", "message": "The files plugin is off. Turn it on in Settings."})
            return
        problems = [problem for problem in map(plugin.give, paths) if problem]
        if problems:
            self.send({"type": "error", "message": problems[0]})
        self.keep_in_project(plugin)
        self.show_files()

    def keep_in_project(self, files):
        """What was dropped belongs to the open project, if there is one."""
        projects = self.plugin("projects")
        if projects and projects.current:
            for file in files.given_files():
                if file["path"] not in self.project_files:
                    projects.add(projects.current, "file", file["name"], file["path"])
                    self.project_files.append(file["path"])

    async def on_project(self, project: dict | None):
        """A project was opened or closed. Its files may be read while it is open. Files dropped
        just before ("this is for the trip") go into it."""
        files = self.plugin("files")
        if files:
            for path in self.project_files:
                files.take_back(path)
            self.project_files = list(project["files"]) if project else []
            just_dropped = [file["path"] for file in files.given_files()]
            for path in [*self.project_files, *just_dropped]:
                files.give(path)
            self.keep_in_project(files)
            self.show_files()
        if project and self.conversations.current and not self.conversations.project_of(self.conversations.current):
            self.conversations.set_project(self.conversations.current, project["name"])
            self.send({"type": "conversations"})
        self.send({"type": "project", "name": project["name"] if project else None})

    def close_project(self):
        projects = self.plugin("projects")
        if projects and projects.current and self.engine:
            self.engine.run(projects.close())

    def take_back_files(self, path: str | None = None):
        plugin = self.plugin("files")
        if plugin:
            plugin.take_back(path)
            self.show_files()

    def show_files(self):
        self.send({"type": "files", "files": self.plugin("files").given_files()})

    async def notify(self, text: str):
        """Also show plugin announcements (timers, reminders) as a Windows notification. What must
        wait because a game or a presentation is full screen is told in one go afterwards."""
        if not alerts.paused(self.settings) and alerts.must_wait(self.settings, text):
            self.held_alerts.append(str(text))
            if len(self.held_alerts) == 1:
                spawn(self.tell_held_alerts(), "held alerts")
            return
        if alerts.allowed(self.settings, "alerts_desktop", text):
            self.tray.notify(text)

    def full_screen(self) -> bool:
        try:
            return other_app_full_screen(self.window)
        except (AttributeError, OSError):  # not Windows, or its window is closing
            return False

    async def tell_held_alerts(self):
        while alerts.full_screen():
            await asyncio.sleep(HELD_CHECK_SECS)
        held, self.held_alerts = self.held_alerts, []
        more = f" And {len(held) - HELD_SAID} more." if len(held) > HELD_SAID else ""
        await self.manager.bus.publish("announce", f"While something was full screen: {' '.join(held[:HELD_SAID])}{more}")
        await self.show_approvals(self.open_approvals)

    async def show_found(self, files: list[dict]):
        """Files a search found, for buttons under the answer."""
        self.send({"type": "found_files", "files": files})

    def open_found(self, path: str) -> str:
        """The files plugin checks again that Jarvis may open it. Returns what went wrong, or ""."""
        result = self.engine.run(self.manager.run_tool("files__open", {"path": path})) if self.engine else None
        return "" if result and not result.is_error else result.content if result else "Jarvis is still starting."

    async def on_shared_picture(self, picture: dict):
        """The phone shared a picture: kept like a pasted one. Fills in "problem"."""
        picture["problem"] = await asyncio.to_thread(self.chat.keep_picture, picture["data"])

    async def show_approvals(self, approvals: list[dict]):
        """Every action waiting for a yes, for the window's list. What live mode asks is a card on
        the screen. While the window is hidden, what another job asks comes as a Windows
        notification with buttons (a spoken question has Mini Jarvis)."""
        self.open_approvals = approvals
        on_screen = self.live_overlay.show_question(approvals)
        self.send({"type": "approvals", "approvals": approvals})
        self.toasts.keep_only({one["id"] for one in approvals})
        if self.visible or self.manager.private or alerts.must_wait(self.settings, ""):
            return
        for one in approvals:
            if one.get("job_id") and one["id"] != on_screen and not self.toasts.ask(one):
                self.tray.notify(one["summary"])

    def tray_facts(self) -> dict:
        protocols = self.plugin("protocols")
        return {"private": self.manager.private,
                "answer": "" if self.manager.private else self.last_answer,
                "protocols": [one["name"] for one in protocols.overview()] if protocols else [],
                "growth": self.growth_for_tray()}

    def growth_for_tray(self) -> dict:
        """Growth's line in the tray menu. The undo is offered from the files alone, so it is there even
        when Growth itself could not open."""
        from plugins.growth import tray_words

        watcher = getattr(self.plugin("growth"), "watcher", None)
        return {"line": "" if self.manager.private else tray_words.line(watcher, time.time()), "change": growth_start.active()}

    def growth_from_tray(self, action: str):
        """Pause until tomorrow, Stop now, the last run, and the undo that works without Growth."""
        if action == "undo":
            answer = growth(self, "pack_undo")
            told = "Growth's last change is undone." if "error" not in answer and not answer.get("private") else growth_start.undo(time.time())
            self.send({"type": "growth_pack"})
            self.tray.notify(told)
        elif action == "open":
            self.show_window()
            self.send({"type": "open_growth", "place": "activity"})
        elif action in ("pause_until_tomorrow", "stop"):
            answer = growth(self, action)
            self.tray.notify(answer.get("error") or ("Private chat is on." if answer.get("private") else
                             "Growth is stopped." if action == "stop" else "Growth is paused until tomorrow."))
            self.send({"type": "growth_changed"})
        self.tray.refresh()

    def toggle_private(self):
        if self.engine:
            self.engine.set_private(not self.manager.private)

    def run_protocol_from_tray(self, name: str):
        if self.engine:
            self.protocols.run(name)

    def answer_approval(self, approval_id: str, yes: bool):
        if self.engine:
            self.engine.answer_approval(approval_id, bool(yes))

    async def show_work(self, work: dict):
        """The steps of a background task, for the window's work panel."""
        self.send({"type": "work", "work": work})

    async def show_draft(self, writing: dict):
        """What a background task is writing right now (core/writing.py)."""
        self.send({"type": "draft", "job": f"task-{writing['job']}", "draft": writing["draft"]})

    async def show_made_file(self, made: dict):
        """A document that is finished, as a card in the conversation (its id, never the path)."""
        path = Path(made["path"])
        self.send({"type": "made_file", "file": {"id": file_id(path), "name": path.name, "made": time.time()}})

    async def show_board(self, board: dict | None):
        """A report board full screen in the window, or (None) away again."""
        if board and not self.visible:
            self.show_window()
        self.send({"type": "board", "board": board})

    async def show_media(self, media: dict):
        """A picture or video a plugin made (bus topic "show_media", {"path", "kind"}), in the
        chat. Pictures go to the page as a small JPEG preview, short videos whole, to play
        there; a click (or the Open button) opens the file itself."""
        path = Path(media["path"])
        if not path.is_file():
            return
        self.media.append(path)
        event = {"type": "media", "kind": media["kind"], "name": path.name,
                 "number": len(self.media) - 1}
        if media["kind"] == "image":
            event["src"] = await asyncio.to_thread(preview_url, path)
        else:
            event["src"] = await asyncio.to_thread(video_url, path)
        if not self.visible:
            self.show_window()
        self.send(event)

    async def focus_card(self, index: int | None):
        """The card Jarvis is talking about while he presents the board."""
        self.send({"type": "board_focus", "index": index})

    async def show_stage(self, on: bool):
        """ "Big screen" or "back to normal" by voice: the page switches and calls set_big_screen."""
        if on and not self.visible:
            self.show_window()
        self.send({"type": "stage", "on": on})

    async def open_growth(self, _):
        if not self.manager.private:
            if not self.visible:
                self.show_window()
            self.send({"type": "open_growth"})

    async def growth_voice_restored(self, key):
        if key in ("edge_rate", "speech_chunking"):
            self.settings_changed({key})
            self.send({"type": "growth_changed", "learned": {key: self.settings.get(key)}})

    async def growth_stopped(self, _):
        self.send({"type": "growth_stopped"})

    async def make_room(self, _):
        """Live mode works on the screen: Jarvis's own window goes to the tray."""
        if self.window:
            self.window.hide()
            self.visible = False

    async def show_wakeup(self, wakeup: dict):
        """The morning alarm: the sunrise while it rings, then how long the user slept."""
        if wakeup.get("ringing") and not self.visible:
            self.show_window()
        self.send({"type": "wakeup", **wakeup})

    def wake_up_button(self, snooze: bool):
        """ "I'm up" or "9 more minutes" on the sunrise."""
        plugin = self.plugin("morning")
        if plugin and self.engine:
            self.engine.run(plugin.answer_button(bool(snooze)))

    def rate_sleep_button(self, rating: int):
        """One of the 1-5 buttons under "How did you sleep?"."""
        plugin = self.plugin("morning")
        if plugin and self.engine and str(rating) in "12345":
            self.engine.run(plugin.rate_button(int(rating)))

    def set_big_screen(self, on: bool) -> bool:
        """The page went to the big screen (or back): the window fills the screen with it."""
        if bool(on) != self.big_screen and self.window:
            self.window.toggle_fullscreen()
            self.big_screen = bool(on)
        return self.big_screen

    def board_closed(self):
        """Esc or the cross took the board away: stop presenting it."""
        plugin = self.plugin("tasks")
        if plugin and self.engine:
            self.engine.loop.call_soon_threadsafe(plugin.stop_presenting)

    def tasks_list(self) -> list[dict]:
        """The jobs for the window's Tasks list; none in private chat."""
        plugin = self.plugin("tasks")
        return plugin.overview() if plugin and not self.manager.private else []

    def task_thread(self, task_id: str) -> dict | None:
        plugin = self.plugin("tasks")
        found = plugin.thread(str(task_id)) if plugin and not self.manager.private else None
        return found and found | {"files": self.things.with_ids(found["files"])}

    def message_task(self, task_id: str, text: str) -> dict:
        """What the user typed in a job's thread. "error" says why it didn't get there."""
        plugin = self.plugin("tasks")
        if not plugin or not self.engine or self.manager.private:
            return {"error": "Jarvis can't take that right now."}
        result = self.engine.run(plugin.message(str(task_id), str(text)))
        return {"error": result.content if result.is_error else ""}

    def task(self, action: str, *args):
        plugin = self.plugin("tasks")
        if not plugin or not self.engine or self.manager.private:
            return "Jarvis can't do that right now."
        return self.engine.run(plugin.desk.do(action, *args))

    def review_task(self, task_id: str, done: bool) -> list[dict]:
        plugin = self.plugin("tasks")
        if plugin:
            plugin.review(str(task_id), done)
        return self.tasks_list()

    def look_at_task(self, task_id):
        if plugin := self.plugin("tasks"):
            plugin.look_at(str(task_id) if task_id else None)

    def show_report(self, task_id=None) -> bool:
        """The window's "Show the report" button."""
        plugin = self.plugin("tasks")
        board = plugin.newest_board(task_id) if plugin else None
        if board:
            self.send({"type": "board", "board": board})
        return bool(board)

    async def show_undo(self, undo: dict):
        """An action can be undone for a few minutes, or (what: None) no longer."""
        self.talk.can_undo(undo["what"], undo["secs"])
        self.send({"type": "undo", **undo})

    async def show_memories_used(self, memories: list[dict]):
        self.send({"type": "memories_used", "memories": memories})

    def toggle_window(self):
        if self.visible:
            self.window.hide()
            self.visible = False
        else:
            self.show_window()

    def open_mini_chat(self):
        self.show_window()
        self.to_page.put({"type": "open_mini_chat"})

    def show_window(self):
        self.window.show()
        self.window.restore()
        self.visible = True
        if self.mini:
            self.mini.hide()

    def set_mini_window(self, on: bool):
        self.settings.set("mini_window", bool(on))
        if self.mini:
            self.mini.set_enabled(bool(on))

    def end_soon(self):
        """Ends Jarvis when everything is stopped, also while the window still hangs in closing:
        an update waited a minute for that once."""
        self.window_closed.wait(CLOSE_WITHIN_SECS)
        self.stop_everything()
        os._exit(0)

    def quit(self):
        self.quitting = True
        if self.window_closed:
            threading.Thread(target=self.end_soon, daemon=True).start()
        if self.mini:
            self.mini.close()
        self.window.destroy()

    async def quit_after_goodbye(self, _):
        """The user told Jarvis to close itself: leave time to say goodbye."""
        threading.Timer(GOODBYE_SECS, self.quit).start()

    def toggle_mute(self):
        self.muted = not self.muted
        if self.engine:
            self.engine.set_muted(self.muted)
        self.tray.refresh()
        self.send({"type": "muted", "value": self.muted})

    def someone_can_answer(self) -> bool:
        """Claude needs its key; a provider the user chose instead doesn't need Claude's."""
        settings = self.settings.all()
        if providers.missing(settings):
            return False
        return bool(self.api_key or providers.chosen(settings))

    def cannot_answer(self) -> str | None:
        """What to tell the user when nobody can answer, or None."""
        if self.someone_can_answer():
            return None
        return providers.GONE if providers.missing(self.settings.all()) else MISSING_KEY_MESSAGE

    def start_engine(self):
        with self.starting:
            if self.engine or not self.someone_can_answer():
                return
            from voice.engine import VoiceEngine

            self.engine = VoiceEngine(self.send, self.manager, self.mcp)
            self.engine.last_talk = lambda: self.conversations.before_note(self.conversations.current)
        self.engine.start(self.settings.all(), self.api_key)
        self.hotkey.start()
        self.set_dictate_hotkey()
        self.set_explain_hotkey()
        self.set_stop_hotkey()
        self.set_more_hotkeys()
        self.title_conversations()
        self.talk.turns()  # into memory now, so that the first opening of the talk log is fast too

    def set_dictate_hotkey(self):
        """(Re)make the dictation hotkey from the setting; "off" means there is none."""
        if self.dictate_hotkey:
            self.dictate_hotkey.stop()
        key = self.settings.get("dictation_key")
        self.dictate_hotkey = None
        if key != "off":
            self.dictate_hotkey = HoldHotkey(self.press_dictate, self.release, number_key_vk(key))
            self.dictate_hotkey.start()

    def set_explain_hotkey(self):
        """(Re)make the explain hotkey from the setting. There is none when it is "off" or
        the same key as dictation."""
        if self.explain_hotkey:
            self.explain_hotkey.stop()
        key = self.settings.get("explain_key")
        self.explain_hotkey = None
        if key not in ("off", self.settings.get("dictation_key")):
            self.explain_hotkey = HoldHotkey(self.explain, lambda: None, number_key_vk(key))
            self.explain_hotkey.start()

    def set_stop_hotkey(self):
        """(Re)make the global Stop/Mute hotkey (default Ctrl+4)."""
        if self.stop_hotkey:
            self.stop_hotkey.stop()
        key = self.settings.get("stop_key")
        self.stop_hotkey = None
        used = {"off", self.settings.get("dictation_key"), self.settings.get("explain_key")}
        if key not in used:
            self.stop_hotkey = HoldHotkey(self.stop_or_mute, lambda: None, number_key_vk(key))
            self.stop_hotkey.start()

    def set_more_hotkeys(self):
        """(Re)make the key that reads the selected text aloud and the extra talk button."""
        for listener in (self.read_hotkey, self.box_hotkey, self.talk_button):
            if listener:
                listener.stop()
        self.read_hotkey = self.box_hotkey = self.talk_button = None
        key = self.settings.get("read_key")
        used = {"off", *(self.settings.get(other) for other in ("dictation_key", "explain_key", "stop_key"))}
        if key not in used:
            self.read_hotkey = HoldHotkey(self.read_selection, lambda: None, number_key_vk(key))
            self.read_hotkey.start()
        box = self.settings.get("box_key")
        if box not in used and box != key:
            self.box_hotkey = HoldHotkey(self.ask_about_box, lambda: None, number_key_vk(box))
            self.box_hotkey.start()
        button = self.settings.get("talk_button")
        if button != "off" and button in TALK_BUTTONS:
            self.talk_button = HoldButton(button, self.press, self.release)
            self.talk_button.start()

    def read_selection(self):
        """The read key went down. Own thread, like the explain key."""
        if self.engine:
            threading.Thread(target=self.read_selected_text, daemon=True).start()

    def read_selected_text(self):
        text = selected_text()
        if text:
            self.engine.read_aloud(text)
        else:
            self.send({"type": "error", "message": NOTHING_SELECTED})

    def stop_or_mute(self):
        """Silence Jarvis if it is busy, otherwise toggle microphone mute."""
        if self.engine and self.engine.status in ("speaking", "thinking"):
            self.engine.send_text("stop")
        else:
            self.toggle_mute()

    def explain(self):
        """The explain key went down. Own thread: looking for selected text waits until
        the keys are let go, and the hotkey listener must not wait."""
        if self.engine:
            threading.Thread(target=self.ask_to_explain, daemon=True).start()

    def ask_to_explain(self):
        self.send_text(explain_request(self.plugin("selection") is not None))

    def ask_about_box(self):
        """The box key: draw a box on the screen, then say or type what you want to know about it."""
        if self.engine and not self.manager.private:
            threading.Thread(target=self.take_box, daemon=True).start()

    def take_box(self):
        picture = boxed_picture()
        if picture is None:
            return
        problem = self.chat.keep_image(picture)
        if problem:
            self.send({"type": "error", "message": problem})
            return
        self.open_mini_chat()
        self.send({"type": "ask_about_picture"})

    def microphones(self) -> list[dict]:
        """The list for the window; empty when Windows' sound system doesn't answer, so the
        window still opens. Virtual cables are left out: Jarvis never listens to them."""
        chosen = self.settings.get("input_device")
        try:
            return [device for device in input_devices() if not is_sound_mapper(device["name"])
                    and (is_real_microphone(device["name"]) or device["index"] == chosen)]
        except OSError as error:
            logger.warning(f"Couldn't list the microphones: {error}")
            return []

    def initial_state(self) -> dict:
        return {
            "settings": self.settings.all(),
            "appearance": self.settings.get("signal_appearance"),
            "private": self.manager.private,
            "devices": self.microphones(),
            "stt_options": available_stt_options(),
            "english_only": sorted(ENGLISH_ONLY),
            "languages": {code: name for code, (name, _) in LANGUAGES.items()},
            "cloud_sample": bool(env_var("DEEPGRAM_API_KEY")),
            "tts_options": TTS_OPTIONS,
            "english_only_tts": sorted(ENGLISH_ONLY_TTS),
            "kokoro_voices": KOKORO_VOICES,
            "piper_voices": PIPER_VOICES,
            "voice_places": voice_places(),
            "voice_order": list(order_of(self.settings.all())),
            "cartesia_voices": RECOMMENDED,
            "speech_chunkings": SPEECH_CHUNKING,
            "edge_voices": EDGE_VOICES,
            "edge_voices_ro": EDGE_VOICES_RO,
            "gain_options": GAIN_OPTIONS,
            "listen_modes": LISTEN_MODES,
            "listen_review": (self.settings.get("listen_choice") is None
                              and self.settings.get("listen_mode") == "wake_word"),
            "dictation_keys": DICTATION_KEYS,
            "talk_buttons": TALK_BUTTONS,
            "start_with_windows": autostart.is_enabled(),
            "muted": self.muted,
            "history": [] if self.manager.private else self.conversations.messages(self.conversations.current),
            "conversation": self.conversations.current,
            "error": self.cannot_answer(),
            "approvals": self.manager.approvals.open_list(),
            "jobs": self.open_jobs(),
        }

    def open_jobs(self) -> list[dict]:
        """Background jobs still going, so a reloaded page shows their cards again."""
        tasks = self.plugin("tasks")
        if not tasks or self.manager.private or not hasattr(tasks, "overview"):
            return []
        return [job | {"kind": "background", "steps": [], "counts": {}, "plan": [], "secs": 0}
                for job in tasks.overview() if job["status"] in ACTIVE]

    def send(self, event: dict):
        """Called on the voice engine's loop: hands the event over without waiting for the page."""
        if event["type"] == "broken":
            self.broken = event["error"]
            event = {**event, "message": broken.what_happened(event["error"])}
        if event["type"] == "dictation":
            threading.Thread(target=self.type_dictation, args=(event["text"], event.get("command")), daemon=True).start()
            return
        if event["type"] == "hearing" and event["dictate"]:
            self.bubble.show(event["text"])
        if event["type"] == "privacy":
            self.reply = self.last_answer = ""
            self.tray.refresh()
            self.claude_knows = None
            self.conversations.leave()
        if event == {"type": "status", "value": "loading"}:
            self.claude_knows = None
        elif event.get("type") == "status" and self.claude_knows is None:
            self.recall_after_restart()
        if event.get("type") == "level":
            self.live_overlay.set_level(event["value"])
        self.remember(event)
        if not (event.get("type") in ("level", "output_level") and not self.visible):
            self.to_page.put(event)
        if self.mini and not event.get("private"):
            self.mini.on_event(event)

    def type_dictation(self, text: str, command: str | None = None):
        """Own thread: waits until Ctrl is let go, then types what was dictated, or takes the
        last piece back ("delete that", "undo that")."""
        self.bubble.hide()
        ctrl_held = lambda: self.hotkey.ctrl_down
        if command:
            problem = self.dictated.delete_last(ctrl_held)
            if problem:
                self.send({"type": "error", "message": problem})
        elif not self.dictated.type(text, ctrl_held):
            self.send({"type": "error", "message": DICTATION_NOT_TYPED})
        self.send({"type": "dictated"})

    def send_to_page(self):
        """Own thread: evaluate_js waits for the window, which must not slow down the audio."""
        while True:
            batch = [self.to_page.get()]
            while len(batch) < 32:
                try:
                    batch.append(self.to_page.get_nowait())
                except queue.Empty:
                    break
            events = []
            for event in batch:
                kind = event.get("type")
                if kind in ("level", "output_level") and events and events[-1].get("type") == kind:
                    events[-1] = event
                else:
                    events.append(event)
            for event in events:
                try:
                    if self.window:
                        self.window.evaluate_js(f"jarvis.onEvent({json.dumps(event)})")
                except Exception:  # noqa: BLE001
                    logger.exception("Couldn't send an event to the window")

    def remember(self, event: dict):
        """History, timings and sound events from the engine. With text history off the
        conversation goes on (Claude's context, the window) but no words are saved."""
        if self.manager.private or event.get("private"):
            return
        keep_text = self.settings.get("keep_history")
        if event["type"] in ("user", "assistant", "assistant_end") and not keep_text:
            if event["type"] == "user" and event["text"]:
                self.begin_conversation()
            self.reply = ""
            return
        if event["type"] == "user" and event["text"]:
            self.begin_conversation()
            self.last_channel = event.get("channel", "")
            if event.get("went_on"):
                replace_last_question(self.db, event["text"], self.conversations.current)
            else:
                add_history(self.db, "user", event["text"], self.conversations.current,
                            self.last_channel)
        elif event["type"] == "assistant" and not event.get("private"):
            if not self.reply:
                self.begin_conversation()
            self.reply += event["text"]
        elif event["type"] == "assistant_end" and self.reply:
            self.last_answer = spoken_part(self.reply).strip()
            self.tray.refresh()
            add_history(self.db, "assistant", self.reply, self.conversations.current,
                        self.last_channel)
            self.reply = ""
        elif event["type"] == "audio_event":
            self.db.execute("INSERT INTO audio_events VALUES (?, ?)", (time.time(), event["kind"]))
        elif event["type"] == "performance":
            record_performance(self.db, event)
        elif event["type"] == "latency":
            record_latency(self.db, self.settings.get("stt"), event)

    def recall_after_restart(self):
        """A restarted voice engine has an empty context: give Claude the open conversation, or the last one
        as background."""
        current = self.conversations.current
        if self.engine and not self.manager.private:
            goes_on = current and time.time() - self.conversations.last <= IDLE_RESET_SECS
            self.engine.recall(self.conversations.recall_note(current) if goes_on else self.conversations.before_note())
        self.claude_knows = current

    def current_project_name(self) -> str:
        projects = self.plugin("projects")
        if not projects or not projects.current:
            return ""
        return projects.name_of(projects.current) or ""

    def begin_conversation(self):
        """Before a message: the page starts empty when the last conversation is over."""
        if self.conversations.begin_if_needed(project_id=self.current_project_name()):
            self.to_page.put({"type": "new_conversation", "id": self.conversations.current})
            self.title_conversations()
        self.claude_knows = self.conversations.current

    def open_conversation(self, conversation: int) -> list[dict]:
        """Go on with an old conversation. Claude gets the end of it with the next question,
        unless it is the one Claude still has in its context."""
        if self.manager.private:
            return []
        target_project = self.conversations.project_of(conversation)
        if conversation != self.conversations.current:
            current_project = self.current_project_name()
            self.take_back_files()
            projects = self.plugin("projects")
            if target_project and projects and projects.find(target_project) and hasattr(self.engine, "run"):
                if current_project != target_project:
                    self.engine.run(projects.open(target_project))
                else:
                    self.engine.run(projects.tell_window())
            elif current_project:
                self.close_project()
        forgotten = time.time() - self.conversations.last > IDLE_RESET_SECS
        messages = self.conversations.open(conversation)
        if messages and self.engine:
            known = conversation == self.claude_knows and not forgotten
            self.engine.recall("" if known else self.conversations.recall_note(conversation))
            self.claude_knows = conversation
        return messages

    def leave_conversation(self):
        """Back on the start page: what comes next has nothing to do with it, or its files."""
        self.conversations.leave()
        if self.engine and getattr(self.engine, "brain", None):
            self.engine.brain.router.reset_requested = True
            self.engine.brain.router.recalled = ""
        self.close_project()
        self.take_back_files()

    def title_conversations(self):
        """Only with Claude: another provider was chosen to keep conversations away from it."""
        if self.api_key and self.engine and not self.manager.pause_reason() and not providers.chosen(self.settings.all()):
            threading.Thread(target=self.write_titles, daemon=True).start()

    def write_titles(self):
        try:
            if write_titles(self.conversations, self.api_key):
                self.to_page.put({"type": "conversations"})
        except Exception:  # noqa: BLE001
            logger.exception("Couldn't write titles for the conversations")

    def press(self):
        if self.engine and not self.muted:
            self.engine.press()

    def press_dictate(self):
        if self.engine and not self.muted:
            self.engine.press(dictate=True)

    def release(self):
        if self.engine:
            self.engine.release()

    def send_text(self, text: str):
        if self.engine and text.strip():
            self.engine.send_text(text.strip())

    def answer_button(self, answer: str):
        if answer == "stop":
            self.send_text(answer)
        elif self.engine:
            self.engine.answer_button(answer)

    def plugin(self, name: str):
        info = self.manager.plugins.get(name)
        return info.plugin if info else None

    def updates(self, action: str = "") -> dict | None:
        """The window's updates: their state after one of these actions (a click there is the yes
        that voice asks for). "all" adds every version with its changes. None while the plugin
        isn't running."""
        plugin = self.plugin("updates")
        if not plugin or not self.engine or not hasattr(plugin, "stage"):
            return None
        actions = {"check": plugin.check_now, "install": plugin.update, "back": plugin.go_back,
                   "reinstall": lambda: plugin.update(force=True), "now": plugin.install_now,
                   "stop": plugin.cancel}
        reply = ""
        if action in actions:
            try:
                reply = self.engine.run(actions[action]())
            except TimeoutError:
                reply = "GitHub took too long to answer."
        return plugin.state(everything=action == "all") | {"reply": reply}

    async def show_update(self, more: dict):
        """Something about updates changed: the window asks for the state itself."""
        self.send({"type": "update", **more})

    def phone(self, action: str = "", device_id: int | None = None) -> dict | None:
        """The panel "Your phone" (plugins/companion panel(), which knows the actions). None while the
        companion plugin isn't running."""
        plugin = self.plugin("companion")
        if not plugin or not self.engine:
            return None
        try:
            return self.engine.run(plugin.panel(action, device_id), timeout=PHONE_WAIT_SECS)
        except TimeoutError:
            return self.engine.run(plugin.panel()) | {"said": "Tailscale took too long to answer. Try again."}

    def timers(self) -> list[dict]:
        """Running timers and reminders, for the dashboard."""
        plugin = self.plugin("timers")
        if not plugin:
            return []
        return [{"id": alarm_id, "due": due, "kind": kind, "label": label}
                for alarm_id, due, kind, label in plugin.alarms()]

    def cancel_timer(self, alarm_id: int) -> list[dict]:
        plugin = self.plugin("timers")
        if plugin:
            plugin.cancel(alarm_id)
        return self.timers()

    def weather(self) -> dict | None:
        """The weather card's data, fetched at most every 10 minutes."""
        fetched_at, cached = self.weather_cache
        plugin = self.plugin("weather")
        if not plugin or not self.engine:
            return None
        if cached and "error" not in cached and time.time() - fetched_at < WEATHER_EVERY_SECS:
            return cached
        try:
            summary = self.engine.run(plugin.summary(), timeout=10)
        except Exception:  # noqa: BLE001
            summary = {"error": "I can't reach the weather service right now."}
        self.weather_cache = (time.time(), summary)
        return summary

    def google(self) -> dict | None:
        """Today's meetings and the unread emails for the Today and Mail cards, fetched at
        most every five minutes (retried quickly on error or right after OAuth finishes)."""
        fetched_at, cached = self.google_cache
        plugin = self.plugin("google")
        if not plugin or not self.engine:
            return None
        signing_in = bool(getattr(plugin, "signing_in", False))
        connected_at = float(getattr(plugin, "connected_at", 0.0) or 0.0)
        ttl = GOOGLE_ERROR_SECS if (cached and "error" in cached) else GOOGLE_EVERY_SECS
        if (cached is not None and not signing_in and connected_at <= fetched_at
                and time.time() - fetched_at < ttl):
            return cached
        try:
            async def fetch_both():
                return await asyncio.gather(
                    self.manager.run_safe_tool("google__calendar_today", {"background": True}),
                    self.manager.run_safe_tool(
                        "google__gmail_search",
                        {"query": UNREAD_EMAIL, "count": 3, "background": True},
                    ),
                )

            calendar, inbox = self.engine.run(fetch_both(), timeout=15)
        except Exception:  # noqa: BLE001
            return cached
        found = google_card(calendar, inbox)
        if not getattr(plugin, "signing_in", False):
            self.google_cache = (time.time(), found)
        return found

    def dashboard(self) -> dict:
        """Everything the start page shows: what Jarvis can offer to do, timers, weather, and
        the numbers on the left."""
        tasks, memory, protocols = (self.plugin(name) for name in ("tasks", "memory", "protocols"))
        today = self.today()
        self.warn_about_spending(today["spent"])
        return {
            "timers": self.timers(),
            "weather": self.weather(),
            "google": self.google(),
            "todos": self.todos(),
            "name": memory.call_name() if memory else "",
            "noticed": len(memory.suggestions()) if memory else 0,
            "routines": [one["name"] for one in protocols.overview()] if protocols else [],
            "task": tasks.newest(scoped=True) if tasks and not self.manager.private else None,
            "briefing": tasks.briefing_suggestion() if tasks and not self.manager.private else None,
            "pins": self.things.pins(),
            "today": today,
            "setup": self.missing_setup(),
            "since": since.lines(self),
            "usual": self.usual(),
        }

    def usual(self) -> dict | None:
        """The mode or protocol the user usually starts now (core/usual.py)."""
        if self.manager.private or self.settings.get("mode"):
            return None
        starts = [start for name in ("modes", "protocols") if self.plugin(name) for start in self.plugin(name).starts()]
        return usually_now(starts, datetime.now())

    def today(self) -> dict:
        """For the list on the left: questions about mistakes, and what the AI cost today."""
        midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        return {
            "questions": len(self.questions()),
            "spent": spend_report(self.db, midnight, include_growth=False)["total"],
            "limit": self.settings.get("daily_limit"),
        }

    def warn_about_spending(self, spent: dict | None):
        """Say it once a day at 80 % of the daily limit and once at 100 %. Nothing is blocked."""
        limit = self.settings.get("daily_limit")
        if not limit or not spent or not self.engine:
            return
        used = spent["dollars"] / limit * 100
        reached = next((percent for percent in LIMIT_WARNINGS if used >= percent), 0)
        date = datetime.now().date().isoformat()
        warned_date, warned = self.limit_warned
        if reached <= (warned if warned_date == date else 0):
            return
        self.limit_warned = (date, reached)
        text = ("You have reached your AI spending limit for today." if reached == 100
                else "You have used 80 percent of your AI spending limit for today.")
        asyncio.run_coroutine_threadsafe(self.manager.bus.publish("announce", text),
                                         self.engine.loop)

    def set_daily_limit(self, dollars: str) -> dict:
        """Empty or 0 turns the limit off."""
        try:
            limit = float(dollars or 0)
        except ValueError:
            limit = -1
        if not 0 <= limit < 1_000_000:
            return {"limit": self.settings.get("daily_limit"), "error": "Type an amount, like 0.50."}
        self.settings.set("daily_limit", limit)
        self.limit_warned = ("", 0)
        return {"limit": limit, "error": None}

    def todos(self) -> list[str] | None:
        """What is due today in Todoist, fetched at most every five minutes. None when it isn't
        connected or can't be reached."""
        fetched_at, cached = self.todo_cache
        plugin = self.plugin("todo")
        if not plugin or not self.engine or plugin.not_ready():
            return None
        if time.time() - fetched_at < GOOGLE_EVERY_SECS:
            return cached
        try:
            found = [task["content"] for task in self.engine.run(plugin.tasks(True), timeout=15)]
        except Exception:  # noqa: BLE001
            found = None
        self.todo_cache = (time.time(), found)
        return found

    def set_conversation(self, on: bool):
        if self.engine:
            self.engine.set_conversation(on)

    def about_you(self) -> dict:
        """Everything Jarvis keeps about the user, for them to check and correct."""
        if self.manager.private:
            return {"name": "", "facts": [], "suggestions": [], "tidied": [], "lessons": []}
        memory, mistakes_plugin = self.plugin("memory"), self.plugin("mistakes")
        return {
            "name": memory.call_name() if memory else "",
            "facts": self.memories(),
            "suggestions": [{"id": number, "text": text}
                            for number, text in (memory.suggestions() if memory else [])],
            "tidied": memory.tidied() if memory else [],
            "lessons": [{"id": lesson_id, "text": text} for lesson_id, text in
                        (mistakes_plugin.lessons() if mistakes_plugin else [])],
        }

    def change_about_you(self, action: str, item: int | None, text: str = "") -> dict:
        """One click on the About you page. The click is the yes that voice would ask for."""
        if self.manager.private:
            return self.about_you()
        memory, mistakes_plugin = self.plugin("memory"), self.plugin("mistakes")
        text = text.strip()[:MAX_FACT_LENGTH]
        if memory and action == "add" and text:
            memory.remember(text, why="Added on the About you page")
        elif memory and action == "name":
            memory.set_call_name(text[:MAX_NAME_LENGTH])
        elif memory and action == "edit" and text:
            memory.update(item, text)
        elif memory and action == "forget":
            memory.forget(item)
        elif memory and action in ("pin", "unpin"):
            if any(number == item for number, _, _ in memory.facts()):
                pin(memory.ctx.store, item, action == "pin")
        elif memory and action == "put_back":
            memory.put_back(item)
        elif memory and action in ("save", "skip") and item in dict(memory.suggestions()):
            fact = memory.take_suggestion(item)
            if action == "save":
                memory.remember(fact)
        elif mistakes_plugin and action == "forget_lesson":
            mistakes_plugin.forget(item)
        return self.about_you()

    def connect_google(self) -> dict:
        """Opens Google's sign-in, with the client from the file the user downloaded."""
        plugin = self.plugin("google")
        problem = plugin.connect(Path.home() / "Downloads") if plugin else "The google plugin is off."
        self.google_cache = (0.0, None)
        return {"error": problem}

    def connect_claude(self, key: str) -> dict:
        """Save the Claude key only if Claude accepts it, then start (or restart) the engine.
        Plugins that are already loaded keep the old key until Jarvis is started again."""
        key = key.strip()
        problem = llm.key_problem(key)
        if problem:
            return {"error": problem}
        already_running = self.engine is not None
        Secrets("app").set(CLAUDE_KEY, key)
        self.api_key = key
        self.restart_engine()
        return {"error": None, "restart": already_running}

    def connect_todoist(self, token: str) -> dict:
        """Save the token only if Todoist accepts it."""
        plugin = self.plugin("todo")
        if not plugin or not self.engine:
            return {"error": "Jarvis is still starting, or the todo plugin is off."}
        secrets = Secrets("todo")
        before = secrets.get("token")
        secrets.set("token", token.strip())
        try:
            self.engine.run(plugin.tasks(True), timeout=15)
        except Exception as error:  # noqa: BLE001
            secrets.set("token", before) if before else secrets.delete("token")
            logger.warning(f"Todoist not connected: {type(error).__name__}")
            return {"error": str(error) or "Todoist didn't answer. Try again."}
        self.todo_cache = (0.0, None)
        return {"error": None}

    def missing_setup(self) -> list[dict]:
        """What the plugins that are on still need from the user, as {plugin, text}.
        First of all the Claude key, when nobody else answers."""
        missing = []
        if not self.someone_can_answer():
            missing.append({"plugin": "claude", "text": "Paste your Claude API key"})
        if self.plugin("weather") and not self.plugin_settings("weather").get("city"):
            missing.append({"plugin": "weather", "text": "Type your city for the weather"})
        if self.plugin("google"):
            google = self.plugin_settings("google")
            if not (google.get("client_id") and google.get("client_secret")):
                missing.append({"plugin": "google",
                                "text": "Connect Google for your calendar and email"})
            elif not Secrets("google").get("token"):
                missing.append({"plugin": "google", "text": "Sign in to Google"})
            elif self.plugin("google").problem():
                missing.append({"plugin": "google", "text": "Sign in to Google again"})
        if self.plugin("todo") and self.plugin("todo").not_ready():
            missing.append({"plugin": "todo", "text": "Connect Todoist for your to-do list"})
        return missing

    def plugin_settings(self, name: str) -> PluginSettings:
        schema = self.manager.plugins[name].manifest["settings"]
        return PluginSettings(name, schema, self.settings)

    def teach(self, heard: str, meant: str) -> dict:
        """The user typed in the talk log what they really said."""
        try:
            learned = learn(heard, meant)
        except ValueError as error:
            return {"learned": None, "error": str(error)}
        self.settings.set("corrections",
                          add_correction(self.settings.get("corrections"), learned))
        return {"learned": learned, "error": None}

    def fix_heard(self, heard: str, meant: str) -> dict:
        """The user corrected their sentence in the conversation: learn it and do it again."""
        answer = self.teach(heard, meant)
        self.send_text(meant)
        return answer

    def player(self) -> dict | None:
        """The song or video that plays now and the speaker volume, or None."""
        media, system = self.plugin("media"), self.plugin("system")
        if not media or not self.engine:
            return None
        if time.monotonic() < getattr(self, "_player_retry_at", 0.0):
            return None
        try:
            now = self.engine.run(media.playing(), timeout=4)
            if now and system:
                now["volume"] = self.engine.run(system.volume(), timeout=4)
            self._player_retry_at = 0.0
            return now
        except TimeoutError:
            if not getattr(self, "_player_retry_at", 0.0):
                logger.warning("Windows' media controls don't answer; trying again every 30 s")
            self._player_retry_at = time.monotonic() + 30.0
            return None
        except Exception:  # noqa: BLE001
            self._player_retry_at = time.monotonic() + 30.0
            logger.exception("Couldn't read what is playing")
            return None

    def control_player(self, action: str) -> dict | None:
        media = self.plugin("media")
        if media and self.engine and action in ("play", "pause", "next", "previous"):
            self.engine.run(media.control(action), timeout=5)
        return self.player()

    def set_volume(self, level: int):
        system = self.plugin("system")
        if system and self.engine:
            self.engine.run(system.volume(int(level)), timeout=5)

    def forget_correction(self, heard: str) -> list[dict]:
        kept = [c for c in self.settings.get("corrections") if c["heard"] != heard]
        self.settings.set("corrections", kept)
        return kept

    def quick_setting(self, key: str, value) -> dict:
        """The microphone or the listening mode, changed under the typing box."""
        allowed = {"input_device": [None, *(device["index"] for device in self.microphones())],
                   "listen_mode": list(LISTEN_MODES)}
        if value in allowed.get(key, []):
            if key == "input_device":
                self.choose_microphone(value)
            else:
                self.settings.set(key, value)
            self.restart_engine()
        return self.settings.all()

    def choose_microphone(self, index: int | None):
        """The user's pick in one of the lists; a number that isn't there any more changes nothing."""
        devices = self.microphones()
        if index is None or any(device["index"] == index for device in devices):
            for key, value in microphone_choice(index, devices).items():
                self.settings.set(key, value)

    def memories(self) -> list[dict]:
        """Saved facts, newest first."""
        plugin = self.plugin("memory")
        if not plugin:
            return []
        pins = pinned(plugin.ctx.store)
        return [{"id": fact_id, "ts": ts, "text": text, "pinned": fact_id in pins}
                for fact_id, ts, text in reversed(plugin.facts())]

    def play_take(self, what: str, place: str, value) -> dict:
        """The voice room's Play: a new take with the page's knobs, or one of the kept ones again."""
        if not self.engine:
            return {"error": "Wait until Jarvis is ready, then press Play again."}
        if what == "again":
            return self.engine.run(self.takes.again(self.engine, value), timeout=60)
        value = value if isinstance(value, dict) else {}
        style = {"plugin.personality.style": self.settings.get("plugin.personality.style")}
        settings = self.settings.all() | style | voice_draft(value.get("draft"))
        # A voice on this PC can be downloaded first (Supertonic: 400 MB)
        return self.engine.run(self.takes.play(self.engine, settings, place, str(value.get("text") or "")), timeout=900)

    def save_settings(self, values: dict) -> dict:
        """Only the settings that are given: the page sends each change as it happens."""
        before = self.settings.all()
        if values.get("intelligence") in ("standard", "adaptive"):
            self.settings.set("intelligence", values["intelligence"])
        if isinstance(values.get("pronunciations"), str):
            self.settings.set("pronunciations", values["pronunciations"][:1000])
        for key in ("trust_youtube", "trust_wikipedia"):
            if type(values.get(key)) is bool:
                self.settings.set(key, values[key])
        if values.get("graphics") in ("full", "balanced", "minimal"):
            self.settings.set("graphics", values["graphics"])
        if order := order_from(values.get("voice_order")):
            self.settings.set("voice_order", list(order))
        if isinstance(values.get("voice_room"), dict):
            self.settings.set("voice_room", room.merged(before["voice_room"], values["voice_room"]))
        for key in CARTESIA_VOICES:
            if is_voice_id(values.get(key)):
                self.settings.set(key, values[key])
        for key, allowed in (("edge_voice", EDGE_VOICES),
                             ("edge_voice_ro", EDGE_VOICES_RO), ("speech_chunking", SPEECH_CHUNKING)):
            if values.get(key) in allowed:
                self.settings.set(key, values[key])
        for key, form in (("edge_rate", EDGE_RATE), ("edge_pitch", EDGE_PITCH)):
            if isinstance(values.get(key), str) and form.fullmatch(values[key].strip()):
                self.settings.set(key, values[key].strip())
        if "input_device" in values:
            self.choose_microphone(values["input_device"])
        for key in ("language", "stt", "gain", "listen_mode", "tts",
                    "kokoro_voice", "piper_voice", "custom_words", "dictation_key", "dictation_cleanup",
                    "follow_up", "barge_in", "quiet_music", "confirm_simple", "explain_key", "stop_key"):
            if key in values:
                self.settings.set(key, values[key])
        if values.get("listen_mode") in LISTEN_MODES:
            self.settings.set("listen_choice", values["listen_mode"])
        after = self.settings.all()
        self.settings_changed({key for key, value in after.items() if before.get(key) != value})
        return after

    def settings_changed(self, changed: set[str]):
        """Settings were written: the engine takes them live, or starts again when it must."""
        if not self.engine:
            return
        voice = changed & set(room.LIVE_VOICE)
        live = LIVE | voice if voice and self.engine.takes_voice(self.settings.all()) else LIVE
        if changed - NO_RESTART - live:
            self.engine.start(self.settings.all(), self.api_key)
            self.claude_knows = None
        elif changed & live:
            self.engine.apply_live(self.settings.all())
        self.set_dictate_hotkey()
        self.set_explain_hotkey()
        if hasattr(self, "set_stop_hotkey"):
            self.set_stop_hotkey()
        if hasattr(self, "set_more_hotkeys"):
            self.set_more_hotkeys()

    async def on_learn_words(self, event: dict):
        """Bus topic "learn_words": names the user agreed to; read from the next sentence on."""
        words = parse_words(self.settings.get("custom_words"))
        known = {word.lower() for word in words}
        words += [word for word in event["words"] if word.lower() not in known]
        self.settings.set("custom_words", ", ".join(words))

    async def on_mode(self, event: dict):
        """Bus topic "mode": work, study, night or normal (core/modes.py)."""
        was_quiet = modes.all_modes(self.settings).get(self.settings.get("mode"), {}).get("quiet")
        todo = modes.switch(self.settings, event["name"])
        event["done"] = True
        if self.plugin("modes"):
            self.plugin("modes").started(event["name"])
        if self.engine:
            self.engine.apply_live(self.settings.all())
        watchers, protocols = self.plugin("watchers"), self.plugin("protocols")
        if watchers and (todo["quiet"] or was_quiet):  # quiet the user asked for by itself stays
            watchers.set_do_not_disturb(float("inf") if todo["quiet"] else None)
        if protocols and todo["protocol"] and protocols.find(todo["protocol"]):
            protocols.start(todo["protocol"], "mode")
        self.send({"type": "mode", "name": event["name"], "settings": self.settings.all()})

    def switch_mode(self, name: str):
        """The same from the settings page."""
        if self.engine and name in (*modes.FIRST, modes.NORMAL):
            self.engine.run(self.on_mode({"name": name}))

    def plugin_list(self) -> list[dict]:
        """Every plugin with its state and its settings form (secret values are never sent)."""
        plugins, used = [], newest_use(self.db)
        for info in self.manager.plugins.values():
            entry = {"name": info.name, "status": info.status, "error": info.error, "used": used.get(info.name, 0)}
            if info.manifest:
                schema = info.manifest["settings"]
                values = PluginSettings(info.name, schema, self.settings).all()
                entry |= {
                    "description": info.manifest["description"],
                    "version": info.manifest["version"],
                    "permissions": info.manifest["permissions"],
                    "enabled": self.manager.is_enabled(info.name),
                    "needs": (info.plugin.not_ready() or "") if info.status == "loaded" and info.plugin else "",
                    "settings": [
                        {"key": key, **field,
                         "value": bool(values[key]) if field.get("secret") else values[key]}
                        for key, field in schema.items()
                    ],
                }
            plugins.append(entry)
        return plugins

    def set_plugin_enabled(self, name: str, enabled: bool) -> dict:
        """Turn a plugin on or off. The voice engine restarts if Claude's tools changed."""
        if not self.engine:
            self.settings.set(f"plugin.{name}.enabled", enabled)
            return {"plugins": self.plugin_list()}
        tools_before = set(self.manager.tools())
        self.engine.run(self.manager.set_enabled(name, enabled))
        if set(self.manager.tools()) != tools_before:
            self.engine.start(self.settings.all(), self.api_key)
        return {"plugins": self.plugin_list()}

    def set_plugin_setting(self, name: str, key: str, value) -> dict:
        update = self.manager.update_setting(name, key, value)
        try:
            self.engine.run(update) if self.engine else asyncio.run(update)
        except ValueError as error:
            return {"error": str(error)}
        return {"error": None}

    def mcp_list(self) -> list[dict]:
        """Every MCP server with its on/off switch, status and what it can do."""
        return [
            {"name": name, "title": state.server.title, "description": state.server.description,
             "status": state.status, "error": state.error, "enabled": self.mcp.is_enabled(name),
             "tools": [tool.name for tool in state.tools]}
            for name, state in self.mcp.servers.items()
        ]

    def set_mcp_enabled(self, name: str, enabled: bool) -> dict:
        """Start or stop an MCP server. The voice engine restarts if Claude's tools changed."""
        if not self.engine:
            self.settings.set(f"mcp.{name}.enabled", enabled)
            return {"servers": self.mcp_list()}
        tools_before = set(self.mcp.tools())
        self.engine.run(self.mcp.set_enabled(name, enabled), timeout=START_TIMEOUT_SECS + 10)
        if set(self.mcp.tools()) != tools_before:
            self.engine.start(self.settings.all(), self.api_key)
        return {"servers": self.mcp_list()}

    def automation(self) -> dict:
        """The newest background task and do-not-disturb, for the Activity panel."""
        tasks, watchers = self.plugin("tasks"), self.plugin("watchers")
        until = watchers.disturb_until() if watchers else 0.0
        if getattr(getattr(self, "manager", None), "private", False):
            tasks = None
        jobs = tasks.overview() if hasattr(tasks, "overview") else None
        return {
            **({"jobs": jobs} if jobs is not None else {}),
            "task": (jobs[0] if jobs else None) if jobs is not None else tasks.newest() if tasks else None,
            "quiet": {"available": bool(watchers), "on": until > time.time(),
                      "until": None if until == float("inf") else until},
        }

    def cancel_task(self, task_id=None) -> dict:
        plugin = self.plugin("tasks")
        if plugin and self.engine:
            self.engine.submit(plugin.cancel({"id": task_id}))
        return self.automation()

    def set_do_not_disturb(self, on: bool) -> dict:
        plugin = self.plugin("watchers")
        if plugin:
            plugin.set_do_not_disturb(float("inf") if on else None)
        return self.automation()

    def talk_log(self) -> dict:
        return {"keep_recordings": self.settings.get("keep_recordings"),
                "recordings_asked": self.settings.get("recordings_asked"),
                "recordings_count": len(retention.recording_files(self.recordings)),
                "keep_history": self.settings.get("keep_history")}

    def questions(self, fresh: bool = False) -> list[dict]:
        """What only the user can answer about what went wrong, looked for every five minutes."""
        found_at, questions = self.question_cache
        if fresh or time.time() - found_at > QUESTIONS_EVERY_SECS:
            questions = open_questions(self.db, learn, self.settings.get("corrections"))
            self.question_cache = (time.time(), questions)
        return questions

    def answer_question(self, key: str, answer: str) -> dict:
        """"" waves the question away. Otherwise a misheard sentence becomes a correction, and
        what Jarvis should have done becomes a lesson."""
        question = next((item for item in self.questions() if item["key"] == key), None)
        plugin, problem = self.plugin("mistakes"), None
        if question and answer and question["kind"] == "misheard":
            problem = self.teach(question["heard"], question["meant"])["error"]
        elif question and answer.strip():
            problem = plugin.add_lesson(f'When the user says "{question["heard"]}": {answer}') \
                if plugin else "The mistakes plugin is off."
        if question and not problem:
            settle(self.db, key)
            if plugin:
                plugin.dont_ask_about(question["heard"])
        return {"questions": self.questions(fresh=True), "error": problem}

    def mistakes_report(self) -> str:
        """What went wrong since the last review, with the lessons already taught."""
        plugin = self.plugin("mistakes")
        return mistakes.report(self.db, [text for _, text in plugin.lessons()] if plugin else [])

    def copy_mistakes(self) -> bool:
        return set_clipboard_text(self.mistakes_report())

    def broken_report(self) -> str:
        plugins = [(name, info.status, info.error) for name, info in self.manager.plugins.items()]
        return broken.report(self.broken, self.settings, plugins, LOG_DIR / "jarvis.log")

    def set_keep_recordings(self, keep: bool) -> dict:
        """Only about future recordings: the ones already kept stay until the user deletes them."""
        self.settings.set("keep_recordings", bool(keep))
        self.settings.set("recordings_asked", True)
        return self.talk_log()

    def set_keep_history(self, keep: bool) -> dict:
        """Only about what is said from now on: older history stays."""
        self.settings.set("keep_history", bool(keep))
        return self.talk_log()

    def plan_deletion(self, scope: str) -> dict:
        """What "Delete…" would remove (what, how many, what stays), before anything goes."""
        try:
            return retention.plan(self.db, self.recordings, scope) | {"error": None}
        except ValueError as error:
            return {"scope": scope, "count": 0, "error": str(error)}

    def delete_saved(self, scope: str, token: str) -> dict:
        """The user said yes to that plan: delete exactly it, or nothing if it changed."""
        done = retention.delete(self.db, self.recordings, scope, token)
        self.talk.forget()
        return done

    def provider_list(self) -> dict:
        """The user's AI providers (never their keys), their accounts with what each model is used
        for, and which one answers."""
        settings = self.settings.all()
        growth, tested = self.growth_uses(), settings["provider_tests"]
        accounts = providers.accounts(settings)
        for account in accounts:
            account["tested"] = tested.get(account["id"])
            account["models"] = [model | {"used_for": [does for role, does in providers.ROLES.items()
                                                       if settings.get(role) == model["id"]] + growth.get(model["id"], [])}
                                 for model in account["models"]]
        return {"providers": settings["providers"], "accounts": accounts, "presets": providers.PRESETS,
                "brain": settings["brain"], "jobs_brain": settings["jobs_brain"]}

    def growth_uses(self) -> dict:
        """Which Growth jobs each saved model was chosen for; {} while Growth is off or starting."""
        from plugins.growth import models as growth_models

        watcher = getattr(self.plugin("growth"), "watcher", None)
        return growth_models.used_for(watcher.ctx.store) if watcher else {}

    def add_provider(self, values: dict) -> dict:
        try:
            providers.add(self.settings, values)
        except ValueError as error:
            return self.provider_list() | {"error": str(error)}
        return self.provider_list() | {"error": None}

    def remove_provider(self, provider_id: str, instead: dict | None = None) -> dict:
        return self.forget_models(providers.remove, provider_id, {provider_id}, instead)

    def disconnect_account(self, account_id: str, instead: dict | None = None) -> dict:
        models = {p["id"] for p in self.settings.get("providers") if providers.account_of(p) == account_id}
        return self.forget_models(providers.disconnect, account_id, models, instead)

    def forget_models(self, forget, what: str, models: set, instead: dict | None) -> dict:
        """Removes models, or says first what that changes ("affected") and removes nothing. instead: the
        owner's word for each role that was theirs ("claude", another model, "pause"). Growth jobs that
        used one always pause: nothing of Growth's is ever sent to another service in its place."""
        growth = self.growth_uses()
        affected = {"roles": providers.uses(self.settings.all(), models),
                    "growth": sorted({title for model in models for title in growth.get(model, [])})}
        if (affected["roles"] or affected["growth"]) and instead is None:
            return self.provider_list() | {"affected": affected}
        was_answering = self.settings.get("brain") in models
        try:
            forget(self.settings, what, instead)
        except providers.InUse as error:
            return self.provider_list() | {"affected": affected, "error": str(error)}
        accounts = {one["id"] for one in providers.accounts(self.settings.all())}
        self.settings.set("provider_tests", {key: value for key, value in self.settings.get("provider_tests").items()
                                             if key in accounts or key.startswith("service.")})
        if was_answering:
            self.restart_engine()
        return self.provider_list()

    def replace_provider_key(self, account_id: str, key: str) -> dict:
        try:
            providers.replace_key(self.settings, account_id, key)
        except ValueError as error:
            return self.provider_list() | {"error": str(error)}
        return self.provider_list() | {"error": None}

    def choose_jobs_brain(self, brain: str) -> dict:
        """Who does the next background jobs: no restart, each job picks it up when it starts."""
        self.settings.set("jobs_brain", brain)
        return self.provider_list()

    def choose_brain(self, brain: str) -> dict:
        self.settings.set("brain", brain)
        self.restart_engine()
        return self.provider_list()

    def restart_engine(self):
        """Use the new settings. Starts the engine if it couldn't run before (no key)."""
        if self.engine:
            self.engine.start(self.settings.all(), self.api_key)
        else:
            self.start_engine()

    def test_provider(self, provider_id: str) -> dict:
        provider = next((p for p in self.settings.get("providers") if p["id"] == provider_id), None)
        if not provider:
            return {"ok": False, "message": "That provider is gone."}
        result = providers.test(provider)
        self.settings.set("provider_tests", self.settings.get("provider_tests") | {
            providers.account_of(provider): {"ok": result["ok"], "at": time.time()}})
        if result["ok"]:
            counts = result["tokens_in"], result["tokens_out"]
            log_usage(self.db, "provider_test", provider["model"], *counts,
                      provider=provider["name"], dollars=providers.dollars(provider, *counts))
        return result

    def activity(self) -> dict:
        return {
            "tool_calls": recent_tool_calls(self.db),
            "latency": recent_latency(self.db),
            "average": average_latency(self.db),
        }


def try_to_start():
    """--try: the updater runs a new version like this before it installs it. Loads the code
    and opens nothing: no window, no microphone, none of the user's data. A plugin that can't be
    loaded doesn't count, because Jarvis starts without it too."""
    load_voice_code()
    for file in sorted(PLUGINS_DIR.glob("*/plugin.py")):
        with contextlib.suppress(Exception):
            importlib.import_module(f"plugins.{file.parent.name}.plugin")


def main():
    import sys

    if "--try" in sys.argv[1:]:
        try_to_start()
        os._exit(0)
    if "--hub" in sys.argv[1:]:
        sys.argv = [sys.argv[0], *[arg for arg in sys.argv[1:] if arg != "--hub"]]
        from core.hub import main as hub_main

        hub_main()
        return
    setup_logging()
    problems.catch_everything(LOG_DIR)
    if not single_instance.claim():
        single_instance.show_running_window()
        return
    ask_for_full_speed()
    growth_start.check(time.time(), sys.argv[1:])  # before any plugin: a change of Growth's that didn't work is undone
    JarvisApp().run()


if __name__ == "__main__":
    main()
