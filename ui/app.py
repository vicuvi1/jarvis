"""Jarvis desktop app: pywebview window + push-to-talk voice engine.

Run with:  .venv\\Scripts\\pythonw -m ui.app   (or the "Jarvis" shortcut)
"""
import json

import webview

from core.db import add_history, connect
from core.latency import record_latency
from core.log import setup_logging
from core.paths import PROJECT_DIR
from core.settings import Settings, env_var
from ui.hotkey import HoldHotkey
from voice.audio import input_devices
from voice.speech import LANGUAGES
from voice.stt import ENGLISH_ONLY, available_stt_options

WEB_DIR = PROJECT_DIR / "ui" / "web"
GAIN_OPTIONS = {"off": "Off", "auto": "Auto (recommended)", "12": "+12 dB", "20": "+20 dB",
                "28": "+28 dB"}
MISSING_KEY_MESSAGE = (
    "ANTHROPIC_API_KEY is not set. Open PowerShell, run "
    'setx ANTHROPIC_API_KEY "sk-ant-..." and then restart Jarvis.'
)


class Api:
    """Methods the web page calls through window.pywebview.api."""

    def __init__(self, app: "JarvisApp"):
        self._app = app

    def ready(self) -> dict:
        state = self._app.initial_state()
        self._app.start_engine()
        return state

    def press(self):
        self._app.press()

    def release(self):
        self._app.release()

    def save_settings(self, values: dict) -> dict:
        return self._app.save_settings(values)


class JarvisApp:
    """Connects the window, the hotkey, the settings and the voice engine."""

    def __init__(self):
        self.db = connect()
        self.settings = Settings(self.db)
        self.reply = ""
        self.api_key = env_var("ANTHROPIC_API_KEY")
        self.window = None
        self.engine = None
        self.hotkey = HoldHotkey(self.press, self.release)

    def run(self):
        self.window = webview.create_window(
            "Jarvis", str(WEB_DIR / "index.html"), js_api=Api(self),
            width=460, height=720, min_size=(380, 520),
        )
        webview.start(icon=str(PROJECT_DIR / "ui" / "jarvis.ico"))
        if self.engine:
            self.engine.stop()
        self.hotkey.stop()

    def start_engine(self):
        if self.engine or not self.api_key:
            return
        from core.plugin_manager import PluginManager
        from voice.engine import VoiceEngine

        self.engine = VoiceEngine(self.send, PluginManager(self.settings, self.db))
        self.engine.start(self.settings.all(), self.api_key)
        self.hotkey.start()

    def initial_state(self) -> dict:
        return {
            "settings": self.settings.all(),
            "devices": input_devices(),
            "stt_options": available_stt_options(),
            "english_only": sorted(ENGLISH_ONLY),
            "languages": {code: name for code, (name, _) in LANGUAGES.items()},
            "gain_options": GAIN_OPTIONS,
            "error": None if self.api_key else MISSING_KEY_MESSAGE,
        }

    def send(self, event: dict):
        self.remember(event)
        if self.window:
            self.window.evaluate_js(f"jarvis.onEvent({json.dumps(event)})")

    def remember(self, event: dict):
        if event["type"] == "user" and event["text"]:
            add_history(self.db, "user", event["text"])
        elif event["type"] == "assistant":
            self.reply += event["text"]
        elif event["type"] == "assistant_end" and self.reply:
            add_history(self.db, "assistant", self.reply)
            self.reply = ""
        elif event["type"] == "latency":
            record_latency(self.db, self.settings.get("stt"), event)

    def press(self):
        if self.engine:
            self.engine.press()

    def release(self):
        if self.engine:
            self.engine.release()

    def save_settings(self, values: dict) -> dict:
        for key in ("input_device", "language", "stt", "gain"):
            self.settings.set(key, values[key])
        if self.engine:
            self.engine.start(self.settings.all(), self.api_key)
        return self.settings.all()


def main():
    setup_logging()
    JarvisApp().run()


if __name__ == "__main__":
    main()
