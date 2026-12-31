"""The action journal: an outward action (send, delete, book...) runs at most once per key.

Every "confirm" tool goes through run_once, from voice, a background job or a protocol. The key
is the origin, the job or request, the tool and its arguments. A key that is done gives back its
stored receipt; one that may have run (running or unknown: Jarvis closed, a timeout) is first
looked up at the provider with the tool's check(), and never simply run again.
"""
import asyncio
import hashlib
import json
import time

from core.plugin import ToolResult
from core.receipts import as_receipt, detail
from core.work import step_title

WAIT_SECS = 25
STILL_GOING = "Still working on it. I'll tell you when it's confirmed."
UNSURE = ("I'm not sure {what} went through, and I couldn't find it. Nothing was repeated: "
          "check, then ask me again if it's missing.")


def action_key(origin: str, owner: str, tool: str, args: dict) -> str:
    """origin: voice, job, protocol, schedule. owner: the job or the request it belongs to."""
    canonical = json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(f"{origin}|{owner}|{tool}|{canonical}".encode()).hexdigest()


class Actions:
    """Table actions in the main database. bus: for "announce" when a slow action ends."""

    def __init__(self, db, bus=None):
        self.db = db
        self.bus = bus
        db.execute("CREATE TABLE IF NOT EXISTS actions (id INTEGER PRIMARY KEY, key TEXT UNIQUE, "
                   "origin TEXT, request_id TEXT, job_id TEXT, tool TEXT, args_hash TEXT, "
                   "state TEXT, receipt TEXT, started REAL, finished REAL, error TEXT)")
        db.execute("UPDATE actions SET state='unknown' WHERE state IN ('planned','running')")

    def state(self, key: str) -> tuple[str, dict | None] | None:
        row = self.db.execute("SELECT state, receipt FROM actions WHERE key=?", (key,)).fetchone()
        return (row[0], json.loads(row[1]) if row[1] else None) if row else None

    def mark(self, key: str, state: str, receipt=None, error: str = ""):
        self.db.execute("UPDATE actions SET state=?, receipt=?, finished=?, error=? WHERE key=?",
                        (state, json.dumps(as_receipt(receipt)) if receipt else None,
                         time.time(), error, key))

    async def run_once(self, key: str, tool: str, args: dict, run, check=None, *,
                       origin: str = "", job_id: str | None = None,
                       request_id: str = "") -> ToolResult:
        """run(): the tool call, returns a ToolResult. check(args): looks the action up at the
        provider and returns its receipt, or None when it isn't there."""
        what = step_title(tool).lower()
        known = self.state(key)
        if known and known[0] == "done":
            return ToolResult(f"Already done earlier: {detail(known[1]) or what}.", receipt=known[1] or "")
        if known and known[0] in ("running", "unknown"):
            found = await self.look_up(check, args)
            if found:
                self.mark(key, "done", found)
                return ToolResult(f"Already done earlier: {detail(found) or what}.", receipt=found)
            self.mark(key, "unknown", error="not found at the provider")
            return ToolResult(UNSURE.format(what=what), is_error=True, transient=True)
        if known:
            self.db.execute("UPDATE actions SET state='running', started=?, error='' WHERE key=?",
                            (time.time(), key))
        else:
            self.db.execute(
                "INSERT INTO actions (key, origin, request_id, job_id, tool, args_hash, state, "
                "started) VALUES (?,?,?,?,?,?, 'running', ?)",
                (key, origin, request_id, job_id, tool, action_key("", "", tool, args), time.time()))
        task = asyncio.ensure_future(run())
        try:
            done, _ = await asyncio.wait({task}, timeout=WAIT_SECS)
        except asyncio.CancelledError:  # the job was cancelled; the action goes on, so keep how it ends
            task.add_done_callback(lambda finished: finished.cancelled() or self.record(key, finished))
            raise
        if not done:
            self.mark(key, "unknown", error="still running")
            task.add_done_callback(lambda finished: self.finished_late(key, what, finished))
            return ToolResult(STILL_GOING, transient=True)
        return self.record(key, task)

    def record(self, key: str, task) -> ToolResult:
        try:
            result = task.result()
        except asyncio.CancelledError:
            self.mark(key, "unknown", error="cancelled while running")
            raise
        except Exception as error:  # noqa: BLE001
            self.mark(key, "unknown", error=repr(error))
            return ToolResult("I couldn't tell whether it went through. Nothing was repeated.",
                              is_error=True, transient=True)
        if result.transient:
            self.mark(key, "unknown", result.receipt, result.content[:300])
        else:
            self.mark(key, "failed" if result.is_error else "done", result.receipt,
                      result.content[:300] if result.is_error else "")
        return result

    def finished_late(self, key: str, what: str, task):
        """A slow action ended after we stopped waiting: keep its outcome and say it."""
        if task.cancelled():
            return
        result = self.record(key, task)
        if self.bus is not None:
            text = (f"That's confirmed: {detail(result.receipt) or what}." if not result.is_error
                    else f"{what.capitalize()} didn't work: {result.content[:200]}")
            asyncio.ensure_future(self.bus.publish("announce", text))

    @staticmethod
    async def look_up(check, args: dict) -> dict | None:
        if not check:
            return None
        try:
            return as_receipt(await check(args))
        except Exception:  # noqa: BLE001
            return None

    async def settle(self, key: str, args: dict, check=None) -> dict | None:
        """After a restart: did this action happen? Its receipt, or None. Never runs it."""
        known = self.state(key)
        if not known:
            return None
        if known[0] == "done":
            return known[1] or {"verified": False}
        if known[0] in ("running", "unknown"):
            found = await self.look_up(check, args)
            if found:
                self.mark(key, "done", found)
                return found
        return None
