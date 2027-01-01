"""How many letters each online voice got this month, counted here before they are sent, so that a service which
could send a bill stays within what it gives for free.

The count lives in data/voice_letters.json, never in the settings: an imported or restored one would turn it back.
Cartesia has its own count (voice/cartesia.py). Letters only, never words. Another PC of the user's with the same
key uses the same free amount: what it spoke this month comes with the keys (ui/key_sync.py) and counts too.
"""
import json
import os
import threading
from datetime import date

from loguru import logger

from core.paths import DATA_DIR

FILE = DATA_DIR / "voice_letters.json"
LOCK = threading.Lock()
# What each service gives for free in a month, read on 2027-01-01 (documentation/voices.md has the pages).
# ElevenLabs: 10,000 credits, half a credit for a letter with its Flash model.
FREE = {"elevenlabs": 20_000, "speechify": 500_000, "azure": 500_000, "polly": 1_000_000}
# These could send a bill after that (the others only stop): "Free only" keeps them below it.
CAN_BILL = {"azure", "polly"}
SPARE = 0.05  # never used: their own count can differ a little from ours


def month() -> str:
    return date.today().strftime("%Y-%m")


def _read() -> dict:
    """{place: {"month", "letters", "free_only"}}. A file that can't be read counts as used up."""
    try:
        saved = json.loads(FILE.read_text(encoding="utf-8"))
        if any(type(one["letters"]) is not int or type(one.get("elsewhere", 0)) is not int
               or type(one["free_only"]) is not bool or not isinstance(one["month"], str)
               for one in saved.values()):
            raise ValueError("Not a count")
        return saved
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        logger.warning("The count of spoken letters can't be read, so the free amounts count as used up")
        return {place: {"month": month(), "letters": free, "free_only": True} for place, free in FREE.items()}


def _write(count: dict) -> bool:
    try:
        FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary = FILE.with_suffix(".tmp")
        temporary.write_text(json.dumps(count), encoding="utf-8")
        os.replace(temporary, FILE)
        return True
    except OSError as error:
        logger.warning(f"The count of spoken letters can't be saved ({type(error).__name__})")
        return False


def _one(count: dict, place: str) -> dict:
    """This month's count of one service, begun anew in a new month."""
    one = count.get(place) or {"month": month(), "letters": 0, "free_only": True}
    return one if one["month"] == month() else one | {"month": month(), "letters": 0, "elsewhere": 0}


def _used(one: dict) -> int:
    return one["letters"] + one.get("elsewhere", 0)


def _fits(one: dict, place: str, text: str) -> bool:
    return place not in CAN_BILL or not one["free_only"] or _used(one) + len(text) <= FREE[place] * (1 - SPARE)


def fits(place: str, text: str = "") -> bool:
    """Whether this text may be sent now."""
    with LOCK:
        return _fits(_one(_read(), place), place, text)


def take(place: str, text: str) -> bool:
    """Count the text before it is sent. False: it must not be sent (it could cost money)."""
    with LOCK:
        count = _read()
        one = _one(count, place)
        if not _fits(one, place, text):
            return False
        saved = _write(count | {place: one | {"letters": one["letters"] + len(text)}})
        return saved or place not in CAN_BILL or not one["free_only"]


def give_back(place: str, text: str):
    """The service refused the request, which costs nothing."""
    with LOCK:
        count = _read()
        one = _one(count, place)
        _write(count | {place: one | {"letters": max(0, one["letters"] - len(text))}})


def set_free_only(place: str, on: bool):
    with LOCK:
        count = _read()
        _write(count | {place: _one(count, place) | {"free_only": bool(on)}})


def spoken() -> dict:
    """What this PC's voices used: {place: {"month", "letters"}}."""
    with LOCK:
        return {place: {name: one[name] for name in ("month", "letters")} for place, one in _read().items() if place in FREE}


def set_elsewhere(others: list[dict]):
    """What the user's other PCs used, each as spoken() says it. Within a month it only grows: a PC whose file can't be
    read now used its letters all the same."""
    with LOCK:
        count = _read()
        for place in FREE:
            used = sum(one[place]["letters"] for one in others if one.get(place, {}).get("month") == month())
            if used > _one(count, place).get("elsewhere", 0):
                count[place] = _one(count, place) | {"elsewhere": used}
                _write(count)


def card(place: str) -> dict:
    """For the voice room: used, total, free_only, can_bill and whether it may still speak."""
    with LOCK:
        one = _one(_read(), place)
    return {"used": _used(one), "total": FREE[place], "free_only": one["free_only"], "can_bill": place in CAN_BILL,
            "speaks": _fits(one, place, "A short sentence.")}
