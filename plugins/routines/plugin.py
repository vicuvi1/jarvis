"""Routines: a name the user says ("work mode") runs a saved list of other plugins' tools."""
import json
import re

from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult

MAX_STEPS = 10
NEVER_MATCHES = r"(?!)"
STEPS_SCHEMA = {
    "type": "array",
    "minItems": 1,
    "maxItems": MAX_STEPS,
    "items": {
        "type": "object",
        "properties": {
            "tool": {"type": "string", "description": "Full tool name, e.g. system__set_volume"},
            "args": {"type": "object", "description": "That tool's arguments"},
        },
        "required": ["tool"],
    },
}
NAME_SCHEMA = {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}


def clean_name(name: str) -> str:
    """ "The Work Mode routine." -> "work mode": how names are stored and compared."""
    name = re.sub(r"[^\w\s']", "", name.lower()).strip()
    name = re.sub(r"^(?:the|my) ", "", name)
    return re.sub(r" routine$", "", name).strip()


def step_label(tool: str) -> str:
    """ "system__open_app" -> "open app", for the spoken reply."""
    return tool.split("__", 1)[-1].replace("_", " ")


class RoutinesPlugin(BasePlugin):
    """Saves routines and runs them, by name without Claude or as a tool for Claude."""

    async def setup(self):
        self.ctx.store.execute(
            "CREATE TABLE IF NOT EXISTS routines (name TEXT PRIMARY KEY, steps TEXT)"
        )
        self.by_name = Intent(patterns=[self.name_pattern()], handler=self.run_intent)

    def names(self) -> list[str]:
        rows = self.ctx.store.execute("SELECT name FROM routines ORDER BY name").fetchall()
        return [name for (name,) in rows]

    def steps(self, name: str) -> list[dict] | None:
        row = self.ctx.store.execute(
            "SELECT steps FROM routines WHERE name = ?", (clean_name(name),)
        ).fetchone()
        return json.loads(row[0]) if row else None

    def name_pattern(self) -> str:
        """Matches "work mode", "start work mode", "run the work mode routine"... for every
        saved name. With no routines it matches nothing."""
        names = "|".join(re.escape(name) for name in self.names())
        if not names:
            return NEVER_MATCHES
        return (rf"(?:(?:run|start|activate|do) )?(?:(?:the|my) )?(?P<name>{names})"
                r"(?: routine)?(?: please)?")

    def refresh_names(self):
        """The router matches the intent's compiled pattern, which holds the saved names:
        rebuild it after a routine is saved or deleted."""
        self.by_name.patterns = [self.name_pattern()]
        self.by_name.compiled = [re.compile(self.by_name.patterns[0], re.IGNORECASE)]

    def intents(self) -> list[Intent]:
        return [self.by_name]

    def tools(self) -> list[Tool]:
        return [
            Tool(name="save",
                 description="Save a routine: a short name the user will say (e.g. \"work "
                             "mode\") and the steps to run in order. Each step is one of your "
                             "other tools by its full name with its arguments, e.g. "
                             "{\"tool\": \"system__set_volume\", \"args\": {\"level\": 30}}. "
                             "Only tools that run without asking the user can be steps. "
                             "Saving under an existing name replaces that routine.",
                 input_schema={"type": "object",
                               "properties": {"name": {"type": "string"}, "steps": STEPS_SCHEMA},
                               "required": ["name", "steps"]},
                 handler=self.save_tool,
                 risk="confirm",
                 confirm_prompt="Save the routine {name}?"),
            Tool(name="run",
                 description="Run a saved routine by name. Use it when the user asks for one "
                             "in other words than its exact name.",
                 input_schema=NAME_SCHEMA,
                 handler=self.run_tool),
            Tool(name="list",
                 description="All saved routines with their steps.",
                 input_schema={"type": "object", "properties": {}},
                 handler=self.list_tool),
            Tool(name="delete",
                 description="Delete a saved routine by name.",
                 input_schema=NAME_SCHEMA,
                 handler=self.delete_tool,
                 risk="confirm",
                 confirm_prompt="Delete the routine {name}?"),
        ]

    def prompt_context(self) -> str:
        names = self.names()
        if not names:
            return ""
        return ("Routines the user saved: " + ", ".join(names) + ". Saying a name runs its "
                "steps at once, without you; the app then answers \"<Name>: done.\" in your "
                "place, so that reply means the steps really ran.")

    def problem_with(self, name: str, steps: list) -> str | None:
        """Why this routine can't be saved, or None when it is fine."""
        if not name:
            return "The routine needs a name."
        if not steps or len(steps) > MAX_STEPS:
            return f"A routine has 1 to {MAX_STEPS} steps."
        allowed = self.ctx.safe_tools()
        for step in steps:
            tool = step.get("tool", "") if isinstance(step, dict) else ""
            if tool.startswith("routines__"):
                return "A routine can't run or change routines."
            if tool not in allowed:
                return (f"{tool!r} can't be a step: it doesn't exist or it needs the user's "
                        "confirmation each time.")
        return None

    async def run(self, name: str) -> tuple[int, list[str]] | None:
        """Run every step in order. Returns how many worked and what failed
        ("open app: No Start menu app matches..."), or None if there is no such routine."""
        steps = self.steps(name)
        if steps is None:
            return None
        failed = []
        for step in steps:
            result = await self.ctx.run_tool(step["tool"], step.get("args") or {})
            if result.is_error:
                failed.append(f"{step_label(step['tool'])}: {result.content}")
        return len(steps) - len(failed), failed

    def overview(self) -> list[dict]:
        """Every routine with its steps in plain words, for the window."""
        rows = self.ctx.store.execute("SELECT name, steps FROM routines ORDER BY name").fetchall()
        return [{"name": name, "steps": [step_label(step["tool"]) for step in json.loads(steps)]}
                for name, steps in rows]

    async def run_intent(self, match: IntentMatch) -> str | None:
        return await self.run_and_tell(match.groups["name"])

    async def run_and_tell(self, name: str) -> str | None:
        """Run the routine and say how it went; None if there is no such routine."""
        name = clean_name(name)
        outcome = await self.run(name)
        if outcome is None:
            return None
        worked, failed = outcome
        title = name.capitalize()
        if not failed:
            return f"{title}: done."
        labels = ", ".join(line.split(":", 1)[0] for line in failed)
        return f"{title}: {worked} of {worked + len(failed)} steps worked. Failed: {labels}."

    async def save_tool(self, args: dict) -> ToolResult:
        name, steps = clean_name(args["name"]), args["steps"]
        problem = self.problem_with(name, steps)
        if problem:
            return ToolResult(problem, is_error=True)
        steps = [{"tool": step["tool"], "args": step.get("args") or {}} for step in steps]
        self.ctx.store.execute("INSERT OR REPLACE INTO routines (name, steps) VALUES (?, ?)",
                               (name, json.dumps(steps)))
        self.refresh_names()
        return ToolResult(f"Saved. It runs when the user says \"{name}\".")

    async def run_tool(self, args: dict) -> ToolResult:
        outcome = await self.run(args["name"])
        if outcome is None:
            return ToolResult(f"No routine is called {clean_name(args['name'])!r}. "
                              f"Saved: {', '.join(self.names()) or 'none'}.", is_error=True)
        worked, failed = outcome
        if failed:
            return ToolResult(f"{worked} steps worked. Failed:\n" + "\n".join(failed),
                              is_error=True, untrusted=True)
        return ToolResult(f"All {worked} steps ran.")

    async def list_tool(self, args: dict) -> ToolResult:
        rows = self.ctx.store.execute("SELECT name, steps FROM routines ORDER BY name").fetchall()
        lines = [f"{name}: {steps}" for name, steps in rows]
        return ToolResult("\n".join(lines) or "No routines saved.", untrusted=True)

    async def delete_tool(self, args: dict) -> ToolResult:
        count = self.ctx.store.execute(
            "DELETE FROM routines WHERE name = ?", (clean_name(args["name"]),)
        ).rowcount
        self.refresh_names()
        return ToolResult("Deleted." if count else "No routine has that name.", is_error=not count)
