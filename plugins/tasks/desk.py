"""What the user does with a job on the Tasks list besides talking to it: pause it, run it again, give
it a file, repeat it on a schedule, put the waiting ones in another order, find an old one.

The window calls one method, task(action, ...); the actions are the methods named in ACTIONS.
Everything here runs on the engine's loop, like the plugin itself.
"""
import json
from pathlib import Path
from statistics import median

from core.plugin import ToolResult

ACTIONS = {"pause", "resume", "again", "give_file", "order", "find", "repeat", "estimate"}
FOUND = 40
LEARN_FROM = 20
FEWEST_ALIKE = 2
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
FILE_GIVEN = "I'm giving you a file for this job: {path}. Read it with files__read (a picture: files__look) and use it."


def number_of(task_id: str) -> int:
    return int(str(task_id).removeprefix("task-"))


class Desk:
    def __init__(self, plugin):
        self.plugin = plugin

    @property
    def db(self):
        return self.plugin.ctx.store

    async def do(self, action: str, *args):
        if action not in ACTIONS:
            raise ValueError(f"A job has no action {action!r}")
        return await getattr(self, action)(*args)

    async def pause(self, task_id: str) -> str:
        """It stops after the step it is on and keeps everything it knows. Returns what is wrong,
        or ""."""
        job = self.plugin.active.get(number_of(task_id))
        if not job or job.live:
            return "Only a job that is working can be paused."
        await job.pause()
        self.plugin.pump()  # another job may take its place
        return ""

    async def resume(self, task_id: str) -> str:
        job = self.plugin.active.get(number_of(task_id))
        if not job or not job.paused:
            return "That job isn't paused."
        if self.plugin.full():
            return "Four jobs are working already. It can go on when one of them is finished."
        await job.go_on()
        return ""

    async def again(self, task_id: str, goal: str) -> str:
        """The same job as a new one, with the words the user changed."""
        row = self.db.execute("SELECT scope FROM tasks WHERE id=?", (number_of(task_id),)).fetchone()
        if not row:
            return "That job isn't there any more."
        if json.loads(row[0] or "{}").get("live"):
            return "That one was done on your screen. Ask me again and I'll do it there."
        result = await self.plugin.start({"goal": goal})
        return result.content if result.is_error else ""

    async def give_file(self, task_id: str, path: str) -> str:
        """The user dropped a file on a job: that job may read this one file."""
        real = Path(path)
        if not real.is_file():
            return "Drop a file, not a folder."
        number = number_of(task_id)
        lend = {"path": str(real), "job": number, "problem": "The files plugin is off."}
        await self.plugin.ctx.bus.publish("lend_file", lend)
        if lend["problem"]:
            return lend["problem"]
        changed: ToolResult = await self.plugin.change({"job": f"task-{number}",
                                                        "instruction": FILE_GIVEN.format(path=real)})
        return changed.content if changed.is_error else ""

    async def order(self, task_ids: list[str]) -> str:
        """The waiting jobs, first to last, as the user dragged them."""
        for place, task_id in enumerate(reversed(task_ids), start=1):
            self.db.execute("UPDATE tasks SET priority=? WHERE id=? AND status='queued'",
                            (place, number_of(task_id)))
        self.plugin.pump()
        return ""

    async def find(self, words: str) -> list[dict]:
        """Every job ever done whose goal or result has all the words, newest first."""
        wanted = [word for word in words.lower().split() if word]
        rows = self.db.execute("SELECT id, goal, result FROM tasks ORDER BY id DESC").fetchall()
        found = [number for number, goal, result in rows
                 if all(word in f"{goal} {result}".lower() for word in wanted)][:FOUND]
        return self.plugin.overview(only=found) if found else []

    async def repeat(self, task_id: str, clock: str, days: list[str]) -> str:
        """The same job at a time of day, on these days. The routines plugin keeps the schedule. It
        asks for a yes by voice; here the click on Repeat is that yes."""
        row = self.db.execute("SELECT goal FROM tasks WHERE id=?", (number_of(task_id),)).fetchone()
        if not row or not set(days) <= set(DAYS):
            return "That job can't be repeated."
        result = await self.plugin.ctx.run_agent_tool(
            "routines__schedule", {"kind": "task", "what": row[0], "time": clock, "days": days})
        return result.content if result.is_error else ""

    async def estimate(self, goal: str) -> dict | None:
        """What a job will probably cost and take, from the user's own earlier jobs: the ones like
        it when there are two or more, else the last twenty. None before there are three."""
        return estimate(self.db, goal, self.plugin.alike)


def estimate(db, goal: str, alike) -> dict | None:
    rows = db.execute("SELECT goal, checkpoint FROM tasks WHERE finished IS NOT NULL "
                      "AND status IN ('done','partial') ORDER BY id DESC LIMIT 200").fetchall()
    known = []
    for old, saved in rows:
        try:
            data = json.loads(saved or "{}")
            spent, secs = data["spent"], data["secs"]
        except (ValueError, KeyError, TypeError):
            continue
        if spent and secs:
            known.append((old, spent, secs))
    like = [one for one in known if alike(goal, one[0])]
    used = like if len(like) >= FEWEST_ALIKE else known[:LEARN_FROM]
    if len(used) < FEWEST_ALIKE + (used is not like):
        return None
    return {"dollars": round(median(one[1] for one in used), 3), "secs": round(median(one[2] for one in used)),
            "jobs": len(used), "alike": used is like}


def price_question(guess: dict, goal: str) -> str:
    cents = round(guess["dollars"] * 100)
    money = f"about {cents} cents" if cents < 100 else f"about ${guess['dollars']:.2f}"
    minutes = max(1, round(guess["secs"] / 60))
    return (f"“{goal.splitlines()[0][:80]}” will probably cost {money} and take {minutes} "
            f"{'minute' if minutes == 1 else 'minutes'}. Start it?")
