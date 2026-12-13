"""Morning: wakes the user up and keeps a sleep log.

Evening: at bedtime minus the sleep goal Jarvis says when to go to bed. "Good night" puts the PC
to sleep after 30 seconds (saying anything or touching the mouse keeps it on).

Morning: a Windows task with "wake the computer to run this task" starts the PC (and Jarvis, if
it was closed). With smart wake the PC wakes 20 minutes early, and Jarvis rings when a 90-minute
sleep cycle ends in those 20 minutes, else at the set time. It turns the screen on, shows the
sunrise, says good morning with the weather, then plays the user's music or the alarm sound, soft
at first and louder every 20 seconds, until the user touches the mouse or keyboard, presses "I'm
up" or says something. After 5 minutes without that it writes to the user's phone (Telegram).
"Snooze" gives 9 more minutes. Then: how long they slept and the briefing. Five minutes later
it asks "Still up?" and rings again when nobody answers.

The sleep log needs no "good night": bedtime is the last time the user touched the PC before a
pause of 3 hours or more, and the wake-up is the alarm's "I'm up" or, without the alarm, the
first touch in the morning after that pause. "Show my sleep" puts the last week on the board.
"""
import asyncio
import ctypes
import os
import re
import subprocess
import sys
import time
from datetime import date, datetime, timedelta

from core.idle import seconds_since_input
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult

TASK_NAME = "Jarvis wake-up"
TEST_TASK_NAME = "Jarvis wake-up test"
CHECK_EVERY_SECS = 20
ACTIVE_WITHIN_SECS = 60
NIGHT_PAUSE_SECS = 3 * 3600
MIN_NIGHT_SECS = 3600
MORNING_HOURS = range(3, 13)
RING_LATE_SECS = 3600
SMART_WINDOW_MINUTES = 20
CYCLE_MINUTES = 90
FALL_ASLEEP_MINUTES = 15
RING_SOUND = r"C:\Windows\Media\Alarm05.wav"
GREETING_VOLUME = 45
GREETING_SECS = 8
FIRST_VOLUME = 20
LOUDER_EVERY_SECS = 20
LOUDER_BY = 10
RING_MAX_SECS = 20 * 60
PHONE_AFTER_SECS = 5 * 60
TOUCH_GRACE_SECS = 8
SNOOZE_MINUTES = 9
STILL_UP_AFTER_SECS = 5 * 60
STILL_UP_ANSWER_SECS = 2 * 60
REMIND_BEFORE_BED_MINUTES = 15
TEST_AFTER_SECS = 120
TEST_SLEEP_AFTER_SECS = 10
SLEEP_AFTER_SECS = 30
MIN_VOLUME_AFTER = 35
SNOOZE_WORDS = re.compile(r"\bsnooze\b|more minutes", re.IGNORECASE)
WEATHER_NOW = re.compile(r"now: (-?[\d.]+)°\w, ([^,]+)")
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
    """The next time the alarm is set for after now."""
    day = now.date()
    while True:
        moment = wake_moment(day, wake_time)
        if moment > now and rings_on(day, days) and day.isoformat() != skip:
            return moment
        day += timedelta(days=1)


def smart_moment(alarm: datetime, bed: datetime | None) -> datetime:
    """The end of a 90-minute sleep cycle in the 20 minutes before the alarm, counted from
    bedtime plus 15 minutes to fall asleep; the alarm itself when no cycle ends there."""
    if not bed or not timedelta(hours=3) < alarm - bed < timedelta(hours=16):
        return alarm
    asleep = bed + timedelta(minutes=FALL_ASLEEP_MINUTES)
    cycles = (alarm - asleep) // timedelta(minutes=CYCLE_MINUTES)
    end = asleep + cycles * timedelta(minutes=CYCLE_MINUTES)
    return end if alarm - end <= timedelta(minutes=SMART_WINDOW_MINUTES) else alarm


def ring_due(now: datetime, ring_at: datetime, days: str, done: str, skip: str) -> bool:
    """Today's ring time has come (at most an hour ago: a PC that was off doesn't ring at 9)
    and it hasn't rung today."""
    today = now.date()
    if today.isoformat() in (done, skip) or not rings_on(today, days):
        return False
    return 0 <= (now - ring_at).total_seconds() < RING_LATE_SECS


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


