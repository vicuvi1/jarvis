"""Spoken progress of a background job: "Still on the hotels in Cluj: comparing prices, 3 sources
so far." At most one line every SPOKEN_EVERY_SECS, whatever the number of jobs, only once a job has run
QUIET_FIRST_SECS, and only while Jarvis is idle (nobody talking, Jarvis not speaking or thinking).
"""
import time

SPOKEN_EVERY_SECS = 60
QUIET_FIRST_SECS = 20
GOAL_WORDS = 7


def progress_line(job: dict) -> str:
    """What to say about a job from its work snapshot (core/work.py)."""
    words = job["goal"].strip().splitlines()[0].rstrip(".").split()
    topic = " ".join(words[:GOAL_WORDS])
    line = f"Still on {topic[:1].lower()}{topic[1:]}"
    step = next((item["text"] for item in job.get("plan", []) if not item.get("done")), "")
    if step:
        line += f": {step[:1].lower()}{step[1:].rstrip('.')}"
    sources = job.get("counts", {}).get("sources", 0)
    if sources:
        line += f", {sources} source{'s' if sources != 1 else ''} so far"
    return line + "."


class Narrator:
    """Decides when a job's progress is said out loud."""

    def __init__(self, clock=time.time):
        self.clock = clock
        self.said_at: dict[str, float] = {}
        self.last_line = float("-inf")
        self.voice = "idle"

    def line(self, job: dict) -> str | None:
        """The line to say now for this job, or None to stay quiet."""
        now = self.clock()
        if job["status"] != "working" or self.voice != "idle":
            return None
        if now - job["started"] < QUIET_FIRST_SECS:
            return None
        if now - self.said_at.get(job["id"], job["started"]) < SPOKEN_EVERY_SECS:
            return None
        if now - self.last_line < SPOKEN_EVERY_SECS:
            return None
        self.said_at[job["id"]] = self.last_line = now
        return progress_line(job)
