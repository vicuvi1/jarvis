"""One request followed step by step, for the window.

The voice engine keeps a Work for what it is doing now, the tasks plugin one for its background
job. Whoever changes it sends snapshot() to the window, which draws the whole list from it.
"""
import itertools
import re
import time
from dataclasses import dataclass

# Every job and work status, the one list (ui/web/activity.js TASK_STATUS mirrors it; a test
# compares). waiting: blocked on a resource, a time or another job. needs_you: an approval or a
# question is open. paused: the user paused a background job; it goes on when they say so. verifying: the worker finished and our code checks the deliverables.
# done: every deliverable has a verified receipt. partial: some do. uncertain: an action's
# outcome is unknown and our code could not find out.
STATUSES = ("queued", "working", "waiting", "needs_you", "paused", "verifying", "done",
            "partial", "failed", "cancelled", "uncertain")
ACTIVE = {"queued", "working", "waiting", "needs_you", "paused", "verifying"}
ANNOUNCEMENTS = {"done": "Background task done.", "partial": "Some steps need attention.",
                 "failed": "Task failed.", "cancelled": "Task cancelled.",
                 "uncertain": "I'm not sure everything went through."}


@dataclass(frozen=True)
class Outcome:
    """How a background job ended: one of STATUSES and its result text."""
    status: str
    result: str

    @property
    def announcement(self):
        return ANNOUNCEMENTS.get(self.status, "Background task finished.")


STEP_NAMES = {
    "computer__double_click": "Double-click",
    "computer__key": "Press keys",
    "computer__left_click": "Click",
    "computer__left_click_drag": "Drag",
    "computer__right_click": "Right-click",
    "computer__screenshot": "Look at the screen",
    "computer__scroll": "Scroll",
    "computer__type": "Type",
    "computer__zoom": "Look closer",
    "tasks__use_computer": "Ask to use your mouse and keyboard",
    "briefing__today": "Gather your day",
    "calls__plan": "Plan a call",
    "calls__place": "Place the call",
    "calls__hang_up": "Hang up the call",
    "calls__tell": "Tell the call",
    "calls__transfer": "Transfer the call",
    "hidden_browser__click": "Click on the page",
    "hidden_browser__download": "Download a file",
    "hidden_browser__look": "Look at the page",
    "hidden_browser__open": "Open a web page",
    "hidden_browser__press_final": "Press the final button",
    "hidden_browser__read": "Read the page",
    "hidden_browser__type": "Fill in a field",
    "documents__make_chart": "Make a chart",
    "documents__make_drawing": "Make a drawing",
    "documents__make_excel": "Make a spreadsheet",
    "documents__make_pdf": "Make a PDF",
    "documents__make_slides": "Make slides",
    "documents__make_word": "Make a Word document",
    "documents__read_lines": "Read the file",
    "documents__suggest_change": "Suggest a change",
    "files__find": "Find files",
    "files__open": "Open a file",
    "files__read": "Read a file",
    "files__search_text": "Search inside your files",
    "google__calendar_add_event": "Add to your calendar",
    "google__calendar_events": "Check your calendar",
    "google__calendar_today": "Check today's calendar",
    "google__gmail_read": "Read an email",
    "google__gmail_search": "Search your email",
    "google__gmail_send": "Send an email",
    "memory__remember": "Remember this",
    "memory__search_conversations": "Look through old conversations",
    "memory__search_memories": "Check what I know about you",
    "notes__add_note": "Write a note",
    "notes__list_notes": "Read your notes",
    "system__close_app": "Close an app",
    "system__open_app": "Open an app",
    "system__open_website": "Open a website",
    "system__set_volume": "Set the volume",
    "media__play_song": "Play a song",
    "memory__update": "Correct what I know about you",
    "mistakes__learn": "Remember this for next time",
    "protocols__save": "Save a protocol",
    "protocols__schedule": "Plan a protocol",
    "routines__schedule": "Plan this",
    "screen__look": "Look at your screen",
    "tasks__guide": "Show you how",
    "tasks__on_screen": "Use your mouse and keyboard",
    "tasks__start": "Start a job in the background",
    "timers__set_alarm": "Set an alarm",
    "timers__set_reminder": "Set a reminder",
    "timers__set_timer": "Set a timer",
    "todo__add": "Add to your to-do list",
    "todo__delete": "Delete a task",
    "todo__finish": "Tick off a task",
    "todo__list": "Check your to-do list",
    "weather__forecast": "Check the weather",
    "web__search": "Search the web",
    "windows__arrange": "Arrange your windows",
}
DETAIL_CHARS = 140
numbers = itertools.count(1)


