"""The settings page's helpers: what differs from how Jarvis came, connections with a test, the
settings as a file, and the first-start guide.

The page calls one method, prefs(action, ...); the actions are the methods named in ACTIONS.
"""
import asyncio
import json
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx
import webview
from loguru import logger

from brain.intelligence import never_again
from core import modes, offline, providers
from core.backup import cloud_folders, last_backup
from core.clipboard import set_clipboard_text
from core.plugin import BasePlugin, PluginSettings
from core.secrets import Secrets
from core.settings import CARTESIA_KEY, CLAUDE_KEY, DEFAULTS, VOICE_KEYS, env_var
from core.turns import RECORDINGS_DIR, read_samples, recording_path
from core.what_works import ABILITIES, last_uses, verdict
from plugins.memory.folder import JARVIS_FOLDER
from ui.everything import catalog
from ui.hotkey import DICTATION_KEYS, TALK_BUTTONS
from ui.key_sync import KeySync
from ui.made_files import made_folders
from ui.sync import Sync
from voice import cartesia, letters, room, services
from voice.edge import EDGE_VOICES, EDGE_VOICES_RO
from voice.my_voice import PRINT_FILE, forget, learn
from voice.room_card import room_card, voice_key_place
from voice.speech_plan import (
    PLACE_NAMES,
    order_from,
    order_of,
    plan_speech,
    voice_key,
    voice_places,
)

# Asking for something small is the test of these; the other plugins test themselves.
TEST_READS = {"google": "google__calendar_today", "todo": "todo__list", "weather": "weather__forecast",
              "timers": "timers__list", "notes": "notes__list_notes", "system": "windows__list"}
# Those of core/what_works.py that need an account or a key
ACCOUNTS = {"google", "todo", "weather", "telegram", "phone", "companion", "money", "notion", "lights"}
ACTIONS = {"values", "changed", "reset", "connections", "test", "export", "import_file", "sentences", "guide_done",
           "set_voice", "modes", "save_mode", "switch_mode", "voice", "set_voice_extra", "learn_voice", "forget_voice",
           "dictated", "retype", "keep_haiku", "set_offline_model", "care", "backup_copy", "sync_folder", "sync_send",
           "sync_take", "key_sync", "voice_route", "cartesia", "room", "listen", "services", "choose_vault", "microphones"}
VOICE_EXTRAS = ("live_words", "talk_button", "read_key", "box_key", "only_my_voice", "both_languages")
# Kept by Jarvis itself, about this PC, or not a choice made on the settings page
NOT_CHOICES = {"audio_profiles", "input_device", "mini_place", "layout", "talk_look", "alerts_until", "corrections",
               "recordings_asked", "guide_done", "mode", "mode_before", "providers", "provider_tests", "keep_recordings", "custom_words",
               "instant_commands", "listen_choice"}
NOT_IN_FILE = {"audio_profiles", "input_device", "mini_place", "alerts_until", "recordings_asked", "guide_done", "provider_tests",
               "mode", "mode_before", "keep_recordings", "keep_history", "sync_folder", "listen_choice"}
# Folders are another PC's own
FOLDER_SETTINGS = {("housekeeping", "backup_folder"), ("housekeeping", "backup_second_folder"), ("memory", "folder"),
                   ("knowledge", "vault_folder")}
FILE_KIND = "jarvis-settings"
LARGEST_FILE_BYTES = 2_000_000
SENTENCES = 2


