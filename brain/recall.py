"""Optional notes must never block an answer or swallow turn cancellation."""
import asyncio
import logging
import threading

VOICE_WAIT = 0.08
# A timeout stops the waiter, not the database thread. Keep the shared pool available
# for microphone work even when the knowledge store has stalled.
_SLOTS = threading.BoundedSemaphore(2)


def _bounded_lookup(recall, query):
    if not _SLOTS.acquire(blocking=False):
        return ""
    try:
        return recall(query)
    finally:
        _SLOTS.release()


async def context_for_turn(recall, query: str, origin: str, budget: float) -> str:
    wait = min(budget, VOICE_WAIT) if origin in ("mic", "button") else budget
    try:
        return await asyncio.wait_for(asyncio.to_thread(_bounded_lookup, recall, query), wait)
    except TimeoutError:
        return ""
    except Exception as exc:  # noqa: BLE001 - a failed optional lookup leaves the question intact
        logging.getLogger(__name__).warning("Skipping background notes (%s)", type(exc).__name__)
        return ""
