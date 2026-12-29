"""Background loops and threads that never die quietly, and fire-and-forget tasks whose errors are logged."""
import asyncio
import time
from collections.abc import Awaitable, Callable

from loguru import logger

BACKOFF_SECS = (5, 30, 120)
LOOP_WAITS = (1, 2, 5, 15, 30)  # before a broken event loop goes on: the first time, the second...
CALM_SECS = 60  # so long without an error: the next one counts as the first again
running: set[asyncio.Task] = set()
# Each loop's last sign of life, for the health page: name → at, every, errors, last_error.
ticks: dict[str, dict] = {}


def run_loop(loop: asyncio.AbstractEventLoop, name: str, broke: Callable[[], None] | None = None):
    """What a thread with an event loop of its own runs, until loop.stop(). When Windows has no memory
    left, asyncio's wait for the next event itself fails, and the thread would end with everything that
    lives on it. Everything is still there, so the loop goes on after a short wait; broke() is told."""
    error, tries, began = None, 0, 0.0
    while not loop.is_closed():
        try:
            if error is not None:
                time.sleep(LOOP_WAITS[min(tries, len(LOOP_WAITS)) - 1])
                logger.opt(exception=error).error(f"The loop of {name} broke ({tries} in a row); it goes on")
                if broke:
                    broke()
            error, began = None, time.monotonic()
            loop.run_forever()
            return
        except BaseException as caught:  # noqa: BLE001 - also writing the error down needs memory
            error = caught
            tries = 1 if began and time.monotonic() - began > CALM_SECS else tries + 1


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
