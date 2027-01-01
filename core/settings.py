"""App settings (stored in the SQLite settings table) and reading API keys from the environment."""
import json
import os
import sqlite3

from core.secrets import Secrets

try:
    import winreg
except ImportError:
    winreg = None

CLAUDE_KEY = "ANTHROPIC_API_KEY"
CARTESIA_KEY = "CARTESIA_API_KEY"
# Keys of the online voices (voice/speech_plan.py KEYS). OpenAI's has a name of its own: OPENAI_API_KEY also lets the
# search of your knowledge use OpenAI, and a key pasted for the voice must not switch that on.
VOICE_KEYS = {"cartesia": CARTESIA_KEY, "elevenlabs": "ELEVENLABS_API_KEY", "speechify": "SPEECHIFY_API_KEY",
              "azure": "AZURE_SPEECH_KEY", "polly": "AWS_POLLY_KEY", "openai": "OPENAI_VOICE_KEY"}
SAVED_KEYS = {CLAUDE_KEY, *VOICE_KEYS.values()}  # pasted in the window, kept in the Windows Credential Manager

DEFAULTS = {
    "input_device": None,
    "audio_profiles": {},
    "trust_youtube": False,
    "trust_wikipedia": False,
    "graphics": "balanced",
    "stt": "parakeet",
    "gain": "auto",
    "language": "en",
    "listen_mode": "wake_word",
    # The way of listening the user picked themselves ("push_to_talk" or "wake_word"); None until
    # they did. A new profile holds the key until then, an older one is asked once.
    "listen_choice": None,
    "tts": "natural",
    "kokoro_voice": "bm_george_fable",
    "piper_voice": "en_US-ryan-medium",
    "tts_engine": "auto",
    # Who speaks first, second and third (voice/speech_plan.py PLACE_NAMES). Empty: what tts_engine says.
    "voice_order": [],
    "cartesia_voice": "",  # the id of one of Cartesia's voices, "" for the usual one
    "cartesia_voice_ro": "",  # for Romanian, "" for the same voice
    "voice_room": {},  # voice/room.py: what the user set for each voice in the voice room
    "edge_voice": "en-US-BrianMultilingualNeural",
    "edge_voice_ro": "ro-RO-EmilNeural",
    "edge_rate": "+10%",
    "edge_pitch": "+0Hz",
    # Phase 09/J: how replies are cut for the voice (voice/speech.py SPEECH_CHUNKING). Set it
    # back to "current" to restore whole-reply buffering.
    "speech_chunking": "first_clause",
    "pronunciations": "",
    "intelligence": "adaptive",
    "custom_words": "",
    "dictation_key": "2",
    "dictation_cleanup": False,
    "follow_up": True,
    "barge_in": True,
    "confirm_simple": False,
    "quiet_music": True,
    "explain_key": "3",
    "stop_key": "4",
    "mini_window": True,
    "mini_mode": "all",
    "mini_corner": "bottom-right",
    "mini_seconds": 6,
    "mini_place": None,
    "alerts_desktop": "all",
    "alerts_voice": "all",
    "alerts_phone": ["timer", "reminder", "alarm", "job_done", "approval"],
    "speak_phone_questions": False,
    "phone_own_voice": False,
    "alerts_until": 0,
    "brain": "claude",
    "jobs_brain": "claude",
    "providers": [],
    "provider_tests": {},  # when an account or a connection was last tested: {id: {"ok", "at"}}, never what it answered
    # Phase 11: a new profile keeps no recordings until the user says yes (core/retention.py
    # settles older profiles at start, so their choice or the old default stays).
    "keep_recordings": False,
    "recordings_asked": False,
    "keep_history": True,
    # Work, Study and Night (core/modes.py): what each one does, which is on, and what was before it
    "modes": {},
    "mode": "normal",
    "mode_before": None,
    "voice_volume": 100,
    # Voice extras (2026-12-24): words shown while the user talks; a microphone used whenever it is
    # connected (a name); another button to hold and talk; the key that reads the selected text
    # aloud; sentences without the key only in the user's voice; English and Romanian together
    "live_words": True,
    "favourite_mic": "",
    "talk_button": "off",
    "read_key": "5",
    "only_my_voice": False,
    "both_languages": False,
    "quiet_full_screen": True,
    "box_key": "6",
    "sync_folder": "",
    "short_answers": False,
    # False only for a new profile (ui/app.py): the first-start guide opens
    "guide_done": True,
    "corrections": [],
    "instant_commands": {},  # core/instant.py: sentence -> tool, run without Claude
    "offline_model": "",  # core/offline.py: a small Ollama model for when Claude can't be reached
    "never_upgrade": [],  # brain/intelligence.py: kinds of question that stay with Haiku
    # Widths of panels the user dragged, the folded menu, cards of the start page (ui/web/layout.js)
    "layout": {},
    # The talk log page: columns shown, folded by conversation, saved views (ui/talk_page.py)
    "talk_look": {"columns": None, "grouped": False, "views": []},
    "daily_limit": 6,
    "pause_paid_jobs": True,
}
# The user's decision on 2026-12-14: Automatic model choice, $3 a day, paid jobs pause and ask.
CHANGED_DEFAULTS = {"intelligence": ("standard", "adaptive"), "daily_limit": (0, 6),
                    "pause_paid_jobs": (False, True)}
