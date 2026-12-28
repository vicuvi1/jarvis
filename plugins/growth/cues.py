"""Small sounds for Growth's milestones, off until the owner switches them on.

Four cues, each made here from a few numbers (no sample files, nothing musical): a soft tick when a review
the owner asked for is taken up, a short warm rise when a change was verified, a low tap when one was
undone, and two ticks when something waits for the owner. One cue per milestone, the most important one of
several that come together, never more than one in ten seconds, and nothing for background checks, model
requests, files or tests. A cue that may not sound now is dropped, never played later.

Nothing here opens a microphone or the network. The sound goes the way the alarms go (winsound, Windows'
own default speakers), and only when nothing else plays there.
"""
import io
import math
import struct
import sys
import wave

from plugins.growth import ledger

RATE = 22050  # as the wake-up sounds (plugins/morning/sounds.py)
TOP = 0.7  # of full scale at volume 100, so a cue never clips
BURST_SECS = 2  # milestones this close together are one burst: one cue
GAP_SECS = 10  # at most one cue in this time
FRESH_SECS = 90  # an older milestone is the past (the minute timer finds a new one within 60 s)
REQUEST_FRESH_SECS = 5  # the tick answers a press: later it would sound like a result
RUNS_LOOKED_AT = 5

# A cue is its parts (starts at ms, lasts ms, from Hz, to Hz), how fast it fades and how much of the
# octave above is mixed in (warmth)
CUES = {
    "request": {"parts": [(0, 70, 1250, 1250)], "fade": 5, "warmth": 0.0},
    "verified": {"parts": [(0, 240, 440, 590)], "fade": 3, "warmth": 0.3},
    "rollback": {"parts": [(0, 130, 150, 105)], "fade": 6, "warmth": 0.15},
    "needs_you": {"parts": [(0, 60, 900, 900), (150, 60, 900, 900)], "fade": 5, "warmth": 0.0},
}
IMPORTANCE = ("rollback", "needs_you", "verified", "request")  # the first wins a burst
CATEGORY = {"request": "cue_requests", "verified": "cue_changes", "rollback": "cue_changes", "needs_you": "cue_needs_you"}
SETTINGS = ("cues", "cue_volume", "cue_quiet_from", "cue_quiet_until", "cue_requests", "cue_changes", "cue_needs_you")
BUSY = {"listening": "you are talking", "thinking": "Jarvis is answering", "speaking": "Jarvis is speaking",
        "loading": "the voice is starting"}


def part(ms: int, start: float, end: float, fade: float, warmth: float) -> list[float]:
    """One piece of a cue: a tone that glides from start to end Hz, in softly (4 ms) and fading out."""
    count, phase, out = int(ms * RATE / 1000), 0.0, []
    soft = max(1, int(0.004 * RATE))
    for i in range(count):
        at = i / count
        phase += 2 * math.pi * (start + (end - start) * at) / RATE
        level = min(1.0, i / soft, (count - i) / soft) * math.exp(-fade * at)
        out.append(level * (math.sin(phase) + warmth * math.sin(2 * phase)))
    return out


def tone(name: str, volume: float) -> bytes:
    """The cue as 16-bit mono PCM at RATE. Its loudest point is `volume` percent of TOP."""
    cue = CUES[name]
    total = [0.0] * int(max(at + ms for at, ms, _, _ in cue["parts"]) * RATE / 1000)
    for at, ms, start, end in cue["parts"]:
        first = int(at * RATE / 1000)
        for i, value in enumerate(part(ms, start, end, cue["fade"], cue["warmth"])):
            total[first + i] += value
    peak = max(abs(value) for value in total) or 1.0
    scale = 32767 * TOP * max(0.0, min(100.0, float(volume))) / 100 / peak
    return b"".join(struct.pack("<h", round(value * scale)) for value in total)


def which(event: dict) -> str | None:
    """The cue for one event of a run (ledger.py), or None: most events have none. A review counts only
    when the owner asked for it; one Jarvis started by itself, a finished check or a model's answer is silent."""
    kind, payload = event.get("kind"), event.get("payload") or {}
    if kind == "claimed" and payload.get("why") == "now":
        return "request"
    return {"verified": "verified", "reverted": "rollback", "awaiting_approval": "needs_you"}.get(kind)


def quiet(hour: int, start: int, until: int) -> bool:
    """Whether the hour is in the quiet time, also one that goes past midnight. The same hour twice: no such time."""
    if start == until:
        return False
    return start <= hour < until if start < until else hour >= start or hour < until


