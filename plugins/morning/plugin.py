"""Morning: wakes the user up and keeps a sleep log.

"Good night" notes the bedtime and puts the PC to sleep after 30 seconds (saying anything or
touching the mouse keeps it on). A Windows task with "wake the computer to run this task"
starts the PC again at the wake-up time. Jarvis then turns the screen on, shows the sunrise on
the big screen and rings, soft at first and louder every 20 seconds, until the user touches the
mouse or keyboard, presses "I'm up" or says something. "Snooze" gives 9 more minutes. Then: how
long they slept, and the morning briefing.

The sleep log needs no "good night": bedtime is the last time the user touched the PC before a
pause of 3 hours or more, and the wake-up is the alarm's "I'm up" or, without the alarm, the
first touch in the morning after that pause.
"""
import asyncio
import ctypes
import re
import subprocess
import sys
import time
from datetime import date, datetime, timedelta

from core.idle import seconds_since_input
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult

TASK_NAME = "Jarvis wake-up"
CHECK_EVERY_SECS = 20
ACTIVE_WITHIN_SECS = 60
NIGHT_PAUSE_SECS = 3 * 3600
MIN_NIGHT_SECS = 3600
MORNING_HOURS = range(3, 13)
RING_LATE_SECS = 3600
RING_SOUND = r"C:\Windows\Media\Alarm05.wav"
FIRST_VOLUME = 20
LOUDER_EVERY_SECS = 20
LOUDER_BY = 10
RING_MAX_SECS = 20 * 60
TOUCH_GRACE_SECS = 8
SNOOZE_MINUTES = 9
SLEEP_AFTER_SECS = 30
MIN_VOLUME_AFTER = 35
SNOOZE_WORDS = re.compile(r"\bsnooze\b|more minutes", re.IGNORECASE)
CLOCK = r"(?P<time>\d{1,2}(?:[:.]\d{2})?(?: ?[ap]\.? ?m\.?)?)"
ALARM = r"(?:the |my )?(?:morning alarm|wake[- ]?up(?: alarm| time)?|alarm in the morning)"
MORNING_ASK = ("Good morning! (Wake-up alarm, I just got up. {slept}Give my morning briefing in "
               "four short spoken sentences: weather, then today's to-dos and calendar.)")

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x1
ES_DISPLAY_REQUIRED = 0x2
MOUSEEVENTF_MOVE = 0x1


def parse_time(text: str) -> tuple[int, int] | None:
    """ "6", "6:30", "06.30", "6:30 am", "18:00" -> (hour, minute). Without am/pm it is the
    morning up to 12."""
    found = re.fullmatch(r"(\d{1,2})(?:[:.](\d{2}))?(?: ?([ap])\.? ?m\.?)?", text.strip().lower())
    if not found:
        return None
    hour, minute, half = int(found[1]), int(found[2] or 0), found[3]
    if hour > 23 or minute > 59 or (half and not 1 <= hour <= 12):
        return None
    if half:
        hour = hour % 12 + (12 if half == "p" else 0)
    return hour, minute


def rings_on(day: date, days: str) -> bool:
    return days != "weekdays" or day.weekday() < 5


def wake_moment(day: date, wake_time: str) -> datetime:
    hour, minute = parse_time(wake_time) or (6, 0)
    return datetime(day.year, day.month, day.day, hour, minute)


def next_wake(now: datetime, wake_time: str, days: str, skip: str = "") -> datetime:
    """The next time the alarm rings after now."""
    day = now.date()
    while True:
        moment = wake_moment(day, wake_time)
        if moment > now and rings_on(day, days) and day.isoformat() != skip:
            return moment
        day += timedelta(days=1)


def ring_due(now: datetime, wake_time: str, days: str, done: str, skip: str) -> bool:
    """Today's alarm time has come (at most an hour ago: a PC that was off doesn't ring at 9)
    and it hasn't rung today."""
    today = now.date()
    if today.isoformat() in (done, skip) or not rings_on(today, days):
        return False
    since = (now - wake_moment(today, wake_time)).total_seconds()
    return 0 <= since < RING_LATE_SECS


