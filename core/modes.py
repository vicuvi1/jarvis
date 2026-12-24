"""Modes: Work, Study and Night, each a handful of settings that change together. "Normal" is how
things were before a mode was switched on.

A mode holds: quiet (do not disturb), alerts_voice and alerts_desktop (core/alerts.py), volume (of
Jarvis's own voice, 10-100), short (short spoken answers) and protocol (one to start, or "").
"""
from core.alerts import OPTIONS

NORMAL = "normal"
FIRST = {
    "work": {"quiet": False, "alerts_voice": "timers", "alerts_desktop": "all", "volume": 100, "short": True, "protocol": ""},
    "study": {"quiet": True, "alerts_voice": "timers", "alerts_desktop": "timers", "volume": 80, "short": True, "protocol": ""},
    "night": {"quiet": True, "alerts_voice": "timers", "alerts_desktop": "timers", "volume": 35, "short": True, "protocol": ""},
}
APP_KEYS = ("alerts_voice", "alerts_desktop", "voice_volume", "short_answers")
QUIETEST, LOUDEST = 10, 100


def all_modes(settings) -> dict[str, dict]:
    saved = settings.get("modes") or {}
    return {name: first | {key: value for key, value in saved.get(name, {}).items() if key in first}
            for name, first in FIRST.items()}


def clean(values: dict, now: dict) -> dict:
    """Only known keys with possible values; the others stay as they are now."""
    new = dict(now)
    for key in ("quiet", "short"):
        if isinstance(values.get(key), bool):
            new[key] = values[key]
    for key in ("alerts_voice", "alerts_desktop"):
        if values.get(key) in OPTIONS[key]:
            new[key] = values[key]
    if isinstance(values.get("volume"), int | float) and not isinstance(values["volume"], bool):
        new["volume"] = int(max(QUIETEST, min(LOUDEST, values["volume"])))
    if isinstance(values.get("protocol"), str):
        new["protocol"] = values["protocol"].strip()[:40]
    return new


def save(settings, name: str, values: dict):
    known = all_modes(settings)
    if name in known:
        settings.set("modes", known | {name: clean(values, known[name])})


def switch(settings, name: str) -> dict:
    """Write the app settings of a mode. What they were before the first mode is kept, and comes
    back with "normal". Returns what the caller still has to do: {"quiet", "protocol"}."""
    before = settings.get("mode_before")
    if name == NORMAL:
        for key, value in (before or {}).items():
            if key in APP_KEYS:
                settings.set(key, value)
        settings.set("mode", NORMAL)
        settings.set("mode_before", None)
        return {"quiet": False, "protocol": ""}
    mode = all_modes(settings)[name]
    if before is None:
        settings.set("mode_before", {key: settings.get(key) for key in APP_KEYS})
    for key, value in (("alerts_voice", mode["alerts_voice"]), ("alerts_desktop", mode["alerts_desktop"]),
                       ("voice_volume", mode["volume"]), ("short_answers", mode["short"])):
        settings.set(key, value)
    settings.set("mode", name)
    return {"quiet": mode["quiet"], "protocol": mode["protocol"]}