def not_now(facts: dict) -> str:
    """Why no sound may be made at this moment, whatever the settings say; "" when one may."""
    if facts.get("engine", "idle") != "idle":
        return BUSY.get(facts["engine"], "Jarvis is busy")
    for fact, why in (("dictation", "you are dictating"), ("call", "a call"), ("private", "private chat"),
                      ("replay", "Jarvis is speaking"), ("locked", "the PC is locked")):
        if facts.get(fact):
            return why
    return "" if facts.get("route") else "no known speakers"


def silent(name: str, facts: dict, settings: dict, hour: int) -> str:
    """Why this cue stays silent; "" when it may sound."""
    if not settings.get("cues"):
        return "cues are off"
    if not settings.get(CATEGORY[name]):
        return "that kind is off"
    if quiet(hour, settings.get("cue_quiet_from", 22), settings.get("cue_quiet_until", 8)):
        return "quiet hours"
    return not_now(facts)


class Cues:
    """Decides which cue, if any, sounds for new events. Keeps only when the last one was played."""

    def __init__(self):
        self.last = None

    def due(self, events: list[dict], now: float, facts: dict, settings: dict, hour: int) -> str | None:
        """At most one cue for these events: the most important fresh milestone of the newest burst, if it
        may sound now and none sounded in the last GAP_SECS."""
        found = []
        for event in events:
            name, age = which(event), now - (event.get("utc") or 0)
            if name and age <= (REQUEST_FRESH_SECS if name == "request" else FRESH_SECS):
                found.append((name, event.get("utc") or 0))
        if not found:
            return None
        newest = max(utc for _, utc in found)
        burst = {name for name, utc in found if newest - utc <= BURST_SECS}
        name = next(one for one in IMPORTANCE if one in burst)
        if (self.last is not None and now - self.last < GAP_SECS) or silent(name, facts, settings, hour):
            return None
        self.last = now
        return name

    def preview(self, name: str, settings: dict, facts: dict | None = None) -> bytes:
        """The cue for the settings page's "preview", at the chosen volume: also while cues are off and in
        the quiet hours, but never over speech, a call or private chat. b"" when it may not sound."""
        if name not in CUES or (facts is not None and not_now(facts)):
            return b""
        return tone(name, settings.get("cue_volume", 40))


def new_events(store, seen: dict | None) -> tuple[list[dict], dict]:
    """The events of the newest runs that were not looked at yet, and where to go on next time. The first
    look (seen is None) only remembers the place: what happened before is never sounded. Reads only."""
    events, place = [], {}
    for run in ledger.runs_page(store, limit=RUNS_LOOKED_AT)["items"]:
        place[run["run_id"]] = run["seq"]
        if seen is not None and run["seq"] > seen.get(run["run_id"], 0):
            events += ledger.receipt(store, run["run_id"], seen.get(run["run_id"], 0))["events"]
    return events, place


def route() -> str | None:
    """Where a cue would be heard: Windows' default speakers, or None when there are none or nobody can say."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        return "default" if ctypes.windll.winmm.waveOutGetNumDevs() > 0 else None
    except Exception:  # noqa: BLE001
        return None


def locked() -> bool:
    """Whether the PC shows its lock screen. A PC that can't be asked counts as locked."""
    if sys.platform != "win32":
        return True
    try:
        import ctypes

        user32 = ctypes.windll.user32
        user32.OpenInputDesktop.restype = ctypes.c_void_p
        desktop = user32.OpenInputDesktop(0, False, 0x0001)  # only to read; Windows refuses it at the lock screen
        if not desktop:
            return True
        user32.CloseDesktop(ctypes.c_void_p(desktop))
        return False
    except Exception:  # noqa: BLE001
        return True


def as_wav(pcm: bytes, rate: int) -> bytes:
    made = io.BytesIO()
    with wave.open(made, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(pcm)
    return made.getvalue()


def play(pcm: bytes, rate: int):
    """Plays the cue once on Windows' default speakers and waits for its end. While an alarm or another
    sound of Jarvis plays there (SND_NOSTOP), nothing is played and nothing is stopped."""
    if sys.platform != "win32":
        return
    import winsound

    try:
        winsound.PlaySound(as_wav(pcm, rate), winsound.SND_MEMORY | winsound.SND_NODEFAULT | winsound.SND_NOSTOP)
    except RuntimeError:
        pass
