"""The words appear while the user is still talking (setting live_words): the recording so far goes
through Parakeet again and again, on this PC. What comes out is only shown.

Each look costs as much as recognising the recording. So the next one waits several times as long
as the last one took, and none starts once the recording is long.

A look at a short pause is the speech recognition's own (head_start): when nothing was said after
it, those are the words of the turn, and nobody waits for them once more at the end.
"""
import asyncio
import time
from collections.abc import Callable

import numpy as np

FIRST_LOOK_SECS = 0.7
SHORTEST_WAIT_SECS = 0.45
REST = 2.5  # times as long as the last look took
LONGEST_SECS = 14
RATE = 16000
PAUSE_MS = 100  # half the pause that can end a turn
PAUSE_LOOK_SECS = 0.04
NEW_SOUND_SECS = 0.03  # also the last sound of a word, after the gap inside it


def head_start(gate, stt) -> Callable[[], asyncio.Task | None] | None:
    """Gives a function that lets the speech recognition begin when the user just paused (None: this
    one can't)."""
    if not hasattr(stt, "begin"):
        return None
    heard = 0

    def look() -> asyncio.Task | None:
        nonlocal heard
        samples, heard = gate.at_pause(heard, PAUSE_MS, NEW_SOUND_SECS)
        return None if samples is None or len(samples) > LONGEST_SECS * RATE else stt.begin(samples)

    return look


async def show_words(recording: Callable[[], np.ndarray], hear: Callable[[np.ndarray], str] | None,
                     going_on: Callable[[], bool], show: Callable[[str], None],
                     paused: Callable[[], asyncio.Task | None] | None = None):
    """recording(): what was said so far. show(text) is called when the words changed. hear: None looks
    only at pauses. paused(): see head_start."""
    shown, wait, before, looked = "", FIRST_LOOK_SECS, 0, time.perf_counter()
    try:
        while True:
            await asyncio.sleep(min(wait, PAUSE_LOOK_SECS) if paused else wait)
            if not going_on():
                return
            words, began = paused() if paused else None, time.perf_counter()
            if words:
                text, _ = await asyncio.shield(words)
            elif not hear or began - looked < wait:
                continue
            else:
                samples = recording()
                if len(samples) > LONGEST_SECS * RATE:
                    return
                if len(samples) in (0, before):
                    continue
                before = len(samples)
                text = (await asyncio.to_thread(hear, samples)).strip()
            looked = time.perf_counter()
            wait = max(SHORTEST_WAIT_SECS, REST * (looked - began))
            if going_on() and text and text != shown:
                shown = text
                show(text)
    except asyncio.CancelledError:
        return
