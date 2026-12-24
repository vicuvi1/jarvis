"""What Jarvis says about jobs that ended, and how it answers "how's the hotel one going?".

A result never talks over the user: it waits until nobody is speaking. Jobs that end around the
same time are told together, in one announcement."""
import asyncio

from core.alerts import Alert
from plugins.tasks.narration import GOAL_WORDS

TALKING = ("listening", "thinking", "speaking")
GATHER_SECS = 2        # with other jobs still running, wait this long for one that ends too
QUIET_SECS = 1.5       # the conversation must have been quiet this long
LONGEST_WAIT_SECS = 120
LOOK_EVERY_SECS = 0.25
NUMBERS = ("no", "one", "two", "three", "four", "five", "six")


def topic(goal: str) -> str:
    """The first words of a job's goal: "Find a cheap hotel in Cluj"."""
    words = goal.strip().splitlines()[0].rstrip(".").split() if goal.strip() else ["the job"]
    return " ".join(words[:GOAL_WORDS])


def number(count: int) -> str:
    return NUMBERS[count] if count < len(NUMBERS) else str(count)


def together(news: list[dict]) -> Alert:
    """One announcement for one or more ended jobs. news: goal, text (alone), short (among
    others) and category of each."""
    if len(news) == 1:
        return Alert(news[0]["text"], news[0]["category"])
    lines = " ".join(f"{topic(item['goal'])}: {item['short']}" for item in news)
    failed = all(item["category"] == "error" for item in news)
    return Alert(f"{number(len(news)).capitalize()} jobs are finished. {lines}",
                 "error" if failed else "job_done")


def status_line(job: dict) -> str:
    """How one job is going, in a sentence. job: a row of the plugin's overview()."""
    name, status = topic(job["goal"]), job["status"]
    if status == "queued":
        return f"{name}: that one is waiting for its turn."
    if status == "needs_you":
        return f"{name}: I need your yes before I can go on."
    if status == "paused":
        return f"{name}: you paused it."
    if status == "waiting":
        return f"{name}: I'm waiting for something another job is using."
    if status in ("working", "verifying"):
        line = f"{name}: still on it"
        if job.get("step"):
            line += f", now {job['step'][:1].lower()}{job['step'][1:]}"
        if job.get("total"):
            line += f", {job['done']} of {job['total']} steps done"
        return line + "."
    spoken = job["result"].split("\n")[0].strip()
    if status == "done":
        return f"{name}: done. {spoken}".strip()
    return f"{name}: that one needs a look. {spoken}".strip()


class News:
    """Holds what ended until it is a good moment to say it."""

    def __init__(self, say, voice, others_running):
        """say: async, speaks an Alert. voice: the engine's status now. others_running: whether
        another job may end any moment."""
        self.say, self.voice, self.others_running = say, voice, others_running
        self.waiting: list[dict] = []
        self.teller: asyncio.Task | None = None

    async def add(self, item: dict):
        self.waiting.append(item)
        if self.teller and not self.teller.done():
            return
        if self.voice() not in TALKING and not self.others_running():
            await self.tell()
        else:
            self.teller = asyncio.create_task(self.tell_when_quiet())

    async def tell(self):
        news, self.waiting = self.waiting, []
        if news:
            await self.say(together(news))

    async def tell_when_quiet(self):
        waited = quiet = 0.0
        while waited < LONGEST_WAIT_SECS and (quiet < QUIET_SECS or waited < GATHER_SECS):
            await asyncio.sleep(LOOK_EVERY_SECS)
            waited += LOOK_EVERY_SECS
            quiet = 0.0 if self.voice() in TALKING else quiet + LOOK_EVERY_SECS
        await self.tell()

    def close(self):
        if self.teller:
            self.teller.cancel()
