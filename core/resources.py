"""Shared things only one job may use at a time: the user's mouse and keyboard ("hands"), a
job's hidden browser, calendar writes. Held only around one call, never across a wait for
the user's yes."""
import asyncio
import weakref
from contextlib import asynccontextmanager

locks = weakref.WeakKeyDictionary()
holders: dict[str, str] = {}


def lock_for(name: str) -> asyncio.Lock:
    """One lock per name and event loop (a restarted engine has a new loop)."""
    return locks.setdefault(asyncio.get_running_loop(), {}).setdefault(name, asyncio.Lock())


def resource_for(tool: str, job_id: str = "") -> str | None:
    """Which shared resource a tool call needs, by its full name."""
    if tool.startswith(("computer__", "protocols__")) or tool in ("windows-mcp__Click",
                                                                  "windows-mcp__Type"):
        return "hands"
    if tool.startswith("hidden_browser__"):  # each job has its own tab (plugins/hidden_browser)
        return f"browser:{job_id}"
    if tool in ("google__calendar_add_event", "google__calendar_update_event",
                "google__calendar_delete_event"):
        return "calendar"
    return None


def holder(name: str) -> str | None:
    """Who has the resource now, for the window ("used by protocol 'Morning'")."""
    return holders.get(name)


def busy(name: str) -> bool:
    return lock_for(name).locked()


@asynccontextmanager
async def hold(name: str | None, owner: str):
    """async with hold("hands", "job 3"): ... Waits while someone else has it."""
    if name is None:
        yield
        return
    async with lock_for(name):
        holders[name] = owner
        try:
            yield
        finally:
            holders.pop(name, None)


@asynccontextmanager
async def let_go(name: str, owner: str):
    """Inside hold(name, owner): others may have it while the owner waits for the user's yes."""
    if holders.get(name) != owner:
        yield
        return
    holders.pop(name)
    lock_for(name).release()
    try:
        yield
    finally:
        await lock_for(name).acquire()
        holders[name] = owner