def say_length(seconds: float) -> str:
    """26100 -> "7 hours 15 minutes"."""
    minutes = round(seconds / 60)
    hours, minutes = divmod(minutes, 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if minutes or not hours:
        parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
    return " ".join(parts)


def play_sound(on: bool):
    if sys.platform != "win32":
        return
    import winsound

    if on:
        winsound.PlaySound(RING_SOUND, winsound.SND_FILENAME | winsound.SND_ASYNC
                           | winsound.SND_LOOP | winsound.SND_NODEFAULT)
    else:
        winsound.PlaySound(None, 0)


def keep_screen_on(on: bool):
    """After a wake by timer Windows goes back to sleep in 2 minutes and leaves the screen
    dark. This keeps both on until the user is up."""
    if sys.platform == "win32":
        flags = ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED if on else 0
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | flags)


def turn_screen_on():
    """A one-pixel mouse move there and back: the only thing that reliably lights a screen
    Windows left dark after a wake by timer."""
    if sys.platform == "win32":
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_MOVE, 1, 0, 0, 0)
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_MOVE, -1, 0, 0, 0)


def put_pc_to_sleep():
    if sys.platform == "win32":
        ctypes.windll.powrprof.SetSuspendState(False, False, False)


def powershell(script: str):
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                   capture_output=True, text=True, check=True, timeout=30,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def windows_wake_script(wake_time: str, days: str) -> str:
    """A Windows task that only wakes the PC (it runs an empty command)."""
    hour, minute = parse_time(wake_time) or (6, 0)
    at = f"{hour:02d}:{minute:02d}"
    trigger = (f"New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,"
               f"Friday -At {at}" if days == "weekdays" else f"New-ScheduledTaskTrigger -Daily -At {at}")
    return (f"$trigger = {trigger}; "
            "$settings = New-ScheduledTaskSettingsSet -WakeToRun -AllowStartIfOnBatteries "
            "-DontStopIfGoingOnBatteries; "
            "$action = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument '/c exit'; "
            f"Register-ScheduledTask -TaskName '{TASK_NAME}' -Trigger $trigger -Settings $settings "
            "-Action $action -Force | Out-Null")


