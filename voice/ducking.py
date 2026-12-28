"""Turns down other apps (music, videos) while you and Jarvis talk, then turns them back up. Also
knows whether one of them can be heard right now (`plays`): then only the name or the key counts.

The microphone hears your speakers too, and music over your words is what speech recognition
gets wrong most. Echo cancelling (voice/echo.py) only removes Jarvis's own voice.

Windows keeps a volume per app and remembers it, so the original volumes are also written to a
file: if Jarvis is closed in the middle, the next start puts them back.
"""
import asyncio
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from loguru import logger

from core.paths import DATA_DIR

CONVERSATION = {"listening", "thinking", "speaking"}
AUDIBLE = 0.001  # of full loudness; an app that is open but silent is at 0
LOOKS, LOOK_EVERY_SECS = 4, 0.04  # words have gaps: look a few times before calling it silent
PLAYS_TIMEOUT_SECS = 0.6
QUIET = 0.2
RESTORE_AFTER_SECS = 1.5


def other_apps() -> list:
    """The volume sessions of every app that plays sound, except Jarvis."""
    from pycaw.pycaw import AudioUtilities

    return [session for session in AudioUtilities.GetAllSessions()
            if session.ProcessId not in (0, os.getpid())]


def loudness(session) -> float:
    """How loud this app is at this moment, 0 to 1."""
    from pycaw.pycaw import IAudioMeterInformation

    return session._ctl.QueryInterface(IAudioMeterInformation).GetPeakValue()


def allow_com():
    """Windows' audio controls need this once in each thread that uses them."""
    import comtypes

    comtypes.CoInitialize()


class MusicDucker:
    """follow(status) gets every status of the voice engine. All volume changes happen in one
    background thread, in order, so they never hold up the audio."""

    def __init__(self, sessions=other_apps, file: Path = DATA_DIR / "turned_down.json"):
        self.sessions = sessions
        self.loudness = loudness
        self.file = file
        self.enabled = False
        self.leave_alone: int | None = None  # the app a call runs in: Jarvis listens to its sound
        self.talking = False
        self.timer: threading.Timer | None = None
        self.thread = ThreadPoolExecutor(1, "ducking", initializer=allow_com)

    def follow(self, status: str):
        talking = self.enabled and status in CONVERSATION
        if talking == self.talking:
            return
        self.talking = talking
        if self.timer:
            self.timer.cancel()
            self.timer = None
        if talking:
            self.thread.submit(self.safely, self.turn_down)
        else:
            self.timer = threading.Timer(RESTORE_AFTER_SECS, self.restore)
            self.timer.daemon = True
            self.timer.start()

    async def plays(self) -> bool:
        """Can another app be heard right now (a song, a video, a call)? If Windows doesn't
        answer in time: no, so that Jarvis listens as if nothing played."""
        job = self.thread.submit(self.somebody_plays)
        try:
            return await asyncio.wait_for(asyncio.wrap_future(job), PLAYS_TIMEOUT_SECS)
        except Exception as error:  # noqa: BLE001
            logger.warning(f"Could not check whether another app plays: {type(error).__name__}")
            return False

    def somebody_plays(self) -> bool:
        playing = [session for session in self.sessions()
                   if session.State == 1 and session.ProcessId != self.leave_alone]
        for look in range(LOOKS if playing else 0):
            if look:
                time.sleep(LOOK_EVERY_SECS)
            if any(self.loudness(session) > AUDIBLE for session in playing):
                return True
        return False

    def restore(self):
        """Put the volumes back now. Returns the job, so closing Jarvis can wait for it."""
        return self.thread.submit(self.safely, self.turn_up)

    def safely(self, job):
        try:
            job()
        except Exception as error:  # noqa: BLE001
            logger.warning(f"Could not change the volume of other apps: {error}")

    def turn_down(self):
        if self.file.exists():
            return
        before = {}
        sessions = self.sessions()
        for session in sessions:
            volume = session.SimpleAudioVolume.GetMasterVolume()
            if session.State == 1 and volume > 0 and session.ProcessId != self.leave_alone:
                before[session.Identifier] = volume
        if not before:
            return
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps(before), encoding="utf-8")
        for session in sessions:
            if session.Identifier in before:
                session.SimpleAudioVolume.SetMasterVolume(before[session.Identifier] * QUIET, None)

    def turn_up(self):
        """An app whose volume you changed yourself in the meantime is left alone."""
        if not self.file.exists():
            return
        before = json.loads(self.file.read_text(encoding="utf-8"))
        for session in self.sessions():
            volume = before.get(session.Identifier)
            now = session.SimpleAudioVolume.GetMasterVolume()
            if volume is not None and abs(now - volume * QUIET) < 0.01:
                session.SimpleAudioVolume.SetMasterVolume(volume, None)
        self.file.unlink()
