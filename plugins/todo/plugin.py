"""The user's to-do list in Todoist, through its official API (https://developer.todoist.com).

Adding and ticking off run at once, because "undo that" reverses them. Deleting can't be
undone, so it asks for a yes.
"""
import re
from datetime import date
from difflib import SequenceMatcher

import aiohttp

from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult
from core.receipts import receipt

API = "https://api.todoist.com/api/v1"
TIMEOUT = aiohttp.ClientTimeout(total=10)
NOT_CONNECTED = "Todoist isn't connected yet. Click Connect on the start page, it takes a minute."
TOKEN_REJECTED = "Todoist didn't accept its token. Paste a new one in the settings."
NO_ANSWER = "I can't reach Todoist right now."
DUE_NOW = "today | overdue"
PAGE = 200
SPOKEN_TASKS = 6
SAME_TASK = 0.75
LIST = r"(?:to-?do(?:'s|s| list)?|to do(?: list)?|task list|tasks|todoist)"
TASK_ID = {"type": "object", "properties": {"id": {"type": "string"}, "name": {"type": "string"}},
           "required": ["id", "name"]}


class TodoistError(Exception):
    """Something to tell the user. Never holds the token."""


# "I did it", "add that to my list": only Claude knows what is meant.
POINTING = re.compile(r"(?:all (?:of )?)?(?:it|that|this|them|these|those)(?: one)?|all|everything",
                      re.IGNORECASE)


def day_of(task: dict) -> str:
    """ "2026-12-12" from the due date, with or without a time; "" when it has none."""
    return ((task.get("due") or {}).get("date") or "")[:10]


def in_order(tasks: list[dict]) -> list[dict]:
    """Due first comes first, then the most urgent (Todoist: 4 is urgent, 1 is normal)."""
    return sorted(tasks, key=lambda task: (day_of(task) or "9999", -task.get("priority", 1)))


def task_line(task: dict) -> str:
    due = (task.get("due") or {}).get("date")
    return f"[id {task['id']}] {task['content']}" + (f" (due {due.replace('T', ' ')})" if due else "")


def spoken(tasks: list[dict]) -> str:
    """ "You have 3 things to do: call the bank, water the plants, and buy milk." """
    names = [task["content"].rstrip(".") for task in in_order(tasks)[:SPOKEN_TASKS]]
    more = len(tasks) - len(names)
    count = "one thing" if len(tasks) == 1 else f"{len(tasks)} things"
    listed = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
    return f"You have {count} to do: {listed}." + (f" And {more} more." if more else "")


def same_task(words: str, tasks: list[dict]) -> dict | None:
    """The one task the words name ("the report" finds "Finish the report"), or None when no
    task or more than one fits."""
    words = words.lower().removeprefix("the ").removeprefix("my ")
    if POINTING.fullmatch(words):
        return None
    found = [task for task in tasks if re.search(rf"(?<!\w){re.escape(words)}(?!\w)", task["content"].lower())
             or SequenceMatcher(None, words, task["content"].lower()).ratio() >= SAME_TASK]
    return found[0] if len(found) == 1 else None


