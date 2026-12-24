"""Preferences for unsolicited announcements, separate from replies and approvals.

Each announcement has a category. A plugin marks it with Alert(text, category); a plain
string counts as "other". Never classify by the message text. "guide" is special: the steps of
guide mode, which the user is following right now."""
import time

CATEGORIES = ("timer", "reminder", "alarm", "job_done", "approval", "email", "calendar",
              "error", "other")
TIMER_LIKE = ("timer", "reminder", "alarm")
PHONE_DEFAULT = ["timer", "reminder", "alarm", "job_done", "approval"]
# These are said even while something is full screen; the others wait until it isn't.
NEVER_WAIT = (*TIMER_LIKE, "guide")
CHANNELS = ("alerts_desktop", "alerts_voice", "alerts_phone")
OPTIONS = {key: ("all", "timers", "off") for key in ("alerts_desktop", "alerts_voice")}
OPTIONS.update(mini_mode=("all", "approvals"),
               mini_corner=("top-left", "top-right", "bottom-left", "bottom-right"),
               mini_seconds=(3, 6, 12, 30))
# What the phone gets for a category the user didn't tick: who or what stays on the PC.
REDACTED = {
    "timer": "Jarvis: a timer is done.",
    "reminder": "Jarvis: you have a reminder.",
    "alarm": "Jarvis: an alarm is ringing.",
    "job_done": "Jarvis: a background job finished.",
    "approval": "Jarvis: something waits for your yes.",
    "email": "Jarvis: a new email arrived.",
    "calendar": "Jarvis: something in your calendar.",
    "error": "Jarvis: something went wrong; details on the PC.",
}


class Alert(str):
    """An announcement with its category ("timer", "email"...)."""

    category = "other"

    def __new__(cls, text: str, category: str = ""):
        alert = super().__new__(cls, text)
        alert.category = category or cls.category
        return alert


class TimerAlert(Alert):
    """Timer, alarm or reminder from the timers plugin."""

    category = "timer"


def category(text) -> str:
    return getattr(text, "category", "other")


def phone_categories(settings) -> list[str]:
    """The categories ticked for the phone. Older settings saved all | timers | off."""
    value = settings.get("alerts_phone", PHONE_DEFAULT)
    if isinstance(value, list):
        return [c for c in value if c in CATEGORIES]
    return {"all": list(CATEGORIES), "timers": list(TIMER_LIKE), "off": []}.get(value, PHONE_DEFAULT)


def paused(settings) -> bool:
    return settings.get("alerts_until", 0) > time.time()


def full_screen() -> bool:
    """A game, video or presentation fills the screen. ui/app.py puts the real check here."""
    return False


def must_wait(settings, text) -> bool:
    return bool(settings.get("quiet_full_screen", True)) and category(text) not in NEVER_WAIT and full_screen()


def allowed(settings, channel, text):
    if category(text) == "guide":  # the user asked to be shown: spoken, never a pop-up
        return channel == "alerts_voice"
    if paused(settings):
        return False
    if channel != "alerts_phone" and must_wait(settings, text):
        return False
    if channel == "alerts_phone":
        return category(text) in phone_categories(settings)
    mode = settings.get(channel, "all")
    return mode == "all" or (mode == "timers" and category(text) in TIMER_LIKE)


def for_phone(settings, text) -> str | None:
    """What ntfy may send for this announcement: the text for a ticked category, a line that
    names only the kind for the others, nothing for unmarked ones or while paused."""
    if paused(settings) or phone_categories(settings) == []:
        return None
    kind = category(text)
    if kind in phone_categories(settings):
        return str(text)
    return REDACTED.get(kind)