def say_hours(hours: float) -> str:
    """7.5 -> "7 and a half hours"."""
    whole = int(hours)
    return f"{whole} and a half hours" if hours - whole >= 0.5 else f"{whole} hours"


def sleep_debt(nights: list[float], goal_hours: float) -> float:
    """Hours short of the goal over these nights (0 when there is no debt)."""
    return max(0.0, sum(goal_hours - slept / 3600 for slept in nights))


def greeting(now: datetime, name: str, weather: str) -> str:
    """ "Good morning, boss. It's 6 o'clock, 3 degrees and cloudy. Time to get up." """
    clock = f"{now.hour} o'clock" if now.minute == 0 else f"{now:%H:%M}"
    weather = f", {weather}" if weather else ""
    return f"Good morning{', ' + name if name else ''}. It's {clock}{weather}. Time to get up."


def weather_words(forecast: str) -> str:
    """The first line of weather__forecast ("Paris now: 3.2°C, cloudy, wind 9 km/h") ->
    "3 degrees and cloudy"."""
    found = WEATHER_NOW.search(forecast)
    return f"{round(float(found[1]))} degrees and {found[2]}" if found else ""


def play_sound(on: bool):
    if sys.platform != "win32":
        return
    import winsound

    if on:
        winsound.PlaySound(RING_SOUND, winsound.SND_FILENAME | winsound.SND_ASYNC
                           | winsound.SND_LOOP | winsound.SND_NODEFAULT)
    else:
        winsound.PlaySound(None, 0)


def stay_awake(how: str | None):
    """After a wake by timer Windows goes back to sleep in 2 minutes and leaves the screen dark.
    "pc" keeps the PC on (waiting for the smart-wake moment), "screen" also the screen."""
    if sys.platform == "win32":
        flags = {"pc": ES_SYSTEM_REQUIRED, "screen": ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED}
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | flags.get(how, 0))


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
    """Runs a Windows task change. Never in the tests (conftest sets JARVIS_NO_WINDOWS_TASKS):
    they would change the user's real wake-up task."""
    if os.environ.get("JARVIS_NO_WINDOWS_TASKS"):
        return
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                   capture_output=True, text=True, check=True, timeout=30,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def wake_action() -> str:
    """What the wake task runs: Jarvis.exe in the built app (a second start only brings the
    running one to the front), else an empty command that only wakes the PC."""
    if getattr(sys, "frozen", False):
        return f"New-ScheduledTaskAction -Execute '{sys.executable}'"
    return "New-ScheduledTaskAction -Execute 'cmd.exe' -Argument '/c exit'"


def windows_wake_script(at: datetime, days: str, name: str = TASK_NAME, once: bool = False) -> str:
    """A Windows task that wakes the PC at this time: once, or every day / weekday."""
    if once:
        trigger = f"New-ScheduledTaskTrigger -Once -At '{at:%Y-%m-%d %H:%M:%S}'"
    elif days == "weekdays":
        trigger = (f"New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,"
                   f"Thursday,Friday -At {at:%H:%M}")
    else:
        trigger = f"New-ScheduledTaskTrigger -Daily -At {at:%H:%M}"
    return (f"$trigger = {trigger}; "
            "$settings = New-ScheduledTaskSettingsSet -WakeToRun -AllowStartIfOnBatteries "
            "-DontStopIfGoingOnBatteries; "
            f"$action = {wake_action()}; "
            f"Register-ScheduledTask -TaskName '{name}' -Trigger $trigger -Settings $settings "
            "-Action $action -Force | Out-Null")