class TodoPlugin(BasePlugin):
    """Lists, adds, ticks off and deletes tasks in the user's Todoist."""

    def not_ready(self) -> str | None:
        return None if self.ctx.settings.get("token") else NOT_CONNECTED

    async def call(self, method: str, path: str, **options):
        """One request to Todoist. Raises TodoistError with a sentence for the user."""
        if self.not_ready():
            raise TodoistError(NOT_CONNECTED)
        headers = {"Authorization": f"Bearer {self.ctx.settings.get('token')}"}
        try:
            async with (
                aiohttp.ClientSession(timeout=TIMEOUT, headers=headers) as session,
                session.request(method, f"{API}/{path}", **options) as response,
            ):
                if response.status in (401, 403):
                    raise TodoistError(TOKEN_REJECTED)
                if response.status >= 400:
                    raise TodoistError(NO_ANSWER)
                return await response.json() if response.status != 204 else None
        except (aiohttp.ClientError, TimeoutError) as error:
            raise TodoistError(NO_ANSWER) from error

    async def tasks(self, due_now: bool = False) -> list[dict]:
        path, params = ("tasks/filter", {"query": DUE_NOW}) if due_now else ("tasks", {})
        found, cursor = [], None
        while True:
            page = await self.call("GET", path, params={
                **params, "limit": str(PAGE), **({"cursor": cursor} if cursor else {})})
            found += page["results"]
            cursor = page.get("next_cursor")
            if not cursor:
                return in_order(found)

    async def add(self, text: str) -> dict:
        """Todoist reads the date out of the sentence: "call the bank tomorrow at 9"."""
        task = await self.call("POST", "tasks/quick", json={"text": text})
        await self.ctx.bus.publish("undoable", {
            "what": "the task is deleted", "tool": "todo__delete",
            "args": {"id": task["id"], "name": task["content"]}})
        return task

    async def finish(self, task_id: str, name: str):
        await self.call("POST", f"tasks/{task_id}/close")
        await self.ctx.bus.publish("undoable", {
            "what": f"{name} is back on your list", "tool": "todo__reopen",
            "args": {"id": task_id, "name": name}})

    def intents(self) -> list[Intent]:
        return [
            Intent(patterns=[rf"what(?:'s| is| are)(?: on| in)? my {LIST}",
                             rf"(?:read|show|list|check)(?: me)? my {LIST}",
                             r"what do i (?:have|need) to do",
                             (r"how many (?:tasks?|to-?dos?|things) (?:do i have|have i got|are (?:there|left|open))"
                              r"(?: left| open| to do| on my list)*")],
                   handler=self.list_intent, examples=["What's on my to-do list?", "How many tasks do I have?"]),
            Intent(patterns=[(r"what(?:'s| is| are| do i have)(?: on)?(?: my)? "
                             rf"{LIST} (?:for )?today"), r"what do i (?:have|need) to do today"],
                   handler=self.today_intent, examples=["What do I have to do today?"]),
            Intent(patterns=[rf"(?:add|put) (?P<task>.+) (?:to|on) my {LIST}",
                             r"(?:add a |new )(?:task|to-?do)[:,]? (?P<task>.+)"],
                   handler=self.add_intent,
                   examples=["Add call the bank tomorrow to my to-do list"]),
            Intent(patterns=[(r"(?:i (?:finished|did|completed)|i'm done with|tick off|"
                             r"check off) (?P<task>.+)"),
                             r"mark (?P<task>.+) (?:as )?(?:done|finished|complete)"],
                   handler=self.finish_intent, examples=["I finished the report"]),
        ]

    async def list_intent(self, match: IntentMatch) -> str:
        return await self.say_tasks(due_now=False)

    async def today_intent(self, match: IntentMatch) -> str:
        return await self.say_tasks(due_now=True)

    async def say_tasks(self, due_now: bool) -> str:
        try:
            tasks = await self.tasks(due_now)
        except TodoistError as error:
            return str(error)
        if not tasks:
            return "Nothing for today." if due_now else "Your to-do list is empty."
        return spoken(tasks)

    async def add_intent(self, match: IntentMatch) -> str | None:
        if POINTING.fullmatch(match.groups["task"]):
            return None
        try:
            return f"Added: {(await self.add(match.groups['task']))['content']}."
        except TodoistError as error:
            return str(error)

    async def finish_intent(self, match: IntentMatch) -> str | None:
        """ "I finished my dinner" is no task: None lets Claude answer. The same when the list
        can't be read: "I'm done with Obsidian" may not be about a task at all."""
        if self.not_ready():
            return None
        try:
            task = same_task(match.groups["task"], await self.tasks())
        except TodoistError:
            return None
        if not task:
            return None
        try:
            await self.finish(task["id"], task["content"])
        except TodoistError as error:
            return str(error)
        return f"Nice. {task['content']} is done."

    def tools(self) -> list[Tool]:
        return [
            Tool(name="list",
                 description="The user's Todoist to-do list, soonest first. today true: only what "
                             "is due today or overdue. Never say the ids out loud.",
                 input_schema={"type": "object",
                               "properties": {"today": {"type": "boolean", "default": False}}},
                 handler=self.list_tool),
            Tool(name="add",
                 description="Add a task to the user's Todoist. Put the date and time in the "
                             "sentence, in English: 'Call the bank tomorrow at 9'. For something "
                             "to do; use timers for a spoken reminder and notes for a thought.",
                 input_schema={"type": "object", "properties": {"task": {"type": "string"}},
                               "required": ["task"]},
                 handler=self.add_tool),
            Tool(name="finish", description="Tick off a task, by the id from todo__list.",
                 input_schema=TASK_ID, handler=self.finish_tool),
            Tool(name="reopen", description="Put a ticked off task back on the list.",
                 input_schema=TASK_ID, handler=self.reopen_tool),
            Tool(name="delete",
                 description="Delete a task, by its id. To mark it as done use todo__finish.",
                 input_schema=TASK_ID, handler=self.delete_tool, risk="confirm", target=self.task_target,
                 confirm_prompt="Delete {verified_target}?"),
        ]

    async def list_tool(self, args: dict) -> ToolResult:
        try:
            tasks = await self.tasks(args.get("today", False))
        except TodoistError as error:
            return ToolResult(str(error), is_error=True)
        lines = [f"Today is {date.today().isoformat()}.", *map(task_line, tasks)]
        return ToolResult("\n".join(lines) if tasks else "No tasks.", untrusted=True)

    async def add_tool(self, args: dict) -> ToolResult:
        try:
            task = await self.add(args["task"])
        except TodoistError as error:
            return ToolResult(str(error), is_error=True)
        try:
            stored = await self.call("GET", f"tasks/{task['id']}")
        except TodoistError:
            stored = None  # it is added; only the look back failed
        ok = bool(stored) and stored.get("content") == task["content"]
        proof = receipt("todo_added", task["id"], task["content"], ok)
        return ToolResult(f"Added: {task_line(task)}", untrusted=True, receipt=proof)

    async def finish_tool(self, args: dict) -> ToolResult:
        return await self.change(self.finish(args["id"], args["name"]), "Done.")

    async def reopen_tool(self, args: dict) -> ToolResult:
        return await self.change(self.call("POST", f"tasks/{args['id']}/reopen"), "Back on the list.")

    async def task_target(self, args: dict) -> str:
        task_id = args["id"]
        if not isinstance(task_id, str) or not task_id.isalnum():
            return ""
        task = await self.call("GET", f"tasks/{task_id}")
        if task["id"] != task_id:
            return ""
        return f"task {task['content']} (ID {task_id})"

    async def delete_tool(self, args: dict) -> ToolResult:
        return await self.change(self.call("DELETE", f"tasks/{args['id']}"), "Deleted.")

    async def change(self, work, done: str) -> ToolResult:
        try:
            await work
        except TodoistError as error:
            return ToolResult(str(error), is_error=True)
        return ToolResult(done)
