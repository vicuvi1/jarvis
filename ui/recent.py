"""The window's "What did you just do?" (Ask Jarvis, the Ink look): the one operation Jarvis
finished last, from what is already saved. No Claude call, and nothing in private chat.

It shows a title, when it ended, how it ended and where to look (the task's thread or Growth's
receipt). Never a step's thoughts, a tool's arguments, a command or a path on this PC.
"""
import re

from core.work import step_title

TASK_ENDS = {"done": "Done", "partial": "Partly done", "failed": "Failed", "cancelled": "Cancelled",
             "uncertain": "May have run: check it"}
REVIEW_ENDS = {"done": "Finished", "no_change": "Finished: nothing changed", "incomplete": "Finished, but not everything "
               "was checked", "verified": "Verified", "reverted": "Reverted", "blocked": "Blocked", "failed": "Failed",
               "rejected": "Rejected", "expired": "Expired", "deferred": "Put off", "cancelled": "Cancelled",
               "interrupted": "Interrupted"}
TOOL_ENDS = {"ok": "Done", "empty": "Done: nothing found", "unverified": "Done, not checked", "error": "Didn't work"}
PATH = re.compile(r"(?:[A-Za-z]:[\\/]|\\\\|/(?:home|Users|tmp|var|mnt)/)[^\s\"'<>|]*")
NOTHING = {"none": True, "text": "No recorded activity"}


def without_paths(text: str, limit: int = 160) -> str:
    """One line of a result with only the last part of any path of this PC."""
    line = " ".join(str(text or "").split())
    line = PATH.sub(lambda path: re.split(r"[\\/]", path[0].rstrip("\\/"))[-1], line)
    return line if len(line) <= limit else line[:limit - 1].rstrip() + "…"


def last_activity(app) -> dict:
    """{"title", "when" (seconds since 1970), "result", "open": {"kind": "task" | "growth", "id"} or None},
    or {"none": True, "text"} when nothing is recorded or the chat is private."""
    if app.manager.private:
        return NOTHING
    found = [one for one in (last_task(app), last_review(app), last_tool(app)) if one]
    return max(found, key=lambda one: one["when"]) if found else NOTHING


def last_task(app) -> dict | None:
    tasks = app.plugin("tasks")
    row = tasks and tasks.ctx.store.execute(
        "SELECT id, goal, status, result, finished FROM tasks WHERE finished IS NOT NULL AND status IN "
        f"({','.join('?' * len(TASK_ENDS))}) ORDER BY finished DESC LIMIT 1", tuple(TASK_ENDS)).fetchone()
    if not row:
        return None
    number, goal, status, result, finished = row
    words = TASK_ENDS[status] + (f": {without_paths(result)}" if result and status in ("done", "partial") else "")
    return {"title": without_paths(goal, 90), "when": finished, "result": words, "open": {"kind": "task", "id": number}}


def last_review(app) -> dict | None:
    growth = app.plugin("growth")
    store = getattr(getattr(growth, "ctx", None), "store", None)
    has_runs = store and store.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='runs'").fetchone()
    row = has_runs and store.execute(
        "SELECT run_id, kind, outcome, finished FROM runs WHERE finished IS NOT NULL ORDER BY finished DESC LIMIT 1").fetchone()
    if not row:
        return None
    run_id, kind, outcome, finished = row
    return {"title": "Reviewed Jarvis" if kind == "review" else f"Growth: {str(kind).replace('_', ' ')}", "when": finished,
            "result": REVIEW_ENDS.get(outcome, "Ended"), "open": {"kind": "growth", "id": run_id}}


def last_tool(app) -> dict | None:
    row = app.db.execute(
        "SELECT ts, plugin, tool, status FROM tool_calls WHERE status IN (?, ?, ?, ?) ORDER BY id DESC LIMIT 1",
        tuple(TOOL_ENDS)).fetchone()
    if not row:
        return None
    when, plugin, tool, status = row
    return {"title": step_title(f"{plugin}__{tool}"), "when": when, "result": TOOL_ENDS[status], "open": None}
