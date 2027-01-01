"""Jarvis calls the user's phone: "call me", "call me in ten minutes", "find my phone".

Every way to the phone rings at once: the open page, the Android app (also while it is closed), the
browser's notifications (Web Push), and the user's own Telegram chat and ntfy when they are set up (bus
topic "phone_rings"). Who answers gets an ordinary call with Jarvis, in which Jarvis says first why it calls.
It only ever rings the user's own paired phones, so it needs no yes. A call nobody took becomes a note.

A ring's id is a secret that only the phones get: with it a notification can say "decline" while the
page is closed, and nothing else.
"""
import asyncio
import secrets
import time
from collections import deque
from datetime import datetime

from core.loops import spawn

RING_SECS = 45
GREETING_SECS = 90  # how long an answered call may take to join before Jarvis keeps its words to itself
MOST_BY_ITSELF, WITHIN_SECS = 4, 15 * 60  # so a mistake never makes the phone ring all evening
LATE_SECS = 10 * 60  # a planned call the PC slept through for longer than this becomes a note
ASLEEP_SECS = 60  # nobody looked for planned calls for this long: the PC slept, or Jarvis was closed
SETTLE_SECS = 90  # after that the phones need a moment to find the PC again
LONGEST_WORDS = 600
HELLO = {"en": "Hi, it's Jarvis.", "ro": "Salut, sunt Jarvis."}
WHAT_NOW = {"en": "What can I do for you?", "ro": "Cu ce te ajut?"}
NO_PHONE = 'No phone is paired yet. Say "pair my phone" first.'
NO_WAY = ("I can't reach your phone now. Open Jarvis on it, or turn on notifications there, and I can ring it.")
RINGING_ALREADY = "Your phone is ringing already."
TOO_OFTEN = "I called you a few times just now, so I sent a note instead."
OVER_WORDS = {"answered": "You answered on another device.", "declined": "The call is over."}


class Ring:
    """One call to the phone. state: ringing, answered, declined, missed."""

    def __init__(self, words: str):
        self.id = secrets.token_urlsafe(16)
        self.words = words
        self.began = time.time()
        self.state = "ringing"
        self.over = asyncio.Event()

    def event(self) -> dict:
        """For a page or the Android app. secs: how long it still rings."""
        return {"type": "ring", "id": self.id, "words": self.words,
                "secs": max(1, round(self.began + RING_SECS - time.time()))}

    def end(self, state: str):
        self.state = state
        self.over.set()


