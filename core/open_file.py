"""Opens a file in its own app, without waiting forever.

Windows' "open this" call normally takes a moment, but it can hang: the app is still starting, or
an earlier one shows a question. Jarvis must not hang with it. So the call gets its own thread, and
after a few seconds Jarvis goes on; the file still opens once Windows is ready.
"""
import asyncio
import contextlib
import os
import threading
from pathlib import Path

WAIT_SECS = 5


async def open_file(path: Path) -> bool:
    """True when Windows opened it, False when it is still busy with it. Raises OSError when
    Windows can't open it."""
    loop = asyncio.get_running_loop()
    answer = loop.create_future()

    def tell(error: OSError | None):
        if answer.done():
            return
        if error:
            answer.set_exception(error)
        else:
            answer.set_result(True)

    def start():
        problem = None
        try:
            os.startfile(path)
        except OSError as error:
            problem = error
        with contextlib.suppress(RuntimeError):  # Jarvis closed in the meantime
            loop.call_soon_threadsafe(tell, problem)

    # A daemon thread: one that hangs doesn't keep Jarvis from closing.
    threading.Thread(target=start, name="open a file", daemon=True).start()
    try:
        return await asyncio.wait_for(answer, WAIT_SECS)
    except TimeoutError:
        return False
