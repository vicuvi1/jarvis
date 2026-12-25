"""The words appear while the user is still talking (setting live_words): the recording so far goes
through Parakeet again and again, on this PC. What comes out is only shown. The turn itself still
uses the whole recording, so a wrong word here changes nothing.

Each look costs as much as recognising the recording. So the next one waits several times as long
as the last one took, and none starts once the recording is long.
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


async def show_words(recording: Callable[[], np.ndarray], hear: Callable[[np.ndarray], str],
                     going_on: Callable[[], bool], show: Callable[[str], None]):
    """recording(): what was said so far. show(text) is called when the words changed."""
    shown, wait, before = "", FIRST_LOOK_SECS, 0
    try:
        while True:
            await asyncio.sleep(wait)
            if not going_on():
                return
            samples = recording()
            if len(samples) > LONGEST_SECS * RATE:
                return
            if len(samples) == before or not len(samples):
                continue
            if not going_on():
                return
            before, began = len(samples), time.perf_counter()
            text = (await asyncio.to_thread(hear, samples)).strip()
            wait = max(SHORTEST_WAIT_SECS, REST * (time.perf_counter() - began))
            if going_on() and text and text != shown:
                shown = text
                show(text)
    except asyncio.CancelledError:
        return