def step_title(tool: str) -> str:
    """What a tool does in plain words; tools without an entry show their own name."""
    return STEP_NAMES.get(tool) or tool.split("__")[-1].replace("_", " ").capitalize()


def step_detail(args: dict) -> str:
    text = ", ".join(str(value) for value in args.values() if isinstance(value, str | int | float))
    return text if len(text) <= DETAIL_CHARS else text[:DETAIL_CHARS].rstrip() + "…"


# A tool whose name says it only reads ("calendar_list", "gmail_search"). Any other one may write
# (a draft, a note): after it fails the window never offers to ask again, as it may have run.
READS = re.compile(r"(?:^|_)(?:get|list|search|read|today|forecast|events|last|now|playing|"
                   r"result|missed|commitments|status|find|show)(?:_|$)")


def only_reads(name: str) -> bool:
    return bool(READS.search(name.partition("__")[2]))


class Work:
    """One request and its steps.
    status: one of STATUSES (working, needs_you while it waits for the user's yes...).
    A step's status: running, asking, ok, error, stopped (did not run) or unknown (was running
    when the user interrupted: it may have finished). A failed step can carry its failure code
    (reason); asked: the step waited for the user's yes (the window never offers to repeat it);
    writes: the tool may change something (see only_reads).
    counts: numbers the window shows on a background card (cards, sources, step, steps).
    plan: the background worker's own checklist, as {"text", "done"}."""

    def __init__(self, kind: str, goal: str):
        """kind: "now" (the conversation) or "background" (the tasks plugin)."""
        self.id = next(numbers)
        self.kind = kind
        self.goal = goal
        self.status = "working"
        self.steps: list[dict] = []
        self.result = ""
        self.started = time.time()
        self.secs = 0.0
        self.counts: dict[str, int] = {}
        self.plan: list[dict] = []

    def add_step(self, call_id: str, tool: str, args: dict):
        self.steps.append({"id": call_id, "title": step_title(tool), "detail": step_detail(args),
                           "status": "running", "started": time.time(), "secs": None,
                           "tool": tool, "writes": not only_reads(tool)})

    def add_thought(self, text: str):
        """What the worker said between two steps, shown between them in the window."""
        self.steps.append({"id": f"thought-{len(self.steps)}", "title": text, "detail": "", "status": "thought",
                           "started": time.time(), "secs": None})

    def end_step(self, call_id: str, status: str, problem: str = "", *,
                 sources: list[dict] | None = None, reason: str = ""):
        """reason: the failure code (core/failures.py) of a failed step, for the window."""
        for step in self.steps:
            if step["id"] == call_id and step["status"] == "running":
                step |= {"status": status, "secs": time.time() - step["started"]}
                step["detail"] = problem or step["detail"]
                if reason:
                    step["reason"] = reason
                if sources:
                    step["sources"] = sources
                if status == "asking":
                    self.status = "needs_you"

    def answered(self, yes: bool):
        """The user answered the question a step was waiting for."""
        for step in self.steps:
            if step["status"] == "asking":
                step |= {"status": "running" if yes else "stopped", "started": time.time(),
                         "asked": True}
        self.status = "working"

    def end_running_step(self, status: str, problem: str = ""):
        for step in self.steps:
            if step["status"] == "running":
                self.end_step(step["id"], status, problem)

    def finish(self, status: str, result: str = ""):
        for step in self.steps:
            if step["status"] in ("running", "asking"):
                step["status"] = "stopped"
        self.status = status
        self.result = result
        self.secs = time.time() - self.started

    @property
    def open(self) -> bool:
        return self.status in ACTIVE

    def snapshot(self) -> dict:
        return {"id": self.id, "kind": self.kind, "goal": self.goal, "status": self.status,
                "steps": [dict(step) for step in self.steps], "result": self.result,
                "started": self.started, "secs": self.secs, "counts": dict(self.counts),
                "plan": [dict(item) for item in self.plan]}
