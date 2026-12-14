"""Background loops that never die quietly, and fire-and-forget tasks whose errors are logged."""
import asyncio
import time
from collections.abc import Awaitable, Callable

from loguru import logger

BACKOFF_SECS = (5, 30, 120)
running: set[asyncio.Task] = set()
# Each loop's last sign of life, for the health page: name → at, every, errors, last_error.
ticks: dict[str, dict] = {}


async def keep_running(name: str, step: Callable[[], Awaitable], every: float):
    """Call step() every `every` seconds forever. An error is logged and the loop goes on,
    waiting a little longer after errors in a row."""
    errors = 0
    tick = ticks[name] = {"at": time.time(), "every": every, "errors": 0, "last_error": "",
                          "stopped": False}
    try:
        while True:
            await asyncio.sleep(every + (BACKOFF_SECS[min(errors, len(BACKOFF_SECS)) - 1] if errors else 0))
            try:
                await step()
                errors = 0
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001
                errors += 1
                tick["last_error"] = f"{type(error).__name__}: {error}"[:200]
                logger.exception(f"Loop {name} failed ({errors} in a row); it keeps running")
            tick["at"], tick["errors"] = time.time(), errors
    finally:
        tick["stopped"] = True


def loop_health(now: float | None = None) -> list[dict]:
    """Every loop with whether it is alive: it ticked within twice its period plus the
    longest back-off, and wasn't stopped."""
    now = now or time.time()
    rows = []
    for name, tick in sorted(ticks.items()):
        late = now - tick["at"] > tick["every"] * 2 + BACKOFF_SECS[-1]
        rows.append({"name": name, "alive": not tick["stopped"] and not late,
                     "secs_ago": round(now - tick["at"]), "errors": tick["errors"],
                     "last_error": tick["last_error"]})
    return rows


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
