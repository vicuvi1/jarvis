"""Feedback on a phone answer (round 3, brief 09): "Too slow", "Misheard me", "Wrong voice", "Answer was
cut off". Optional, and off until the user switches it on in the Growth room at the PC.

The phone names an answer by a reference it gets from here: a random word, bound to the phone that
asked and to that one completed answer, good for half an hour and gone when Jarvis closes. Which
phone, which way the answer went (live call, taking turns, voice message, typed) and the build are
worked out here, never taken from the phone. What is kept, and for how long, is Growth's
(plugins/growth/issues.py, bus topic "phone_feedback"); nothing of it is words.
"""
import hashlib
import secrets
from collections import deque

TAGS = ("too_slow", "misheard", "wrong_voice", "cut_off")
REF_SECS = 30 * 60
PER_MINUTE = 10
KEPT = 300  # answers a reference can still be asked for


class Refs:
    def __init__(self):
        self.asked: dict[str, tuple[str, float]] = {}  # request id → (the way it came, when)
        self.done: dict[tuple[int, str], dict] = {}  # (device, request id) → the completed answer
        self.refs: dict[str, dict] = {}
        self.taps: dict[int, deque] = {}

    def question(self, request_id: str, route: str, now: float):
        self.asked[request_id] = (route, now)
        while len(self.asked) > KEPT:
            self.asked.pop(next(iter(self.asked)))

    def answered(self, device_id: int, request_id: str) -> dict | None:
        """The answer to tell Growth about, or None for one nobody asked this way."""
        if request_id not in self.asked:
            return None
        route, asked = self.asked.pop(request_id)
        answer = {"device": device_id, "source": route, "asked": asked,
                  "answer": hashlib.sha256(f"{device_id}:{request_id}".encode()).hexdigest()[:32]}
        self.done[(device_id, request_id)] = answer
        while len(self.done) > KEPT:
            self.done.pop(next(iter(self.done)))
        return answer

    def open(self, device_id: int, request_id: str, now: float) -> tuple[str, dict] | None:
        """A fresh reference for this phone's own completed answer."""
        answer = self.done.get((device_id, request_id))
        if not answer:
            return None
        for ref in [ref for ref, one in self.refs.items() if now - one["ts"] > REF_SECS]:
            del self.refs[ref]
        ref = secrets.token_urlsafe(18)
        self.refs[ref] = answer | {"ts": now}
        return ref, answer

    def find(self, device_id: int, ref, now: float) -> dict | None:
        """The answer behind a reference: only for the phone it was made for, and only while it lasts."""
        answer = self.refs.get(ref) if isinstance(ref, str) else None
        if not answer or answer["device"] != device_id or now - answer["ts"] > REF_SECS:
            return None
        return answer

    def too_many(self, device_id: int, now: float) -> bool:
        taps = self.taps.setdefault(device_id, deque())
        while taps and now - taps[0] > 60:
            taps.popleft()
        taps.append(now)
        return len(taps) > PER_MINUTE

    def forget(self, device_id: int | None = None):
        """A phone that is no longer paired can name no answer; None: no phone can."""
        def stays(one):
            return device_id is not None and one["device"] != device_id

        self.done = {key: one for key, one in self.done.items() if stays(one)}
        self.refs = {ref: one for ref, one in self.refs.items() if stays(one)}
        self.taps = {} if device_id is None else {d: t for d, t in self.taps.items() if d != device_id}
