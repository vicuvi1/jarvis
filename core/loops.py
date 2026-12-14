"""Background loops that never die quietly, and fire-and-forget tasks whose errors are logged."""
import asyncio
from collections.abc import Awaitable, Callable

from loguru import logger

BACKOFF_SECS = (5, 30, 120)
running: set[asyncio.Task] = set()


async def keep_running(name: str, step: Callable[[], Awaitable], every: float):
    """Call step() every `every` seconds forever. An error is logged and the loop goes on,
    waiting a little longer after errors in a row."""
    errors = 0
    while True:
        await asyncio.sleep(every + (BACKOFF_SECS[min(errors, len(BACKOFF_SECS)) - 1] if errors else 0))
        try:
            await step()
            errors = 0
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            errors += 1
            logger.exception(f"Loop {name} failed ({errors} in a row); it keeps running")


def spawn(coroutine: Awaitable, name: str) -> asyncio.Task:
    """Start a task we don't wait for; its error is logged instead of lost."""
    task = asyncio.ensure_future(coroutine)
    running.add(task)

    def done(finished: asyncio.Task):
        running.discard(finished)
        if not finished.cancelled() and finished.exception():
            logger.opt(exception=finished.exception()).error(f"Task {name} failed")

    task.add_done_callback(done)
    return task