class MorningPlugin(BasePlugin):
    """The wake-up alarm, "good night", the bedtime reminder and the sleep log."""

    async def setup(self):
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS nights (day TEXT PRIMARY KEY, bed REAL,"
                               " up REAL, alarm INTEGER)")
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT)")
        self.ringing: asyncio.Task | None = None
        self.ring_started = 0.0
        self.volume_before: int | None = None
        self.music_on = False
        self.ring_later_at = 0.0
        self.testing = False
        self.still_up_at = 0.0
        self.asked_still_up = 0.0
        self.holding_pc = False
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
        stay_awake(None)

    async def on_settings_changed(self, key: str, value):
        if key in ("wake_up", "wake_time", "days", "smart_wake"):
            await self.schedule_windows_wake()

    def get(self, key: str, default: str = "") -> str:
        row = self.ctx.store.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default

    def put(self, key: str, value):
        self.ctx.store.execute("INSERT OR REPLACE INTO state VALUES (?, ?)", (key, str(value)))

    def setting(self, key: str):
        return self.ctx.settings.get(key)

    def goal_hours(self) -> float:
        return float(self.setting("sleep_goal"))

    def call_me(self) -> str:
        """What the personality plugin's setting says Jarvis calls the user."""
        return (self.ctx.settings.app_settings.get("plugin.personality.call_me", "") or "").strip()

    async def run_windows(self, script: str):
        try:
            await asyncio.to_thread(powershell, script)
        except (OSError, subprocess.SubprocessError) as error:
            self.ctx.log.warning(f"Couldn't change the Windows wake-up task: {error!r}")

    async def schedule_windows_wake(self):
        """With smart wake the PC wakes 20 minutes before the alarm time."""
        if not self.setting("wake_up"):
            await self.run_windows(f"Unregister-ScheduledTask -TaskName '{TASK_NAME}' "
                                   "-Confirm:$false -ErrorAction SilentlyContinue")
            return
        at = wake_moment(date.today(), self.setting("wake_time"))
        if self.setting("smart_wake"):
            at -= timedelta(minutes=SMART_WINDOW_MINUTES)
        await self.run_windows(windows_wake_script(at, self.setting("days")))

    async def watch(self):
        while True:
            await asyncio.sleep(CHECK_EVERY_SECS)
            await self.check(datetime.now())

    def bedtime(self) -> datetime | None:
        last = float(self.get("last_active", "0"))
        return datetime.fromtimestamp(last) if last else None

    def ring_time(self, day: date) -> datetime:
        alarm = wake_moment(day, self.setting("wake_time"))
        return smart_moment(alarm, self.bedtime()) if self.setting("smart_wake") else alarm

    async def check(self, now: datetime):
        """Every 20 seconds: time to ring, to ask "still up?" or to say when to go to bed?
        Otherwise note when the user was last at the PC, and log a night when they come back
        in the morning."""
        if self.ringing:
            return
        stamp = now.timestamp()
        if self.ring_later_at and stamp >= self.ring_later_at:
            self.ring_later_at = 0.0
            self.start_ringing()
            return
        today = now.date().isoformat()
        waiting = False
        if self.setting("wake_up") and rings_on(now.date(), self.setting("days")) and (
                today not in (self.get("rang"), self.get("skip"))):
            if ring_due(now, self.ring_time(now.date()), self.setting("days"), "", ""):
                self.put("rang", today)
                self.start_ringing()
                return
            alarm = wake_moment(now.date(), self.setting("wake_time"))
            waiting = timedelta(0) <= alarm - now <= timedelta(minutes=SMART_WINDOW_MINUTES)
        if waiting != self.holding_pc:
            self.holding_pc = waiting
            stay_awake("pc" if waiting else None)
        if await self.check_still_up(stamp):
            return
        await self.remind_bedtime(now)
        if self.ring_later_at or seconds_since_input() >= ACTIVE_WITHIN_SECS:
            return
        last = float(self.get("last_active", "0"))
        if (last and stamp - last >= NIGHT_PAUSE_SECS and now.hour in MORNING_HOURS
                and not self.night(now.date())):
            self.log_night(last, stamp - seconds_since_input(), alarm=False)
        self.put("last_active", stamp)

    async def check_still_up(self, stamp: float) -> bool:
        """Five minutes after "I'm up": "Still up?". No word and no touch in two minutes rings
        again."""
        if self.still_up_at and stamp >= self.still_up_at:
            self.still_up_at = 0.0
            self.asked_still_up = stamp
            await self.ctx.bus.publish("announce", "Still up? Say something or touch the mouse.")
            return True
        if self.asked_still_up and stamp - self.asked_still_up >= STILL_UP_ANSWER_SECS:
            untouched = seconds_since_input() >= stamp - self.asked_still_up
            self.asked_still_up = 0.0
            if untouched:
                self.start_ringing()
                return True
        return False

    async def remind_bedtime(self, now: datetime):
        """Once an evening, while the user is at the PC: when to go to bed for the sleep goal."""
        if not (self.setting("wake_up") and self.setting("bedtime_reminder")):
            return
        alarm = next_wake(now, self.setting("wake_time"), self.setting("days"), self.get("skip"))
        bed = alarm - timedelta(hours=self.goal_hours())
        remind = bed - timedelta(minutes=REMIND_BEFORE_BED_MINUTES)
        night = alarm.date().isoformat()
        if (remind <= now < bed + timedelta(hours=2) and self.get("reminded") != night
                and seconds_since_input() < 5 * 60):
            self.put("reminded", night)
            await self.ctx.bus.publish("announce", (
                f"It's {now:%H:%M}. To sleep {say_hours(self.goal_hours())} before your "
                f"{alarm:%H:%M} alarm, go to bed by {bed:%H:%M}."))

    def start_ringing(self):
        self.ringing = asyncio.create_task(self.ring())

    async def ring(self):
        """Screen on, sunrise, good morning, then a sound that gets louder until the user is up."""
        self.ring_started = time.time()
        stay_awake("screen")
        turn_screen_on()
        if self.volume_before is None:
            self.volume_before = await self.volume()
        await self.ctx.bus.publish("stage", True)
        await self.ctx.bus.publish("wakeup", {"ringing": True, "time": f"{datetime.now():%H:%M}"})
        try:
            first_ring = not self.testing and self.get("briefed") != date.today().isoformat()
            if self.setting("talk_first") and first_ring:
                await self.say_good_morning()
                if await self.wait_for_touch(GREETING_SECS):
                    return
            await self.start_sound()
            level, phoned = FIRST_VOLUME, False
            while time.time() - self.ring_started < RING_MAX_SECS:
                await self.volume(min(level, self.setting("loudest")))
                level += LOUDER_BY
                if await self.wait_for_touch(LOUDER_EVERY_SECS):
                    return
                if not phoned and time.time() - self.ring_started >= PHONE_AFTER_SECS:
                    phoned = True
                    await self.phone()
        finally:
            await self.stop_sound()
        asyncio.create_task(self.woke_up(answered=False))

    async def wait_for_touch(self, seconds: int) -> bool:
        for _ in range(seconds):
            await asyncio.sleep(1)
            if self.touched():
                asyncio.create_task(self.woke_up())
                return True
        return False

    async def say_good_morning(self):
        await self.volume(max(self.volume_before or 0, GREETING_VOLUME))
        weather = ""
        if self.ctx.run_tool:
            try:
                result = await asyncio.wait_for(
                    self.ctx.run_tool("weather__forecast", {"background": True}), 6)
                weather = "" if result.is_error else weather_words(result.content)
            except TimeoutError:
                pass
        await self.ctx.bus.publish("announce", greeting(datetime.now(), self.call_me(), weather))

    async def start_sound(self):
        """The user's music (YouTube, through the media plugin), or the alarm sound."""
        music = (self.setting("music") or "").strip()
        if music and self.ctx.run_tool and not self.testing:
            result = await self.ctx.run_tool("media__play_song", {"query": music})
            self.music_on = not result.is_error
        if not self.music_on:
            play_sound(True)

    async def stop_sound(self):
        play_sound(False)
        if self.music_on and self.ctx.run_tool:
            self.music_on = False
            await self.ctx.run_tool("media__control", {"action": "pause"})

    async def phone(self):
        """No touch for 5 minutes: maybe the PC didn't wake the user, or they're not near it."""
        await self.ctx.bus.publish("phone", (
            f"⏰ Wake-up alarm: it's {datetime.now():%H:%M} and nobody has touched the PC yet."))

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

    async def woke_up(self, answered: bool = True):
        """The user is up (or 20 minutes went by). The first time this morning: log the night,
        say how long it was and ask for the briefing. A test or a "still up?" ring only stops."""
        self.stop_ringing()
        await self.stop_sound()
        self.ring_later_at = self.asked_still_up = 0.0
        stay_awake(None)
        before, self.volume_before = self.volume_before, None
        if before is not None:
            await self.volume(max(before, MIN_VOLUME_AFTER))
        testing, self.testing = self.testing, False
        if testing:
            await self.ctx.bus.publish("wakeup", {"ringing": False, "slept": ""})
            await self.ctx.bus.publish("announce", "Test done: the alarm works.")
            return
        today = date.today().isoformat()
        if not answered or self.get("briefed") == today:
            await self.ctx.bus.publish("wakeup", {"ringing": False, "slept": ""})
            return
        self.put("briefed", today)
        now = time.time()
        bed = float(self.get("last_active", "0"))
        slept = self.log_night(bed, now, alarm=True) if now - bed >= MIN_NIGHT_SECS else None
        self.put("last_active", now)
        if self.setting("still_up"):
            self.still_up_at = now + STILL_UP_AFTER_SECS
        await self.ctx.bus.publish("wakeup", {"ringing": False,
                                              "slept": say_length(slept) if slept else ""})
        await self.ctx.bus.publish("greeted", today)
        await self.ctx.bus.publish("ask", MORNING_ASK.format(slept=self.sleep_note(slept)))

    def sleep_note(self, slept: float | None) -> str:
        """For the briefing: last night, and the week when it is short of the goal."""
        note = f"I slept {say_length(slept)}. " if slept else ""
        week = [up - bed for _, bed, up in self.nights(7)]
        debt = sleep_debt(week, self.goal_hours())
        if len(week) >= 3 and debt >= 1:
            note += (f"This week I'm {say_length(debt * 3600)} short of my "
                     f"{say_hours(self.goal_hours())} goal; mention it in one short sentence. ")
        return note

    async def snooze(self) -> str:
        self.stop_ringing()
        await self.stop_sound()
        self.ring_later_at = time.time() + SNOOZE_MINUTES * 60
        until = datetime.fromtimestamp(self.ring_later_at)
        await self.ctx.bus.publish("wakeup", {"ringing": False, "snoozed": f"{until:%H:%M}"})
        return f"Okay, {SNOOZE_MINUTES} more minutes."

    async def on_heard(self, text: str):
        if self.going_to_sleep:
            self.going_to_sleep.cancel()
            self.going_to_sleep = None
        self.asked_still_up = 0.0
        waiting_to_ring = self.ring_later_at and not self.testing
        if (self.ringing or waiting_to_ring) and not SNOOZE_WORDS.search(text):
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
        elif self.ringing or self.ring_later_at:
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
        parts = ["Good night."]
        if self.setting("wake_up"):
            wake = next_wake(datetime.now(), self.setting("wake_time"), self.setting("days"),
                             self.get("skip"))
            soon = wake.date() <= date.today() + timedelta(days=1)
            parts.append(f"I'll wake you at {wake:%H:%M}" + ("." if soon else f" on {wake:%A}."))
        if self.setting("sleep_pc"):
            parts.append(f"The PC goes to sleep in {SLEEP_AFTER_SECS} seconds.")
            self.sleep_pc_in(SLEEP_AFTER_SECS)
        return " ".join(parts)

    def sleep_pc_in(self, seconds: int):
        if self.going_to_sleep:
            self.going_to_sleep.cancel()
        self.going_to_sleep = asyncio.create_task(self.sleep_soon(seconds))

    async def sleep_soon(self, seconds: int):
        started = time.time()
        while time.time() - started < seconds:
            await asyncio.sleep(1)
            if time.time() - started > 5 and seconds_since_input() < time.time() - started - 5:
                self.going_to_sleep = None
                await self.ctx.bus.publish("announce", "Okay, the PC stays on.")
                return
        self.going_to_sleep = None
        await asyncio.to_thread(put_pc_to_sleep)

    async def test_alarm(self, match: IntentMatch) -> str:
        """The whole morning in two minutes: sleep, the Windows wake, the ring."""
        at = datetime.now().replace(microsecond=0) + timedelta(seconds=TEST_AFTER_SECS)
        await self.run_windows(windows_wake_script(at, "", TEST_TASK_NAME, once=True))
        self.testing = True
        self.ring_later_at = at.timestamp()
        self.sleep_pc_in(TEST_SLEEP_AFTER_SECS)
        return (f"Testing. The PC goes to sleep in {TEST_SLEEP_AFTER_SECS} seconds and wakes up "
                f"at {at:%H:%M}, then it rings. Touch the mouse to stop it.")

    async def alarm_on_off(self, match: IntentMatch) -> str:
        on = match.groups["switch"].lower() == "on"
        self.ctx.settings.set("wake_up", on)
        await self.schedule_windows_wake()
        if not on:
            return "Okay, no wake-up alarm until you turn it back on."
        return f"Wake-up alarm on, at {self.setting('wake_time')} {self.setting('days')}."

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
        return f"I'll wake you at {wake_time} {self.setting('days')}."

    async def skip_tomorrow(self, match: IntentMatch) -> str:
        wake = next_wake(datetime.now(), self.setting("wake_time"), self.setting("days"))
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

    def sleep_board(self) -> dict | None:
        """The last 7 nights as a report board: hours per night, the average and the debt."""
        nights = list(reversed(self.nights(7)))
        if not nights:
            return None
        hours = [(up - bed) / 3600 for _, bed, up in nights]
        average = sum(hours) / len(hours)
        debt = sleep_debt([hour * 3600 for hour in hours], self.goal_hours())
        cards = [
            {"kind": "bars", "title": "Hours slept", "text": f"Goal: {self.goal_hours():g} hours",
             "bars": [{"label": date.fromisoformat(day).strftime("%a %d"), "value": round(hour, 1)}
                      for (day, _, _), hour in zip(nights, hours)]},
            {"kind": "number", "title": "Average", "value": f"{average:.1f} h",
             "text": f"Over {len(hours)} night{'s' if len(hours) != 1 else ''}"},
            {"kind": "number", "title": "Short of the goal", "value": f"{debt:.1f} h",
             "text": "This week, all nights together"},
            {"kind": "list", "title": "Bedtimes", "points": [
                f"{date.fromisoformat(day):%a}: {datetime.fromtimestamp(bed):%H:%M} – "
                f"{datetime.fromtimestamp(up):%H:%M}" for day, bed, up in nights]},
        ]
        return {"title": "Your sleep this week", "cards": cards, "sources": []}

    async def show_sleep(self, match: IntentMatch) -> str:
        board = self.sleep_board()
        if not board:
            return "I have no nights yet. I start counting from your next one."
        await self.ctx.bus.publish("board", board)
        return f"Here's your week: {board['cards'][1]['value'].replace(' h', ' hours')} a night on average."

    def intents(self) -> list[Intent]:
        return [
            Intent(patterns=[r"(?:good ?night|night night)(?: jarvis)?",
                             r"i'?m going to (?:bed|sleep)(?: now)?"],
                   handler=self.good_night, examples=["Good night"]),
            Intent(patterns=[r"(?:just )?(?:five|5|ten|10|a few|some) more minutes(?: please)?"],
                   handler=self.more_minutes, examples=["Five more minutes"]),
            Intent(patterns=[rf"test {ALARM}", r"test (?:the |my )?alarm(?: clock)?"],
                   handler=self.test_alarm, examples=["Test the alarm"]),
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
            Intent(patterns=[r"how (?:did|long did|well did) i sleep(?: last night)?",
                             r"how much (?:did i sleep|sleep did i get)(?: last night)?"],
                   handler=self.how_did_i_sleep, examples=["How did I sleep?"]),
            Intent(patterns=[r"(?:show|open)(?: me)? my sleep(?: chart| log| week| this week)?",
                             r"how did i sleep this week"],
                   handler=self.show_sleep, examples=["Show my sleep"]),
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
                name="show_sleep_chart",
                description="Show the last 7 nights as a chart on the big screen.",
                input_schema={"type": "object", "properties": {}},
                handler=self.show_sleep_tool,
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

    async def show_sleep_tool(self, args: dict) -> ToolResult:
        return ToolResult(await self.show_sleep(IntentMatch("", {})))

    async def set_wake_up_tool(self, args: dict) -> ToolResult:
        said = []
        if args.get("time"):
            found = parse_time(args["time"])
            if not found:
                return ToolResult("time must look like 06:30", is_error=True)
            said.append(await self.change(f"{found[0]:02d}:{found[1]:02d}", args.get("days")))
        elif args.get("days"):
            said.append(await self.change(self.setting("wake_time"), args["days"]))
        if "on" in args:
            said.append(await self.alarm_on_off(IntentMatch("", {"switch": "on" if args["on"] else "off"})))
        if args.get("skip_next"):
            said.append(await self.skip_tomorrow(IntentMatch("", {})))
        return ToolResult(" ".join(said) or "Nothing changed.")