class SettingsTools:
    def __init__(self, app):
        self.app = app
        self.sync = Sync(app, self.settings_data, self.read_file)
        self.keys = KeySync(app, self.sync.folder)

    def do(self, action: str, *args):
        if action not in ACTIONS:
            raise ValueError(f"The settings page has no action {action!r}")
        return getattr(self, action)(*args)

    def values(self) -> dict:
        return self.app.settings.all()

    def keep_haiku(self, kind: str, on: bool) -> list[str]:
        """Questions of this kind ("deep", "research") never get a bigger model by themselves."""
        if kind in ("deep", "research"):
            never_again(self.app.settings, kind, bool(on))
        return self.app.settings.get("never_upgrade")

    def set_offline_model(self, model: str) -> dict:
        """Try it first; a model that doesn't answer isn't saved. "" turns it off."""
        model = str(model).strip()[:80]
        tried = asyncio.run(offline.try_it(model)) if model else {"ok": True, "message": "Off."}
        if tried["ok"]:
            self.app.settings.set("offline_model", model)
        return tried

    # What is not as it came

    def plugin_forms(self):
        """(name, schema, values) of every plugin that has settings."""
        for info in self.app.manager.plugins.values():
            if info.manifest and info.manifest["settings"]:
                schema = info.manifest["settings"]
                yield info.name, schema, PluginSettings(info.name, schema, self.app.settings).all()

    def changed(self) -> list[dict]:
        """Every setting that differs from its default: {plugin ("" for Jarvis's own), key, title,
        value, default}. A secret only says that it is set, and has no reset here."""
        # Holding the key on a new profile is where Jarvis starts, not a change the user made.
        chosen = self.app.settings.get("listen_choice")
        found = [{"plugin": "", "key": key, "title": key.replace("_", " ").capitalize(), "value": value, "default": default}
                 for key, default in DEFAULTS.items()
                 if key not in NOT_CHOICES and (value := self.app.settings.get(key)) != default
                 and not (key == "listen_mode" and chosen is None)]
        for name, schema, values in self.plugin_forms():
            found += [{"plugin": name, "key": key, "title": field["title"], "value": values[key], "default": field.get("default")}
                      for key, field in schema.items()
                      if not field.get("secret") and values[key] != field.get("default")]
        return found

    def reset(self, plugin: str, key: str) -> list[dict]:
        if plugin:
            info = self.app.manager.plugins.get(plugin)
            field = info and info.manifest and info.manifest["settings"].get(key)
            if field and not field.get("secret"):
                self.app.set_plugin_setting(plugin, key, field.get("default"))
        elif key in DEFAULTS and key not in NOT_CHOICES:
            self.app.settings.set(key, DEFAULTS[key])
            self.app.settings_changed({key})
        return self.changed()

    # Connections

    def connections(self) -> list[dict]:
        """What Jarvis can do and whether it really works: {key, name, note (what it is for), state, text (why
        we say so), test (it has a real one)}. state: "works" (it did, last time), "trouble" (it failed last
        time, or has a problem now), "untried", "missing" (not set up) or "off" (core/what_works.py)."""
        missing = {one["plugin"]: one["text"] for one in self.app.missing_setup()}
        tests = self.app.settings.get("provider_tests")
        uses = last_uses(self.app.manager.db)
        has_key = bool(env_var(CLAUDE_KEY))
        state, text = verdict(self.claude_answers(), tests.get("service.claude"), "Claude")
        found = [{"key": "claude", "name": "Claude", "note": "Answers you and does background tasks", "test": has_key,
                  "state": state if has_key else "missing", "text": text if has_key else "Paste your Claude API key"}]
        for key, plugins, name, note in ABILITIES:
            plugin, info = self.app.plugin(key), self.app.manager.plugins.get(key)
            if not plugin and getattr(info, "status", "") == "failed":
                state, text = "trouble", "It broke and is switched off until Jarvis starts again"
            elif not plugin:
                state, text = "off", "Switched off"
            elif problem := missing.get(key) or plugin.not_ready():
                state, text = "missing", problem
            elif problem := plugin.problem():
                state, text = "trouble", problem
            else:
                state, text = verdict([uses[one] for one in plugins if one in uses], tests.get(f"service.{key}"), name)
            found.append({"key": key, "name": name, "note": note, "state": state, "text": text,
                          "test": state not in ("off", "missing") and self.has_test(key, plugin)})
        return found

    def claude_answers(self) -> list[dict]:
        """The newest answer of Claude, as a use (table turns)."""
        db = self.app.manager.db
        row = db and db.execute("SELECT ts, error FROM turns WHERE answered_by = 'Claude' AND reply IS NOT NULL "
                                "ORDER BY id DESC LIMIT 1").fetchone()
        return [{"ok": not row[1], "at": row[0], "why": ""}] if row else []

    @staticmethod
    def has_test(key: str, plugin) -> bool:
        return key in TEST_READS or getattr(type(plugin), "test_connection", BasePlugin.test_connection) is not BasePlugin.test_connection

    def services(self) -> list[dict]:
        """Everything Jarvis has an account for, by what it does: [{group, rows}], each row {key, name,
        used, state ("ready", "missing", "none": no account needed, "off"), source (where the credential
        is kept, in words), kind, tested, go}. Only what is true here: a key in an environment variable is
        read there and never copied into the Windows Credential Manager, and a plugin's own sign-in is
        linked, not handled."""
        settings = self.app.settings.all()
        tested = settings["provider_tests"]
        speech = plan_speech(settings, bool(settings.get("both_languages")))

        def from_variable(key, name, variable, used, kind="API key"):
            there = bool(env_var(variable))
            return {"key": key, "name": name, "used": used, "kind": kind, "state": "ready" if there else "missing",
                    "source": f"Environment variable {variable} on this PC" if there
                              else f"Not set. Jarvis can't keep this key yet: set {variable} in Windows.",
                    "tested": None, "go": None}

        def no_account(key, name, used, where):
            return {"key": key, "name": name, "used": used, "kind": "No account", "state": "none", "source": where,
                    "tested": None, "go": None}

        answers = providers.chosen(settings)
        claude_saved = bool(Secrets("app").get(CLAUDE_KEY))
        chat = [{"key": "claude", "name": "Claude", "kind": "API key",
                 "used": ("Second opinions and dictation clean-up" if answers else "Answers your questions")
                         + ("" if providers.chosen(settings, "jobs_brain") else ", background jobs"),
                 "state": "ready" if env_var(CLAUDE_KEY) else "missing",
                 "source": "Windows Credential Manager" if claude_saved
                           else f"Environment variable {CLAUDE_KEY} on this PC" if env_var(CLAUDE_KEY) else "No key yet",
                 "tested": tested.get("service.claude"), "go": {"connect": "claude"}}]
        for account in self.app.provider_list()["accounts"]:
            local = urlparse(account["base_url"]).hostname in providers.THIS_PC
            used = sorted({does for model in account["models"] for does in model["used_for"]})
            chat.append({"key": account["id"], "name": account["name"], "kind": "On this PC" if local else "API key",
                         "used": ", ".join(used).capitalize() if used else "Saved, not used for anything",
                         "state": "ready" if account["has_key"] else "none" if local else "missing",
                         "source": "Windows Credential Manager" if account["has_key"]
                                   else "No key needed: it runs on this PC" if local else "No key saved",
                         "tested": account["tested"], "go": {"models": account["id"]}})
        hearing = [no_account("stt-local", "Parakeet, Whisper and Moonshine",
                              "Hears you" if settings["stt"] != "deepgram" else "Not used now", "Runs on this PC"),
                   from_variable("deepgram", "Deepgram", "DEEPGRAM_API_KEY",
                                 "Hears you" if settings["stt"] == "deepgram" else "Not used now")]
        speaking = [no_account("tts-local", "The voice on this PC (Supertonic, Kokoro, Piper)",
                               "Speaks, or takes over" if "local" in speech.places else "Not used now", "Runs on this PC"),
                    no_account("edge", "Microsoft's online voices", "Speaks" if "edge" in speech.places else "Not used now",
                               "Online, without an account")]
        speaking += [{"key": f"tts-{place}", "name": PLACE_NAMES[place], "kind": "API key", "tested": None, "go": {"tab": "room", "voice": place},
                      "used": "Speaks" if place in speech.places else "Not used now",
                      "state": "ready" if voice_key(place) else "missing", "source": voice_key_place(place)} for place in VOICE_KEYS]
        kinds = {"google": "Sign-in with Google (OAuth)", "companion": "Pairing code on your phone", "weather": "No account"}
        links = [{"key": one["key"], "name": one["name"], "used": one["note"],
                  "kind": kinds.get(one["key"], "Key or token in the plugin's own settings"),
                  "state": one["state"] if one["state"] in ("missing", "off") else "ready",
                  "source": "Set up in the plugin" if one["state"] in ("missing", "off") else "Kept by the plugin",
                  "tested": tested.get(f"service.{one['key']}"), "go": {"plugin": one["key"]}}
                 for one in self.connections() if one["key"] in ACCOUNTS]
        return [{"group": "Chat models", "rows": chat}, {"group": "Speech recognition", "rows": hearing},
                {"group": "Speech output", "rows": speaking}, {"group": "Integrations", "rows": links}]

    def test(self, key: str) -> dict:
        """One small real request (free, nothing is changed). {"ok", "text"}. When it was and whether it
        worked is kept (setting provider_tests), never what came back."""
        result = self.ask_it(key)
        self.app.settings.set("provider_tests", self.app.settings.get("provider_tests") | {
            f"service.{key}": {"ok": result["ok"], "at": time.time()}})
        return result

    def ask_it(self, key: str) -> dict:
        from core import llm

        if key == "claude":
            problem = llm.key_problem(env_var(CLAUDE_KEY) or "")
            return {"ok": not problem, "text": problem or "Claude answers."}
        plugin = self.app.plugin(key)
        if not plugin or not self.app.engine:
            return {"ok": False, "text": "That plugin is off."}
        try:
            if key in TEST_READS:
                result = self.app.engine.run(self.app.manager.run_tool(TEST_READS[key], {"background": True}))
                return {"ok": not result.is_error, "text": result.content.splitlines()[0][:200] if result.is_error else "It works."}
            problem = self.app.engine.run(plugin.test_connection())
        except Exception as error:  # noqa: BLE001 - the page says it in words
            logger.warning(f"Testing {key} failed: {type(error).__name__}")
            problem = "It didn't answer. Check the internet and try again."
        return {"ok": not problem, "text": problem or "It works."}

    # The settings as a file. Keys, tokens and passwords are never in it.

    def settings_data(self) -> dict:
        app = {key: self.app.settings.get(key) for key in DEFAULTS if key not in NOT_IN_FILE}
        plugins = {name: {key: values[key] for key, field in schema.items()
                          if not field.get("secret") and (name, key) not in FOLDER_SETTINGS}
                   for name, schema, values in self.plugin_forms()}
        enabled = {name: self.app.manager.is_enabled(name) for name, info in self.app.manager.plugins.items() if info.manifest}
        return {"app": app, "plugins": plugins, "enabled": enabled}

    def export(self) -> dict:
        folder = made_folders(self.app.plugin("documents"))[-1]
        path = folder / f"Jarvis settings {datetime.now():%Y-%m-%d %H%M%S}.json"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"kind": FILE_KIND, **self.settings_data()}, indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError:
            return {"error": f"Windows couldn't save it in {folder}."}
        return {"name": path.name, "folder": str(folder)}

    def import_file(self) -> dict:
        """The user picks a file; what is known and fits is taken over, the rest is left out."""
        chosen = self.app.window.create_file_dialog(webview.FileDialog.OPEN, file_types=("Jarvis settings (*.json)",))
        return self.read_file(Path(chosen[0])) if chosen else {}

    def read_file(self, path: Path) -> dict:
        try:
            if path.stat().st_size > LARGEST_FILE_BYTES:
                raise ValueError
            data = json.loads(path.read_text(encoding="utf-8"))
            if data["kind"] != FILE_KIND:
                raise ValueError
            app, plugins, enabled = dict(data["app"]), dict(data["plugins"]), dict(data["enabled"])
        except (OSError, ValueError, KeyError, TypeError):
            return {"error": "That isn't a file with Jarvis settings."}
        taken = set()
        for key, value in app.items():
            if key in DEFAULTS and key not in NOT_IN_FILE and fits(value, DEFAULTS[key]) and value != self.app.settings.get(key):
                self.app.settings.set(key, value)
                taken.add(key)
        count = len(taken)
        for name, _, now in self.plugin_forms():
            values = plugins.get(name) if isinstance(plugins.get(name), dict) else {}
            for key, value in values.items():
                if key in now and value != now[key] and not self.app.manager.plugins[name].manifest["settings"][key].get("secret"):
                    count += not self.app.set_plugin_setting(name, key, value)["error"]
        for name, info in self.app.manager.plugins.items():
            if info.manifest and isinstance(enabled.get(name), bool) and enabled[name] != self.app.manager.is_enabled(name):
                self.app.set_plugin_enabled(name, enabled[name])
                count += 1
        self.app.settings_changed(taken)
        return {"count": count}

    # The user's notes

    def choose_vault(self) -> dict:
        """The user picks their Obsidian vault, and that is all: Jarvis searches it, keeps its
        memory in its own folder "Jarvis" inside it, and offers lines marked #jarvis as memories.
        {} when nothing was picked, else {"vault", "folder", "error"}."""
        chosen = self.app.window.create_file_dialog(webview.FileDialog.FOLDER)
        if not chosen:
            return {}
        vault = Path(chosen[0])
        own = vault / JARVIS_FOLDER
        try:
            own.mkdir(exist_ok=True)
        except OSError:
            return {"error": f"Windows couldn't make a folder in {vault}."}
        problems = [self.app.set_plugin_setting(plugin, key, str(value))["error"]
                    for plugin, key, value in (("knowledge", "vault_folder", vault), ("memory", "folder", own))]
        return {"vault": str(vault), "folder": str(own), "error": next(filter(None, problems), "")}

    # Backups in the cloud, and a second PC

    def care(self) -> dict:
        """The backup copy, the shared folder and the keys in it. {backup: {copy, suggested, last}, sync, keys}"""
        plugin = self.app.plugin("housekeeping")
        copy = str(plugin.ctx.settings.get("backup_second_folder") or "").strip() if plugin else ""
        return {"sync": self.sync.state(), "keys": self.keys.state(), "backup": {
            "on": bool(plugin), "copy": copy, "last": last_backup(Path(copy)) if copy else None,
            "suggested": [str(one / "Jarvis backups") for one in cloud_folders()]}}

    def backup_copy(self, folder: str) -> dict:
        """Each daily backup is also copied there ("" stops it; copies already made stay)."""
        result = self.app.set_plugin_setting("housekeeping", "backup_second_folder", str(folder).strip())
        return self.care() | {"error": result["error"] or ""}

    def sync_folder(self, folder: str) -> dict:
        if str(folder).strip() != self.app.settings.get("sync_folder"):
            self.keys.leave_folder()
        self.app.settings.set("sync_folder", str(folder).strip())
        return self.care()

    def key_sync(self, what: str, password: str = "") -> dict:
        """The same API keys on all PCs. what: "on" (with the password), "now" or "off"."""
        keys = self.keys
        error = keys.switch_on(password) if what == "on" else keys.switch_off() if what == "off" else keys.look(now_please=True)
        care = self.care()
        return care | {"keys": care["keys"] | {"error": error}}

    def sync_send(self) -> dict:
        return self.care() | {"sync": self.sync.send()}

    def sync_take(self, pc: str) -> dict:
        return self.care() | {"sync": self.sync.take(pc)}

    # Small ones

    def sentences(self) -> dict[str, list[str]]:
        """Two sentences to try for each plugin that is on."""
        return {one["name"]: one["commands"][:SENTENCES] for one in catalog(self.app.manager) if one["commands"]}

    def guide_done(self):
        self.app.settings.set("guide_done", True)

    def voice_route(self) -> list[str]:
        """Where the words Jarvis says go with the settings as they are, and what differs from
        the choice (a missing key, TTS_ENGINE on this PC)."""
        values = self.app.settings.all()
        both = bool(values.get("both_languages")) and values["language"] in ("en", "ro")
        return plan_speech(values, both).lines()

    def room(self, what: str = "", place: str = "", value=None) -> dict:
        """The voice room. what: "" (only look), "key" (value: {"key", "region"}), "remove", "voices", "free_only"
        (value: on), "play" (value: {"draft", "text"}), "again" and "use" (value: a take's number).
        Gives {places: {place: ...}, order, takes, error}; "voices" gives {en, ro, error}."""
        error, settings = "", self.app.settings
        if place not in PLACE_NAMES and what not in ("", "again", "use"):
            return {"error": "That voice isn't there any more."}
        if what == "voices":
            return self.room_voices(place)
        if what in ("play", "again"):
            return self.app.play_take(what, place, value)
        if what == "key":
            error = self.save_voice_key(place, value if isinstance(value, dict) else {})
        elif what == "remove" and place in VOICE_KEYS:
            Secrets("app").delete(VOICE_KEYS[place])
            settings.set("voice_order", [one for one in order_of(settings.all()) if one != place] or ["local"])
            self.app.settings_changed({"voice_order"})
        elif what == "free_only" and place in letters.CAN_BILL:
            letters.set_free_only(place, value is True)
        elif what == "use" and (chosen := self.app.takes.settings_of(value, settings.all())):
            self.app.save_settings(chosen)
        return room_card(settings.all()) | {"takes": self.app.takes.listed(), "error": error}

    def save_voice_key(self, place: str, given: dict) -> str:
        """Why the key wasn't saved, "" when it was. Checking it uses nothing of the free amount."""
        key, region = str(given.get("key") or "").strip(), {"region": str(given.get("region") or "").strip().lower()}
        if not key or place not in VOICE_KEYS or place == "cartesia":
            return "Paste your key first."
        now = self.app.settings.all()
        change = room.clean({place: region}) if "region" in room.KNOBS[place] else {}
        if "region" in room.KNOBS[place] and not change:
            return "Write the region too, like westeurope or eu-central-1."
        knobs = room.knobs({"voice_room": room.merged(now["voice_room"], change)}, place)
        problem, found = services.key_problem(place, key, knobs)
        if problem:
            return problem
        Secrets("app").set(VOICE_KEYS[place], key)
        picked = {field: knobs[field] if knobs[field] in found[language] else next(iter(found[language]), "")
                  for field, language in (("voice", "en"), ("voice_ro", "ro")) if field in knobs}
        if place == "elevenlabs":
            picked["voice_ro"] = ""  # each of its voices speaks Romanian too
        self.app.settings.set("voice_room", room.merged(now["voice_room"], {place: change.get(place, {}) | picked}))
        self.key_speaks(place)
        return ""

    def key_speaks(self, place: str):
        """A key was saved: its voice speaks first from now on. One that speaks already still holds the old key."""
        order = order_of(self.app.settings.all())
        if place in order:
            self.app.restart_engine()
            return
        self.app.settings.set("voice_order", list(order_from([place, *order])))
        self.app.settings_changed({"voice_order"})

    def room_voices(self, place: str) -> dict:
        """{"en": {id: name}, "ro": {...}, "error", "picked"}. picked: the first voices of the lists, for a key that came
        without a choice (from another PC or a Windows variable): without one it would never speak."""
        now = self.app.settings.all()
        knobs = room.knobs(now, place)
        try:
            found = services.voices(place, voice_key(place), knobs)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            logger.warning(f"The voices of {place} didn't load: {type(error).__name__}")
            return {"en": {}, "ro": {}, "error": "The list of voices didn't load. Your voice stays as it is.", "picked": {}}
        picked = {} if knobs.get("voice", "-") else {
            field: next(iter(found[language]), "") for field, language in (("voice", "en"), ("voice_ro", "ro"))
            if not (field == "voice_ro" and place == "elevenlabs")}  # each of its voices speaks Romanian too
        if picked:
            self.app.settings.set("voice_room", room.merged(now["voice_room"], {place: picked}))
            self.app.settings_changed({"voice_room"})
        return found | {"error": "", "picked": picked}

    def cartesia(self, what: str = "", value=None) -> dict:
        """Cartesia's card on the voice page. what: "key" (save it when Cartesia takes it, and let it speak
        first unless it is in the order already), "remove", "free_only" (value: on), "day" (the day of the month
        the credits renew) or "" to only look. {has_key, saved_here, source, order, places, credits, error}"""
        error = ""
        if what == "key":
            error = self.save_cartesia_key(str(value or "").strip())
        elif what == "remove":
            Secrets("app").delete(CARTESIA_KEY)
            left = [place for place in order_of(self.app.settings.all()) if place != "cartesia"]
            self.app.settings.set("voice_order", left or ["local"])
            self.app.settings_changed({"voice_order"})
        elif what == "free_only":
            cartesia.set_free_only(value is True)
        elif what == "day" and isinstance(value, int):
            cartesia.set_day(value)
        elif what == "voices":
            return self.cartesia_voices()
        return {"has_key": bool(env_var(CARTESIA_KEY)), "saved_here": bool(Secrets("app").get(CARTESIA_KEY)),
                "source": voice_key_place("cartesia"), "order": list(order_of(self.app.settings.all())), "places": voice_places(),
                "credits": cartesia.credits(), "error": error}

    def save_cartesia_key(self, key: str) -> str:
        """Why the key wasn't saved, "" when it was. Checking it costs no credits."""
        if problem := cartesia.key_problem(key) if key else "Paste your key first.":
            return problem
        Secrets("app").set(CARTESIA_KEY, key)
        cartesia.new_key()
        self.key_speaks("cartesia")
        return ""

    def cartesia_voices(self) -> dict:
        """{"en": {id: name}, "ro": {...}, "error"}: fetched when the voice page asks for it."""
        try:
            return {language: cartesia.voices(env_var(CARTESIA_KEY) or "", language) for language in ("en", "ro")} | {"error": ""}
        except (httpx.HTTPError, ValueError, KeyError) as error:
            logger.warning(f"Cartesia's voices didn't load: {type(error).__name__}")
            return {"en": cartesia.RECOMMENDED, "ro": {}, "error": "Cartesia's list of voices didn't load, so only the usual ones are here."}

    def listen(self, mode: str | None = None) -> str:
        """The user's own choice between holding the key and listening for the name. Without
        a mode: they looked at it and keep what is set. Never touches Mute."""
        settings = self.app.settings
        now = settings.get("listen_mode")
        if mode not in ("push_to_talk", "wake_word"):
            mode = now
        settings.set("listen_choice", mode)
        if mode != now:
            settings.set("listen_mode", mode)
            self.app.settings_changed({"listen_mode"})
        return mode

    def set_voice(self, voice: str) -> bool:
        key = "edge_voice" if voice in EDGE_VOICES else "edge_voice_ro" if voice in EDGE_VOICES_RO else None
        if not key:
            return False
        self.app.settings.set(key, voice)
        self.app.settings_changed({key})
        return True

    def modes(self) -> dict:
        return {"modes": modes.all_modes(self.app.settings), "now": self.app.settings.get("mode")}

    def save_mode(self, name: str, values: dict) -> dict:
        modes.save(self.app.settings, name, values)
        return self.modes()

    def switch_mode(self, name: str) -> dict:
        self.app.switch_mode(name)
        return self.modes()

    # Voice extras

    def voice(self) -> dict:
        settings = self.app.settings
        return {"values": {key: settings.get(key) for key in VOICE_EXTRAS}, "buttons": TALK_BUTTONS, "keys": DICTATION_KEYS,
                "knows_me": PRINT_FILE.exists(),
                "other_language": settings.get("language") not in ("en", "ro"), "dictated": self.dictated()}

    def microphones(self) -> list[dict]:
        """What is connected now: earbuds come and go while the window is open."""
        return self.app.microphones()

    def set_voice_extra(self, key: str, value) -> dict:
        allowed = {"talk_button": TALK_BUTTONS, "read_key": DICTATION_KEYS, "box_key": DICTATION_KEYS}
        ok = (value in allowed[key] if key in allowed else isinstance(value, type(DEFAULTS[key])) if key in VOICE_EXTRAS else False)
        if ok and not (key == "only_my_voice" and value and not PRINT_FILE.exists()):
            self.app.settings.set(key, value)
            self.app.settings_changed({key})
        return self.voice()

    def learn_voice(self) -> dict:
        """Make the voice print from the kept recordings that were said with the talk key."""
        turns = self.app.manager.db.execute("SELECT id FROM turns WHERE how = 'key' ORDER BY id DESC LIMIT 60").fetchall()
        files = [recording_path(RECORDINGS_DIR, turn[0]) for turn in turns]
        try:
            result = learn([read_samples(file) for file in files if file.exists()])
        except ValueError as problem:
            return self.voice() | {"error": str(problem)}
        except Exception as error:  # noqa: BLE001 - the model couldn't be downloaded or run
            logger.warning(f"Learning the voice failed: {type(error).__name__}")
            return self.voice() | {"error": "The voice model couldn't be loaded. It is downloaded once; check the internet."}
        return self.voice() | {"learned": result}

    def forget_voice(self) -> dict:
        forget()
        self.app.settings.set("only_my_voice", False)
        self.app.settings_changed({"only_my_voice"})
        return self.voice()

    def dictated(self) -> list[dict]:
        return self.app.dictated.recent()

    def retype(self, number: int) -> bool:
        """Put one of the last dictated pieces on the clipboard, to paste where the user wants it."""
        pieces = self.app.dictated.recent()
        return 0 <= number < len(pieces) and set_clipboard_text(pieces[number]["text"])


def fits(value, default) -> bool:
    """The same kind of value as the default (a number may be whole or not; None fits text)."""
    if isinstance(default, bool) or isinstance(value, bool):
        return isinstance(value, bool) and isinstance(default, bool)
    if isinstance(default, int | float):
        return isinstance(value, int | float)
    return default is None or type(value) is type(default)