class MorningPlugin(BasePlugin):
    """The wake-up alarm, "good night" and the sleep log."""

    async def setup(self):
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS nights (day TEXT PRIMARY KEY, bed REAL,"
                               " up REAL, alarm INTEGER)")
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT)")
        self.ringing: asyncio.Task | None = None
        self.ring_started = 0.0
        self.volume_before: int | None = None
        self.snoozed_until = 0.0
        self.going_to_sleep: asyncio.Task | None = None
        self.unsubscribe = [self.ctx.bus.subscribe("heard", self.on_heard),
                            self.ctx.bus.subscribe("snooze", self.on_snooze)]
        self.scheduling = asyncio.create_task(self.schedule_windows_wake())
        self.task = asyncio.create_task(self.watch())

    async def teardown(self):
        self.task.cancel()
        for unsubscribe in self.unsubscribe:
            unsubscribe()
        if self.going_to_sleep:
            self.going_to_sleep.cancel()
        if self.ringing:
            self.ringing.cancel()
            play_sound(False)
            keep_screen_on(False)

    async def on_settings_changed(self, key: str, value):
        if key in ("wake_up", "wake_time", "days"):
            await self.schedule_windows_wake()

    def get(self, key: str, default: str = "") -> str:
        row = self.ctx.store.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default

    def put(self, key: str, value):
        self.ctx.store.execute("INSERT OR REPLACE INTO state VALUES (?, ?)", (key, str(value)))

    async def schedule_windows_wake(self):
        settings = self.ctx.settings
        if settings.get("wake_up"):
            script = windows_wake_script(settings.get("wake_time"), settings.get("days"))
        else:
            script = f"Unregister-ScheduledTask -TaskName '{TASK_NAME}' -Confirm:$false -ErrorAction SilentlyContinue"
        try:
            await asyncio.to_thread(powershell, script)
        except (OSError, subprocess.SubprocessError) as error:
            self.ctx.log.warning(f"Couldn't set the Windows wake-up task: {error!r}")

    async def watch(self):
        while True:
            await asyncio.sleep(CHECK_EVERY_SECS)
            await self.check(datetime.now())

    async def check(self, now: datetime):
        """Every 20 seconds: time to ring (or ring again after a snooze)? Otherwise note when
        the user was last at the PC, and log a night when they come back in the morning."""
        if self.ringing:
            return
        settings = self.ctx.settings
        stamp = now.timestamp()
        if self.snoozed_until and stamp >= self.snoozed_until:
            self.snoozed_until = 0.0
            self.start_ringing()
            return
        if settings.get("wake_up") and ring_due(now, settings.get("wake_time"), settings.get("days"),
                                                self.get("rang"), self.get("skip")):
            self.put("rang", now.date().isoformat())
            self.start_ringing()
            return
        if self.snoozed_until or seconds_since_input() >= ACTIVE_WITHIN_SECS:
            return
        last = float(self.get("last_active", "0"))
        if (last and stamp - last >= NIGHT_PAUSE_SECS and now.hour in MORNING_HOURS
                and not self.night(now.date())):
            self.log_night(last, stamp - seconds_since_input(), alarm=False)
        self.put("last_active", stamp)

    def start_ringing(self):
        self.ringing = asyncio.create_task(self.ring())

    async def ring(self):
        """Screen on, sunrise, and a sound that gets louder until the user is up."""
        self.ring_started = time.time()
        keep_screen_on(True)
        turn_screen_on()
        if self.volume_before is None:
            self.volume_before = await self.volume()
        await self.ctx.bus.publish("stage", True)
        await self.ctx.bus.publish("wakeup", {"ringing": True, "time": f"{datetime.now():%H:%M}"})
        level = FIRST_VOLUME
        play_sound(True)
        try:
            while time.time() - self.ring_started < RING_MAX_SECS:
                await self.volume(min(level, self.ctx.settings.get("loudest")))
                level += LOUDER_BY
                for _ in range(LOUDER_EVERY_SECS):
                    await asyncio.sleep(1)
                    if self.touched():
                        asyncio.create_task(self.woke_up())
                        return
        finally:
            play_sound(False)
        asyncio.create_task(self.woke_up(heard=False))

    def touched(self) -> bool:
        """A key or the mouse after the first few seconds (the nudge that lit the screen is
        input too)."""
        since_start = time.time() - self.ring_started
        return since_start > TOUCH_GRACE_SECS and seconds_since_input() < since_start - TOUCH_GRACE_SECS

    async def volume(self, level: int | None = None) -> int | None:
        if not self.ctx.run_tool:
            return None
        if level is None:
            result = await self.ctx.run_tool("system__get_volume", {})
            return None if result.is_error else int(result.content)
        await self.ctx.run_tool("system__set_volume", {"level": level})
        return level

    def stop_ringing(self):
        if self.ringing:
            if self.ringing is not asyncio.current_task():
                self.ringing.cancel()
            self.ringing = None
            play_sound(False)

    async def woke_up(self, heard: bool = True):
        """The user is up (or 20 minutes went by): log the night, then the briefing."""
        self.stop_ringing()
        self.snoozed_until = 0.0
        keep_screen_on(False)
        before, self.volume_before = self.volume_before, None
        if before is not None:
            await self.volume(max(before, MIN_VOLUME_AFTER))
        now = time.time()
        if not heard:
            await self.ctx.bus.publish("wakeup", {"ringing": False, "slept": ""})
            return
        bed = float(self.get("last_active", "0"))
        slept = self.log_night(bed, now, alarm=True) if now - bed >= MIN_NIGHT_SECS else None
        self.put("last_active", now)
        await self.ctx.bus.publish("wakeup", {"ringing": False,
                                              "slept": say_length(slept) if slept else ""})
        await self.ctx.bus.publish("greeted", date.today().isoformat())
        note = f"I slept {say_length(slept)}. " if slept else ""
        await self.ctx.bus.publish("ask", MORNING_ASK.format(slept=note))

    async def snooze(self) -> str:
        self.stop_ringing()
        self.snoozed_until = time.time() + SNOOZE_MINUTES * 60
        until = datetime.fromtimestamp(self.snoozed_until)
        await self.ctx.bus.publish("wakeup", {"ringing": False, "snoozed": f"{until:%H:%M}"})
        return f"Okay, {SNOOZE_MINUTES} more minutes."

    async def on_heard(self, text: str):
        if self.going_to_sleep:
            self.going_to_sleep.cancel()
            self.going_to_sleep = None
        if (self.ringing or self.snoozed_until) and not SNOOZE_WORDS.search(text):
            await self.woke_up()

    async def on_snooze(self, request: dict):
        """ "Snooze" goes to the timers plugin first; it hands it here when it has nothing to snooze."""
        if self.ringing:
            request["reply"] = await self.snooze()

    async def more_minutes(self, match: IntentMatch) -> str | None:
        return await self.snooze() if self.ringing else None

    async def answer_button(self, snooze: bool):
        """ "I'm up" or "9 more minutes" on the sunrise screen."""
        if snooze:
            await self.snooze()
        elif self.ringing or self.snoozed_until:
            await self.woke_up()

    def night(self, day: date) -> tuple | None:
        return self.ctx.store.execute("SELECT bed, up FROM nights WHERE day = ?",
                                      (day.isoformat(),)).fetchone()

    def log_night(self, bed: float, up: float, alarm: bool) -> float:
        """Keeps one night per morning; returns how long it was."""
        day = datetime.fromtimestamp(up).date().isoformat()
        self.ctx.store.execute("INSERT OR REPLACE INTO nights VALUES (?, ?, ?, ?)",
                               (day, bed, up, int(alarm)))
        return up - bed

    def nights(self, count: int) -> list[tuple[str, float, float]]:
        return self.ctx.store.execute(
            "SELECT day, bed, up FROM nights ORDER BY day DESC LIMIT ?", (count,)).fetchall()

    async def good_night(self, match: IntentMatch) -> str:
        self.put("last_active", time.time())
        settings = self.ctx.settings
        parts = ["Good night."]
        if settings.get("wake_up"):
            wake = next_wake(datetime.now(), settings.get("wake_time"), settings.get("days"),
                             self.get("skip"))
            soon = wake.date() <= date.today() + timedelta(days=1)
            parts.append(f"I'll wake you at {wake:%H:%M}" + ("." if soon else f" on {wake:%A}."))
        if settings.get("sleep_pc"):
            parts.append(f"The PC goes to sleep in {SLEEP_AFTER_SECS} seconds.")
            if self.going_to_sleep:
                self.going_to_sleep.cancel()
            self.going_to_sleep = asyncio.create_task(self.sleep_soon())
        return " ".join(parts)

    async def sleep_soon(self):
        started = time.time()
        while time.time() - started < SLEEP_AFTER_SECS:
            await asyncio.sleep(1)
            if time.time() - started > 5 and seconds_since_input() < time.time() - started - 5:
                self.going_to_sleep = None
                await self.ctx.bus.publish("announce", "Okay, the PC stays on.")
                return
        self.going_to_sleep = None
        await asyncio.to_thread(put_pc_to_sleep)

    async def alarm_on_off(self, match: IntentMatch) -> str:
        on = match.groups["switch"].lower() == "on"
        self.ctx.settings.set("wake_up", on)
        await self.schedule_windows_wake()
        if not on:
            return "Okay, no wake-up alarm until you turn it back on."
        return f"Wake-up alarm on, at {self.ctx.settings.get('wake_time')} {self.ctx.settings.get('days')}."

    async def set_time(self, match: IntentMatch) -> str:
        found = parse_time(match.groups["time"])
        if not found:
            return "Sorry, I didn't get the time."
        days = match.groups.get("days") or ""
        return await self.change(f"{found[0]:02d}:{found[1]:02d}",
                                 "weekdays" if "week" in days.lower() else
                                 "every day" if days else None)

    async def change(self, wake_time: str, days: str | None) -> str:
        self.ctx.settings.set("wake_time", wake_time)
        if days:
            self.ctx.settings.set("days", days)
        self.ctx.settings.set("wake_up", True)
        await self.schedule_windows_wake()
        return f"I'll wake you at {wake_time} {self.ctx.settings.get('days')}."

    async def skip_tomorrow(self, match: IntentMatch) -> str:
        settings = self.ctx.settings
        wake = next_wake(datetime.now(), settings.get("wake_time"), settings.get("days"))
        self.put("skip", wake.date().isoformat())
        return f"Okay, no alarm on {wake:%A}. Sleep in."

    async def how_did_i_sleep(self, match: IntentMatch) -> str:
        nights = self.nights(7)
        if not nights:
            return "I have no nights yet. I start counting from your next one."
        _, bed, up = nights[0]
        said = (f"Last night you slept {say_length(up - bed)}, from "
                f"{datetime.fromtimestamp(bed):%H:%M} to {datetime.fromtimestamp(up):%H:%M}.")
        if len(nights) > 1:
            average = sum(up - bed for _, bed, up in nights) / len(nights)
            said += f" Over the last {len(nights)} nights, {say_length(average)} on average."
        return said

    def intents(self) -> list[Intent]:
        return [
            Intent(patterns=[r"(?:good ?night|night night)(?: jarvis)?",
                             r"i'?m going to (?:bed|sleep)(?: now)?"],
                   handler=self.good_night, examples=["Good night"]),
            Intent(patterns=[r"(?:just )?(?:five|5|ten|10|a few|some) more minutes(?: please)?"],
                   handler=self.more_minutes, examples=["Five more minutes"]),
            Intent(patterns=[rf"(?:turn|switch) (?P<switch>on|off) {ALARM}",
                             rf"(?:turn|switch) {ALARM} (?P<switch>on|off)"],
                   handler=self.alarm_on_off, examples=["Turn off the morning alarm"]),
            Intent(patterns=[rf"(?:set|change|move|put) {ALARM} (?:to|for|at) {CLOCK}"
                             rf"(?: (?P<days>every day|on weekdays|every weekday))?",
                             rf"wake me(?: up)? (?:at )?{CLOCK} (?P<days>every (?:morning|day)|each morning|"
                             rf"daily|on weekdays|every weekday)"],
                   handler=self.set_time,
                   examples=["Wake me up at 6 every morning", "Set my wake-up time to 6:30"]),
            Intent(patterns=[rf"(?:skip|cancel) {ALARM} (?:for )?tomorrow",
                             r"(?:skip|cancel) tomorrow'?s? (?:morning )?alarm",
                             r"no (?:wake[- ]?up |morning )?alarm tomorrow",
                             r"(?:let me|i want to) sleep in tomorrow"],
                   handler=self.skip_tomorrow, examples=["No alarm tomorrow"]),
            Intent(patterns=[r"how (?:did|long did|well did) i sleep(?: last night| this week)?",
                             r"how much (?:did i sleep|sleep did i get)(?: last night| this week)?"],
                   handler=self.how_did_i_sleep, examples=["How did I sleep?"]),
        ]

    def tools(self) -> list[Tool]:
        return [
            Tool(
                name="sleep_log",
                description="The user's nights: bedtime, wake-up and hours slept, newest first.",
                input_schema={"type": "object",
                              "properties": {"nights": {"type": "integer", "minimum": 1,
                                                        "maximum": 60, "default": 14}}},
                handler=self.sleep_log_tool,
            ),
            Tool(
                name="set_wake_up",
                description="Change the daily wake-up alarm: on/off, time (HH:MM, 24-hour), "
                            "days, or skip the next one.",
                input_schema={"type": "object", "properties": {
                    "on": {"type": "boolean"},
                    "time": {"type": "string", "description": "HH:MM, 24-hour"},
                    "days": {"type": "string", "enum": ["every day", "weekdays"]},
                    "skip_next": {"type": "boolean"}}},
                handler=self.set_wake_up_tool,
            ),
        ]

    async def sleep_log_tool(self, args: dict) -> ToolResult:
        rows = [f"{day}: bed {datetime.fromtimestamp(bed):%a %H:%M}, up "
                f"{datetime.fromtimestamp(up):%H:%M}, slept {say_length(up - bed)}"
                for day, bed, up in self.nights(int(args.get("nights", 14)))]
        return ToolResult("\n".join(rows) or "No nights logged yet.")

    async def set_wake_up_tool(self, args: dict) -> ToolResult:
        said = []
        if args.get("time"):
            found = parse_time(args["time"])
            if not found:
                return ToolResult("time must look like 06:30", is_error=True)
            said.append(await self.change(f"{found[0]:02d}:{found[1]:02d}", args.get("days")))
        elif args.get("days"):
            said.append(await self.change(self.ctx.settings.get("wake_time"), args["days"]))
        if "on" in args:
            said.append(await self.alarm_on_off(IntentMatch("", {"switch": "on" if args["on"] else "off"})))
        if args.get("skip_next"):
            said.append(await self.skip_tomorrow(IntentMatch("", {})))
        return ToolResult(" ".join(said) or "Nothing changed.")
