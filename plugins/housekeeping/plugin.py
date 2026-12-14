"""Backups, trimming and the health report (core/backup.py, core/health.py).

Every 10 minutes, while the user has been away from the PC for 5 minutes: trim old rows once a
day, back up once a day, VACUUM once a week. "How is Jarvis doing?" gives the health report;
"back up now" makes a backup at once.
"""
import asyncio
import time
from pathlib import Path

from core.backup import Housekeeping, folder_of
from core.health import markdown, report
from core.idle import seconds_since_input
from core.loops import keep_running, spawn
from core.paths import LOG_DIR
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult

EVERY_SECS = 600


class Marks:
    """When trimming and VACUUM last ran, in the plugin's own database."""

    def __init__(self, store):
        self.store = store
        store.execute("CREATE TABLE IF NOT EXISTS marks (key TEXT PRIMARY KEY, value REAL)")

    def get(self, key: str):
        row = self.store.execute("SELECT value FROM marks WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def set(self, key: str, value: float):
        self.store.execute("INSERT INTO marks VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                           (key, value))


class HousekeepingPlugin(BasePlugin):
    """Runs Housekeeping in a loop and answers for the health report."""

    async def setup(self):
        self.keeper = Housekeeping(self.ctx.main_db, self.ctx.settings, Path(self.ctx.plugin_store_dir),
                                   Marks(self.ctx.store), seconds_since_input)
        self.task = spawn(keep_running("housekeeping", self.keeper.step, EVERY_SECS), "housekeeping")

    async def teardown(self):
        self.task.cancel()

    def intents(self) -> list[Intent]:
        return [
            Intent([r"(make a |do a )?back ?up( jarvis)?( now)?( please)?"], self.backup_intent,
                   examples=["Back up now"]),
            Intent([r"how is jarvis (doing|running)\??", r"(jarvis'?s? )?health (report|check)( please)?"], self.health_intent,
                   examples=["How is Jarvis doing?"]),
        ]

    def tools(self) -> list[Tool]:
        return [
            Tool(name="health", description="How Jarvis itself is doing: loops, approvals, plugins, "
                 "speed, spending, disk, backups, log errors.",
                 input_schema={"type": "object", "properties": {}}, handler=self.health_tool),
            Tool(name="back_up", description="Back up Jarvis's databases now (local folder).",
                 input_schema={"type": "object", "properties": {}}, handler=self.backup_tool),
        ]

    def db_path(self) -> Path:
        return Path(self.ctx.main_db.execute("PRAGMA database_list").fetchone()[2] or "jarvis.db")

    def health(self) -> str:
        found = report(self.ctx.main_db, self.ctx.settings, db_path=self.db_path(),
                       plugin_dir=Path(self.ctx.plugin_store_dir), log_file=LOG_DIR / "jarvis.log",
                       approvals=self.ctx.open_approvals(), plugins=self.ctx.plugin_status(),
                       problems=[f"{name}: {problem}" for name, problem in self.ctx.plugin_problems()],
                       now=time.time())
        return markdown(found)

    async def health_intent(self, match: IntentMatch) -> str:
        return await asyncio.to_thread(self.health)

    async def health_tool(self, args: dict) -> ToolResult:
        return ToolResult(await asyncio.to_thread(self.health))

    async def back_up(self) -> str:
        made = await asyncio.to_thread(self.keeper.back_up)
        return f"Backed up to {made.name} in {folder_of(self.ctx.settings)}."

    async def backup_intent(self, match: IntentMatch) -> str:
        try:
            return await self.back_up()
        except OSError as error:
            return f"The backup failed: {error}"

    async def backup_tool(self, args: dict) -> ToolResult:
        try:
            return ToolResult(await self.back_up())
        except OSError as error:
            return ToolResult(f"The backup failed: {error}", is_error=True)