class Ringer:
    """companion: the plugin (phones, listeners, broadcast, notes)."""

    def __init__(self, companion):
        self.companion = companion
        self.now: Ring | None = None
        self.last: Ring | None = None
        self.greetings: dict[int, tuple[str, float]] = {}  # device → what Jarvis says first, until when
        self.took: tuple[str, int, str] = ("", 0, "")  # the call answered last: its id, the phone, Jarvis's words
        self.looked = self.awake_since = 0.0  # planned calls: the last look, and the first one after a sleep
        self.by_itself: deque[float] = deque(maxlen=MOST_BY_ITSELF)
        self.store = companion.ctx.store
        self.store.execute("CREATE TABLE IF NOT EXISTS planned_calls (id INTEGER PRIMARY KEY, due REAL, words TEXT)")

    def language(self) -> str:
        return "ro" if self.companion.ctx.settings.app_settings.get("language") == "ro" else "en"

    def first_words(self, words: str) -> str:
        language = self.language()
        return f"{HELLO[language]} {words or WHAT_NOW[language]}"

    async def ring(self, words: str = "", by_itself: bool = False) -> tuple[bool, str]:
        """Ring now. (whether it rings, what to tell the user). by_itself: nobody pressed a button for it."""
        companion, words = self.companion, " ".join(words.split())[:LONGEST_WORDS]
        if companion.ctx.is_private():
            return False, "Private chat is on, so I don't call your phone now."
        if not companion.phones():
            return False, NO_PHONE
        if self.now:
            return False, RINGING_ALREADY
        if by_itself and len(self.by_itself) == MOST_BY_ITSELF and time.time() - self.by_itself[0] < WITHIN_SECS:
            await companion.tell_phones(words or "Jarvis wanted to talk to you.")
            return False, TOO_OFTEN
        ring = self.now = Ring(words)
        others = {"words": words, "url": f"{companion.url}/?tab=chat&call=1&ring={ring.id}", "taken": []}
        await companion.ctx.bus.publish("phone_rings", others)
        if not (companion.listeners or companion.with_notices() or others["taken"]):
            self.now = None
            return False, NO_WAY
        if by_itself:
            self.by_itself.append(time.time())
        companion.broadcast(ring.event(), apps=True)
        # A locked phone shows this, so it never says why Jarvis calls
        spawn(companion.push_note({"title": "Jarvis is calling", "body": "Tap to talk.", "ring": ring.id,
                                   "secs": RING_SECS}, companion.push_rows(), RING_SECS), "ringing the phone")
        spawn(self.wait(ring), "the phone rings")
        return True, "I'm calling your phone."

    async def wait(self, ring: Ring):
        try:
            await asyncio.wait_for(ring.over.wait(), RING_SECS)
        except TimeoutError:
            ring.state = "missed"
        self.now, self.last = None, ring
        self.companion.broadcast({"type": "ring_over", "id": ring.id, "state": ring.state}, apps=True)
        if ring.state == "missed":
            await self.companion.tell_phones(f"I called you. {ring.words}".strip(), tag="ring")
        else:  # the browsers' notifications go on ringing until they are told
            await self.companion.push_note({"title": "Jarvis", "body": OVER_WORDS[ring.state], "over": ring.id},
                                           self.companion.push_rows(), RING_SECS)

    def answer(self, device: dict, ring_id: str) -> str | None:
        """This phone takes the call. What Jarvis says first, or None when it doesn't ring any more."""
        if not self.now or not secrets.compare_digest(self.now.id, ring_id) or self.now.state != "ringing":
            return None
        says = self.first_words(self.now.words)
        self.greetings[device["id"]] = says, time.monotonic() + GREETING_SECS
        self.took = ring_id, device["id"], says
        self.now.end("answered")
        return says

    def answered_by(self, device: dict, ring_id: str) -> str | None:
        """Jarvis's first words again, for the phone that took this call and never got them (the network changed)."""
        taken, owner, says = self.took
        waits = self.greetings.get(owner, ("", 0))[1] > time.monotonic()
        return says if taken and waits and owner == device["id"] and secrets.compare_digest(taken, ring_id) else None

    def decline(self, ring_id: str, busy: bool = False) -> bool:
        """busy: nobody said no, the phone is already in a call with Jarvis. Then it becomes a note."""
        if not self.now or not secrets.compare_digest(self.now.id, ring_id):
            return False
        self.now.end("missed" if busy else "declined")
        return True

    def greeting(self, device_id: int) -> str:
        """What Jarvis has to say first in this phone's call, once: the engine asks when it can speak."""
        says, until = self.greetings.pop(device_id, ("", 0))
        return says if time.monotonic() < until else ""

    # Calls for later

    def plan(self, due: float, words: str):
        self.store.execute("INSERT INTO planned_calls (due, words) VALUES (?, ?)", (due, words[:LONGEST_WORDS]))

    def planned(self) -> list[tuple[int, float, str]]:
        return self.store.execute("SELECT id, due, words FROM planned_calls ORDER BY due").fetchall()

    def cancel_planned(self) -> int:
        count = len(self.planned())
        self.store.execute("DELETE FROM planned_calls")
        return count

    async def run_due(self):
        """Every few seconds: the planned call whose time has come. In private chat it waits until that is over."""
        now = time.time()
        if now - self.looked > ASLEEP_SECS:
            self.awake_since = now
        self.looked = now
        due = next((row for row in self.planned() if row[1] <= now), None)
        if not due or self.now or self.companion.ctx.is_private():
            return
        call_id, when, words = due
        if when < self.awake_since and now - self.awake_since < SETTLE_SECS:
            return
        self.store.execute("DELETE FROM planned_calls WHERE id=?", (call_id,))
        clock = datetime.fromtimestamp(when).strftime("%H:%M")
        if now - when > LATE_SECS:
            await self.companion.tell_phones(f"I wanted to call you at {clock}, but the PC was off or asleep. {words}".strip())
            return
        rings, said = await self.ring(words, by_itself=True)
        if not rings and said != TOO_OFTEN:
            await self.companion.tell_phones(f"I couldn't call you at {clock}. {words}".strip())
