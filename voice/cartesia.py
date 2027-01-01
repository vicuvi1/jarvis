"""Cartesia's online voice (Sonic): its sound, its list of voices, and the count of the free credits.

Read in Cartesia's docs on 2026-12-30: "sonic-3.6" is the newest stable model ("sonic-2" was switched off
on 2026-10-20); one character costs about one credit; a request that fails costs nothing; the Free plan has
20,000 credits a month, renewed on the day of the month the plan began, and can't go over them. Only an
admin key can ask how many are left, so Jarvis counts what it sends itself, before it sends it.

No Pipecat here, so the phone's voice and the settings page can use it. Pipecat has a Cartesia service
too, but it hears of a wrong key or used-up credits outside the phrase that failed, so no other voice
could take that phrase over.
"""
import calendar
import json
import os
import re
import threading
from contextlib import aclosing
from datetime import date, timedelta

import httpx
from loguru import logger

from brain.romanian import language_of
from core.paths import DATA_DIR
from voice.online_voice import SAMPLE_RATE, HttpVoice, KeyRefused, Online, Refused, UsedUp

MODEL = "sonic-3.6"
API = "https://api.cartesia.ai"
API_VERSION = "2026-08-14"
# The ones Cartesia recommends for sonic-3.6: id -> name in the settings.
RECOMMENDED = {
    "47c38ca4-5f35-497b-b1a3-415245fb35e1": "Daniel (male, US)",
    "db6b0ed5-d5d3-463d-ae85-518a07d3c2b4": "Skylar (female, US)",
    "9626c31c-bec5-4cca-baa8-f8ba9e84c8bc": "Jacqueline (female, US)",
    "ef191366-f52f-447a-a398-ed8c0f2943a1": "Archie (male, UK)",
    "62ae83ad-4f6a-430b-af41-a9bede9286ca": "Gemma (female, UK)",
}
DEFAULT_VOICE = next(iter(RECOMMENDED))
CARTESIA_VOICES = ("cartesia_voice", "cartesia_voice_ro")  # the settings that hold an id
VOICE_ID = re.compile(r"[0-9a-f-]{36}|")  # "" is the usual voice
GENDERS = {"masculine": "male", "feminine": "female"}
PAGES = 10  # of 100 voices each, for one language

FREE_CREDITS = 20_000
# Never sent in "free only": Cartesia's own count can differ a little from the number of characters.
SPARE_CREDITS = 1_000
CREDITS_PER_MINUTE = FREE_CREDITS / 27
FILE = DATA_DIR / "cartesia.json"
LOCK = threading.Lock()
# elsewhere: what the user's other PCs used with the same key (ui/key_sync.py)
NEW = {"used": 0, "elsewhere": 0, "day": 0, "again": "", "free_only": True, "refused": "", "problem": ""}
KEY_REST_SECS = 600.0
USED_UP_REST_SECS = 3600.0


def is_voice_id(value) -> bool:
    return isinstance(value, str) and bool(VOICE_ID.fullmatch(value))


def today() -> date:
    return date.today()


