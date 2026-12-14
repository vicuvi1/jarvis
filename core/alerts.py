"""Preferences for unsolicited announcements, separate from replies and approvals."""
import time

CHANNELS = ("alerts_desktop", "alerts_voice", "alerts_phone")
OPTIONS = {key: ("all", "timers", "off") for key in CHANNELS}
OPTIONS.update(mini_mode=("all", "approvals"),
               mini_corner=("top-left", "top-right", "bottom-left", "bottom-right"),
               mini_seconds=(3, 6, 12, 30))


class TimerAlert(str):
    """Timer, alarm or reminder from the timers plugin. Never classify by message text."""


def allowed(settings, channel, text):
    mode = settings.get(channel, "all")
    return (settings.get("alerts_until", 0) <= time.time()
            and (mode == "all" or (mode == "timers" and isinstance(text, TimerAlert))))