CHANGED_DEFAULTS_KEY = "defaults_2026_12_14"
# The user's decision on 2026-12-23: twice the jobs at once, so twice the daily limit.
RAISED_LIMIT_KEY = "daily_limit_2026_12_23"
# Voice upgrade (2026-12-26): move untouched old defaults to the natural Multilingual voice.
# Until 0.9.8 it also changed a saved listen_mode "push_to_talk" to "wake_word", and the speed
# upgrade a saved speech_chunking "current" to "first_clause". A saved value can't be told from
# an old default, and one of the two turns on listening without the key, so saved values of
# both now stay (the new defaults still apply where nothing was saved).
VOICE_UPGRADE_KEY = "voice_upgrade_2026_12_26"
VOICE_UPGRADES = {
    "edge_voice": ("en-GB-RyanNeural", "en-US-BrianMultilingualNeural"),
    "edge_rate": ("+6%", "+10%"),
}
SPEED_UPGRADE_KEY = "speed_upgrade_2026_12_26"
RATE_UPGRADE_KEY = "rate_upgrade_2026_12_28"


class Settings:
    """Key/value settings. Values are stored as JSON; missing keys fall back to defaults."""

    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def get(self, key: str, default=None):
        row = self.db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row:
            return json.loads(row[0])
        return DEFAULTS.get(key, default)

    def set(self, key: str, value):
        self.db.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, json.dumps(value))
        )

    def saved(self, key: str) -> bool:
        """Whether the profile has its own value for the key (not only the default)."""
        return self.db.execute("SELECT 1 FROM settings WHERE key = ?", (key,)).fetchone() is not None

    def all(self) -> dict:
        return {key: self.get(key) for key in DEFAULTS}

    def update_old_defaults(self):
        """Once: a setting still at its old default moves to the new one. A value the user
        chose themselves stays."""
        if not self.get(RAISED_LIMIT_KEY):
            if self.get("daily_limit") == 3:
                self.set("daily_limit", DEFAULTS["daily_limit"])
            self.set(RAISED_LIMIT_KEY, True)
        if not self.get(VOICE_UPGRADE_KEY):
            for key, (old, new) in VOICE_UPGRADES.items():
                if self.get(key) == old:
                    self.set(key, new)
            self.set(VOICE_UPGRADE_KEY, True)
        if not self.get(RATE_UPGRADE_KEY):
            if self.get("edge_rate") in ("+0%", "+6%"):
                self.set("edge_rate", DEFAULTS["edge_rate"])
            self.set(RATE_UPGRADE_KEY, True)
        self.set(SPEED_UPGRADE_KEY, True)
        if self.get(CHANGED_DEFAULTS_KEY):
            return
        for key, (old, new) in CHANGED_DEFAULTS.items():
            if self.get(key) == old:
                self.set(key, new)
        self.set(CHANGED_DEFAULTS_KEY, True)


def env_var(name: str) -> str | None:
    """Read an environment variable, falling back to the user's saved Windows variables. A key
    pasted in the window (SAVED_KEYS, Windows Credential Manager) comes first.

    `setx` saves to the registry but only programs started afterwards see it, so a Jarvis
    started from an old Explorer or terminal would otherwise miss a freshly set key.
    """
    if name in SAVED_KEYS and (saved := Secrets("app").get(name)):
        return saved
    value = os.environ.get(name)
    if value or winreg is None:
        return value or None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            return winreg.QueryValueEx(key, name)[0] or None
    except OSError:
        return None
