"""The "Since yesterday" card on the start page: what happened since the user last ended a day, from
what Jarvis has saved. No Claude call, and nothing is shown when nothing happened."""
from datetime import datetime, timedelta

SHOW_UNTIL_HOUR = 14
DONE = ("done", "partial")
NAMES_SHOWN = 2


def some(count: int, one: str, many: str = "") -> str:
    return f"{count} {one if count == 1 else many or one + 's'}"


def lines(app, now: datetime | None = None) -> list[dict]:
    """[{text, ask}]: ask is what a click says to Jarvis, or "" for nothing to ask."""
    now = now or datetime.now()
    if app.manager.private or now.hour >= SHOW_UNTIL_HOUR:
        return []
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    since, found = (today - timedelta(days=1)).timestamp(), []
    tasks, memory = app.plugin("tasks"), app.plugin("memory")
    if tasks:
        jobs = tasks.ctx.store.execute("SELECT goal, status FROM tasks WHERE finished >= ? ORDER BY finished DESC",
                                       (since,)).fetchall()
        done = [goal for goal, status in jobs if status in DONE]
        if done:
            found.append({"text": f"{some(len(done), 'job')} finished: " + ", ".join(goal[:60] for goal in done[:NAMES_SHOWN])
                                  + ("…" if len(done) > NAMES_SHOWN else ""), "ask": "What did my jobs find?"})
        failed = sum(status in ("failed", "uncertain") for _, status in jobs)
        if failed:
            found.append({"text": f"{some(failed, 'job')} didn't work out", "ask": "Which jobs failed, and why?"})
    if memory:
        due = [row["text"] for row in memory.commitments() if row["due"] and row["due"] <= f"{now:%Y-%m-%d}"]
        if due:
            found.append({"text": f"{some(len(due), 'promise')} due: {due[0][:80]}", "ask": "What am I forgetting?"})
    asked, cost = app.db.execute("SELECT COUNT(*), COALESCE(SUM(dollars), 0) FROM turns WHERE ts >= ? AND ts < ?",
                                 (since, today.timestamp())).fetchone()
    if asked:
        found.append({"text": f"Yesterday: {some(asked, 'question')}" + (f", ${cost:.2f}" if cost >= 0.005 else ""), "ask": ""})
    return found if any(line["ask"] for line in found) else []
