"""Focus sessions: quiet time for a set length, then Jarvis tells what it held back.

Starting one turns the watchers' do not disturb on for the same time and (if the setting is
on) presses play. The end time is kept in the plugin's own SQLite file, so a session survives
a restart. The plugin checks the end itself instead of setting a timer in the timers plugin:
cancelling a timer needs a spoken yes, so "stop focusing" could not remove it and the timer
would still ring later. Only instant intents, no Claude needed.
"""
import asyncio
import time
from datetime import datetime

from core.numbers import spoken_number
from core.plugin import BasePlugin, Intent, IntentMatch

CHECK_EVERY_SECS = 1
UNIT_MINUTES = {"minute": 1, "hour": 60}
MAX_MINUTES = 12 * 60
LENGTH = r"(?: for (?P<count>.+?) (?P<unit>minute|hour)s?)?"
NOTHING_MISSED = "Nothing was missed."


def minutes_text(minutes: int) -> str:
    """90 -> "1 hour 30 minutes"."""
    hours, minutes = divmod(minutes, 60)
    parts = [f"{count} {name}{'s' if count != 1 else ''}"
             for count, name in ((hours, "hour"), (minutes, "minute")) if count]
    return " ".join(parts) or "less than a minute"


class FocusPlugin(BasePlugin):
    """One focus session at a time: do not disturb on, optional music, a spoken end."""

    async def setup(self):
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS session (until REAL)")
        self.task = asyncio.create_task(self.watch())

    async def teardown(self):
        self.task.cancel()

    def until(self) -> float | None:
        row = self.ctx.store.execute("SELECT until FROM session").fetchone()
        return row[0] if row else None

    async def watch(self):
        while True:
            await asyncio.sleep(CHECK_EVERY_SECS)
            try:
                await self.end_if_due(time.time())
            except Exception:
                self.ctx.log.exception("Focus check failed")

    async def end_if_due(self, now: float):
        until = self.until()
        if until is None or now < until:
            return
        self.ctx.store.execute("DELETE FROM session")
        await self.ctx.bus.publish("announce", "Focus time is over." + await self.held_back())

    async def held_back(self) -> str:
        """What the watchers kept during the session, as a sentence to add, or ""."""
        missed = await self.ctx.run_tool("watchers__missed", {})
        if missed.is_error or missed.content == NOTHING_MISSED:
            return " Nothing came in meanwhile."
        return " While you focused: " + " ".join(missed.content.splitlines())

    def intents(self) -> list[Intent]:
        return [
            Intent(
                patterns=[rf"(?:start )?(?:a )?focus(?: session| mode)?{LENGTH}",
                          rf"(?:start focusing|let me focus|i (?:want|need) to focus){LENGTH}"],
                handler=self.start_intent,
                examples=["Focus for 45 minutes", "Start a focus session"],
            ),
            Intent(
                patterns=[r"stop focusing",
                          r"(?:stop|end|cancel) (?:the |my )?focus(?: session| mode)?",
                          r"focus(?: mode)? off"],
                handler=self.stop_intent,
                examples=["Stop focusing"],
            ),
            Intent(
                patterns=[(r"how (?:long|much time) is left (?:on|in|of) (?:my |the )?focus"
                           r"(?: session| time)?")],
                handler=self.left_intent,
                examples=["How long is left on my focus?"],
            ),
        ]

    async def start_intent(self, match: IntentMatch) -> str | None:
        until = self.until()
        if until is not None:
            return (f"You're already focusing until {datetime.fromtimestamp(until):%H:%M}. "
                    "Say stop focusing to end it.")
        minutes = self.ctx.settings.get("minutes")
        if match.groups.get("count"):
            number = spoken_number(match.groups["count"])
            if not number:
                return None
            minutes = number * UNIT_MINUTES[match.groups["unit"]]
        if minutes > MAX_MINUTES:
            return f"That's too long. Focus sessions go up to {MAX_MINUTES // 60} hours."
        end = time.time() + minutes * 60
        self.ctx.store.execute("INSERT INTO session VALUES (?)", (end,))
        quiet = await self.ctx.run_tool("watchers__do_not_disturb",
                                        {"on": True, "minutes": minutes})
        if self.ctx.settings.get("music"):
            await self.ctx.run_tool("media__control", {"action": "play"})
        reply = f"Focus on for {minutes_text(minutes)}, until {datetime.fromtimestamp(end):%H:%M}."
        if quiet.is_error:
            return reply + " I couldn't turn do not disturb on, so I may still speak up."
        return reply + " I'll hold everything else back."

    async def stop_intent(self, match: IntentMatch) -> str:
        if self.until() is None:
            return "You're not in a focus session."
        self.ctx.store.execute("DELETE FROM session")
        await self.ctx.run_tool("watchers__do_not_disturb", {"on": False})
        return "Focus ended." + await self.held_back()

    async def left_intent(self, match: IntentMatch) -> str:
        until = self.until()
        if until is None:
            return "You're not in a focus session."
        left = max(0, round((until - time.time()) / 60))
        return f"{minutes_text(left)} left, until {datetime.fromtimestamp(until):%H:%M}.".capitalize()