def month_day(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def free_again(day: int, now: date) -> date:
    """The first day the next free credits are surely there: the day after they renew, because Cartesia
    doesn't say at what hour. day: the day of the month they renew on (31: the last one)."""
    renews = month_day(now.year, now.month, day)
    if renews <= now:
        following = now.replace(day=1) + timedelta(days=32)
        renews = month_day(following.year, following.month, day)
    return renews + timedelta(days=1)


def _read() -> dict:
    """The count, with a new month begun when it is time. Call it with LOCK held. A file that can't be read
    counts as used up: Jarvis doesn't know what it sent then."""
    now = today()
    try:
        saved = json.loads(FILE.read_text(encoding="utf-8"))
        if not isinstance(saved, dict) or "used" not in saved:
            raise ValueError("Missing credit count")
        count = NEW | saved
        if (type(count["used"]) is not int or count["used"] < 0 or type(count["elsewhere"]) is not int
                or type(count["day"]) is not int or not 0 <= count["day"] <= 31
                or type(count["free_only"]) is not bool or not isinstance(count["problem"], str)):
            raise ValueError("Invalid credit count")
        for value in (count["again"], count["refused"]):
            if value != "" and date.fromisoformat(value).isoformat() != value:
                raise ValueError("Invalid credit date")
        again = date.fromisoformat(count["again"]) if count["again"] else None
    except FileNotFoundError:
        count, again = dict(NEW), None
    except (OSError, ValueError, TypeError):
        logger.warning("Cartesia's credits: the count can't be read, so they count as used up")
        count, again = NEW | {"used": FREE_CREDITS}, None
    count["day"] = count["day"] or now.day
    if again is None or now >= again:
        if again:
            count |= {"used": 0, "elsewhere": 0, "refused": "", "problem": "" if count["problem"] == "used_up" else count["problem"]}
        count["again"] = free_again(count["day"], now).isoformat()
    return count


def _write(count: dict) -> bool:
    try:
        FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary = FILE.with_suffix(".tmp")
        temporary.write_text(json.dumps(count), encoding="utf-8")
        os.replace(temporary, FILE)
        return True
    except OSError as error:
        logger.warning(f"Cartesia's credits: the count can't be saved ({type(error).__name__})")
        return False


def _change(**values):
    with LOCK:
        _write(_read() | values)


def _fits(count: dict, text: str) -> bool:
    if not count["free_only"]:
        return True
    if count["refused"]:  # Cartesia said no before our count did: one phrase a day finds out when it says yes
        return count["refused"] < today().isoformat() and len(text) <= FREE_CREDITS - SPARE_CREDITS
    return count["used"] + count["elsewhere"] + len(text) <= FREE_CREDITS - SPARE_CREDITS


def fits(text: str = "") -> bool:
    """Whether this text may be sent now. Always, unless "free only" is on."""
    with LOCK:
        return _fits(_read(), text)


def take(text: str) -> bool:
    """Count the text before it is sent. False: it must not be sent (used up, or it can't be counted)."""
    return _reserve(text)[0]


def _reserve(text: str) -> tuple[bool, bool]:
    """Remember whether this request is the daily retry before another voice can change the count."""
    with LOCK:
        count = _read()
        if not _fits(count, text):
            return False, False
        retry = bool(count["refused"]) and count["free_only"]
        if retry:
            count["refused"] = today().isoformat()
        count["used"] += len(text)
        return _write(count) or not count["free_only"], retry


def give_back(text: str):
    """Cartesia refused the request, which costs nothing."""
    with LOCK:
        count = _read()
        _write(count | {"used": max(0, count["used"] - len(text))})


def used_up():
    """Cartesia itself says the credits are used up (some were used outside Jarvis)."""
    with LOCK:
        count = _read()
        _write(count | {"used": max(count["used"], FREE_CREDITS), "refused": today().isoformat(), "problem": "used_up"})


def spoke(text: str, retry: bool):
    """It spoke. When it had said the credits were used up, they were renewed today."""
    with LOCK:
        count = _read()
        if count["refused"]:
            if not retry:
                return  # late audio from before a quota refusal is not evidence of a renewal
            now = today()
            count |= {"used": len(text), "day": now.day, "again": free_again(now.day, now).isoformat(), "refused": ""}
        elif not count["problem"]:
            return
        _write(count | {"problem": ""})


def key_refused():
    _change(problem="key")


def new_key():
    """A key Cartesia accepted. The count stays: it can be a second key of the same account."""
    _change(problem="")


def set_free_only(on: bool):
    _change(free_only=bool(on))


def set_day(day: int):
    """The day of the month the credits renew on. What was used stays counted until then."""
    if day in range(1, 32):
        _change(day=day, again=free_again(day, today()).isoformat())


def spoken() -> dict:
    """What this PC used, and until when that counts."""
    with LOCK:
        return {name: value for name, value in _read().items() if name in ("used", "again")}


def set_elsewhere(others: list[dict]):
    """What the user's other PCs used, each as spoken() says it; over once their month is. Within a month it only grows:
    a PC whose file can't be read now used its credits all the same."""
    used = sum(one["used"] for one in others if one["again"] > today().isoformat())
    with LOCK:
        count = _read()
        if used > count["elsewhere"]:
            _write(count | {"elsewhere": used})


def credits() -> dict:
    """For the settings page: used, left, minutes, day, again (ISO date), free_only, speaks (it may
    still be asked) and problem ("", "key" or "used_up")."""
    with LOCK:
        count = _read()
        count["used"] += count["elsewhere"]
        left = max(0, FREE_CREDITS - count["used"])
        return {name: count[name] for name in ("used", "day", "again", "free_only", "problem")} | {
            "left": left, "total": FREE_CREDITS, "spare": SPARE_CREDITS,
            "minutes": round(left / CREDITS_PER_MINUTE), "speaks": _fits(count | {"elsewhere": 0}, "A short sentence.")}


def headers(key: str) -> dict:
    return {"Authorization": f"Bearer {key}", "Cartesia-Version": API_VERSION}


def refusal(reply: httpx.Response) -> Refused:
    """What an answer other than 200 means."""
    try:
        code = reply.json().get("error_code")
    except (ValueError, AttributeError):
        code = None
    if code == "quota_exceeded" or reply.status_code == 402:
        return UsedUp()
    return KeyRefused() if reply.status_code == 401 or (reply.status_code == 403 and not code) else Refused()


def request_body(text: str, voice: str, language: str, sound: dict, knobs: dict | None = None) -> dict:
    """knobs: speed (percent) and mood from the voice room; Cartesia guides the mood only in English."""
    body = {"model_id": MODEL, "transcript": text, "voice": voice, "language": language, "output_format": sound}
    guide = {}
    if knobs and knobs["speed"] != 100:
        guide["speed"] = knobs["speed"] / 100
    if knobs and knobs["mood"] and language == "en":
        guide["emotion"] = knobs["mood"]
    return body | ({"generation_config": guide} if guide else {})


class CartesiaVoice(HttpVoice):
    """One of Cartesia's voices. romanian: another voice for Romanian sentences ("": the same one).
    both: English and Romanian together, so each phrase is spoken in its own language."""

    place = "cartesia"
    patience = 1.2
    url = f"{API}/tts/bytes"
    warm_url = API

    def __init__(self, key: str, voice: str, romanian: str = "", language: str = "en", both: bool = False, knobs: dict | None = None):
        super().__init__(key)
        self.knobs = knobs
        self.voice = voice or DEFAULT_VOICE
        self.romanian = romanian or self.voice
        self.language, self.both = language, both
        self.online = Online("api.cartesia.ai")

    def language_for(self, text: str) -> str:
        return (language_of(text) if self.both else "") or self.language

    def voice_for(self, text: str) -> str:
        return self.romanian if self.language_for(text) == "ro" else self.voice

    def sounds(self, text: str = "") -> str:
        turned = f" {self.knobs['speed']} {self.knobs['mood']}" if self.knobs else ""
        return f"{MODEL} {self.voice_for(text)} {self.language_for(text)}{turned}"

    def headers(self) -> dict:
        return headers(self.key)

    def body(self, text: str) -> dict:
        return request_body(text, self.voice_for(text), self.language_for(text),
                            {"container": "raw", "encoding": "pcm_s16le", "sample_rate": SAMPLE_RATE}, self.knobs)

    def refusal(self, reply: httpx.Response) -> Refused:
        return refusal(reply)

    def can_say(self, text: str) -> bool:
        return fits(text)

    async def stream(self, text: str):
        allowed, retry = _reserve(text)
        if not allowed:
            raise UsedUp
        heard = False
        try:
            async with aclosing(super().stream(text)) as pieces:
                async for pcm in pieces:
                    if not heard:
                        heard = True
                        spoke(text, retry)
                    yield pcm
        except Refused as problem:
            self._note(problem, text)
            raise

    def _note(self, problem: Refused, text: str):
        note_refusal(problem, text)
        if isinstance(problem, KeyRefused):
            self.rest(KEY_REST_SECS)
        elif isinstance(problem, UsedUp):
            self.rest(USED_UP_REST_SECS)


def note_refusal(problem: Refused, text: str):
    """Keep why Cartesia said no, for the settings page and the count."""
    give_back(text)
    if isinstance(problem, KeyRefused):
        key_refused()
    elif isinstance(problem, UsedUp):
        used_up()


async def speak_mp3(text: str, key: str, voice: str, language: str, timeout: float, knobs: dict | None = None) -> bytes:
    """A whole answer as MP3 (the phone, Telegram, calls), b"" when it may not be sent. Raises when
    Cartesia says no or doesn't answer."""
    allowed, retry = _reserve(text)
    if not allowed:
        return b""
    body = request_body(text, voice or DEFAULT_VOICE, language,
                        {"container": "mp3", "sample_rate": SAMPLE_RATE, "bit_rate": 64000}, knobs)
    async with httpx.AsyncClient(timeout=timeout) as client:
        reply = await client.post(f"{API}/tts/bytes", headers=headers(key), json=body)
    if reply.status_code != 200:
        problem = refusal(reply)
        note_refusal(problem, text)
        raise problem
    if reply.content:
        spoke(text, retry)
    return reply.content


# The settings page: both only read, so they cost no credits.

def key_problem(key: str) -> str:
    """Why Cartesia doesn't take this key, in plain words; "" when it does."""
    if key.startswith("sk_car_admin_"):
        return "That is an admin key. Make a normal API key on the same page: it starts with sk_car_."
    try:
        reply = httpx.get(f"{API}/voices", params={"limit": 1}, headers=headers(key), timeout=10)
    except (httpx.HTTPError, ValueError):  # ValueError: letters a header can't have
        return "Cartesia couldn't be reached. Check the internet and the key, then try again."
    if reply.status_code in (401, 403):
        return "Cartesia doesn't accept that key. Copy it again."
    return "" if reply.status_code == 200 else f"Cartesia had a problem (code {reply.status_code}). Try again in a minute."


def voices(key: str, language: str) -> dict[str, str]:
    """Cartesia's voices for one language, id -> name; the recommended English ones first."""
    found = {}
    params = {"limit": 100, "language": language}
    with httpx.Client(headers=headers(key), timeout=15) as client:
        for _ in range(PAGES):
            page = client.get(f"{API}/voices", params=params).raise_for_status().json()
            for one in page["data"]:
                kind = GENDERS.get(one.get("gender"), "")
                found[one["id"]] = one["name"] + (f" ({kind})" if kind else "")
            if not page.get("has_more") or not page["data"]:
                break
            params["starting_after"] = page["data"][-1]["id"]
    first = {one: name for one, name in RECOMMENDED.items() if language == "en"}
    rest = sorted(found.items(), key=lambda pair: pair[1].lower())
    return first | {one: name for one, name in rest if one not in first}
