"""Morning: wakes the user up and keeps a sleep log.

Evening: once an hour Jarvis reads tomorrow in the calendar: an early first event moves the alarm
earlier, a holiday or day off skips it. At bedtime minus the sleep goal it says when to go to bed
(and that tomorrow starts early, or that the weekend drifted), turns the volume down and pauses
music; half an hour after bedtime it says it once more. "Good night" turns the screens off and
puts the PC to sleep after 30 seconds (saying anything or touching the mouse keeps it on).

Morning: a Windows task with "wake the computer to run this task" starts the PC (and Jarvis, if
it was closed). With smart wake the PC wakes 20 minutes early, and Jarvis rings when a 90-minute
sleep cycle ends in those 20 minutes, else at the set time. It turns the screen on, shows the
sunrise, says good morning with the weather, then plays the user's music or the alarm sound, soft
at first and louder every 20 seconds, until the user touches the mouse or keyboard, presses "I'm
up" or says something; with the wake-up challenge only the right answer stops it. After 5 minutes
without that it writes to the user's phone (Telegram), where "up" or "snooze" answers it.
"Snooze" gives 9 more minutes. Then: how long they slept, today's board, the user's morning apps,
the briefing and "rate your sleep 1 to 5". Five minutes later it asks "Still up?" and rings
again when nobody answers.

The sleep log needs no "good night": bedtime is the last time the user touched the PC before a
pause of 3 hours or more, and the wake-up is the alarm's "I'm up" or, without the alarm, the
first touch in the morning after that pause. "Show my sleep" puts the last week on the board,
"What helps me sleep?" compares the rated nights. The calculations are in sleep.py.

Also: the wake-up sound (birdsong, a rising tone and chimes are made by sounds.py) with an optional
slow fade-in; a short briefing and a nap time after a short night, the top 3 priorities after a
good one; once a week "how long did it take you to fall asleep?" (smart wake uses the answers);
"I had a coffee" (a warning when it is too close to bedtime); dark mode and a dimmed screen at
the bedtime reminder until the morning; the Sunday evening sleep report (also to the phone); and
"I'm away until Friday" (no alarm, no reminders).
"""
import asyncio
import ctypes
import json
import os
import re
import subprocess
import sys
import time
from datetime import date, datetime, timedelta

from core.idle import seconds_since_input
from core.loops import keep_running
from core.paths import DATA_DIR
from core.phone_pin import SLEEP, pin_missing
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult
from plugins.morning.sleep import (
    FALL_ASLEEP_MINUTES,
    SMART_WINDOW_MINUTES,
    calendar_plan,
    insights,
    is_answer,
    math_question,
    minutes_said,
    nap_time,
    say_hours,
    say_length,
    sleep_debt,
    smart_moment,
    until_day,
    weekend_drift,
    weekly_report,
)
from plugins.morning.sounds import sound_file

TASK_NAME = "Jarvis wake-up"
EARLY_TASK_NAME = "Jarvis wake-up early"
TIMER_TASK_NAME = "Jarvis wake-up timer"
TIMER_WAKE_EARLY_SECS = 60
TEST_TASK_NAME = "Jarvis wake-up test"
CHECK_EVERY_SECS = 20
ACTIVE_WITHIN_SECS = 60
NIGHT_PAUSE_SECS = 3 * 3600
MIN_NIGHT_SECS = 3600
MAX_NIGHT_SECS = 16 * 3600  # longer: the PC was off for a weekend, not a night
MORNING_HOURS = range(3, 13)
PLAN_HOURS = (17, 3)
PLAN_EVERY_SECS = 3600
RING_LATE_SECS = 3600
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
RATE_WITHIN_SECS = 30 * 60
REMIND_BEFORE_BED_MINUTES = 15
NUDGE_AFTER_BED_MINUTES = 30
WIND_DOWN_VOLUME = 30
DRIFT_HOURS = 1.5
TEST_AFTER_SECS = 120
TEST_SLEEP_AFTER_SECS = 10
SLEEP_AFTER_SECS = 30
ASLEEP_SECS = 10 * 60  # nobody touched the PC for so long after "good night"
SLEEP_LATER_SECS = 30 * 60  # so long after the night shift it still waits for that
MIN_VOLUME_AFTER = 35
SNOOZE_WORDS = re.compile(r"\bsnooze\b|more minutes", re.IGNORECASE)
UP_WORDS = re.compile(r"\b(up|awake|stop|off|ok|okay|yes)\b", re.IGNORECASE)
WEATHER_NOW = re.compile(r"now: (-?[\d.]+)°\w, ([^,]+)")
RATING = r"(?P<n>[1-5]|one|two|three|four|five)"
RATINGS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
CLOCK = r"(?P<time>\d{1,2}(?:[:.]\d{2})?(?: ?[ap]\.? ?m\.?)?)"
ALARM = r"(?:the |my )?(?:morning alarm|wake[- ]?up(?: alarm| time)?|alarm in the morning)"
SHORT_NIGHT_HOURS = 6
LATENCY_EVERY_DAYS = 7
REPORT_HOUR = 19
DIM_BRIGHTNESS = 40
CAFFEINE = (r"(?:i (?:just )?(?:had|drank|have had|got) |just had )(?:a |an |another |my |some |two |2 )?"
            r"(?P<what>(?:double |large |small |iced )?(?:coffee|espresso|latte|cappuccino|americano|"
            r"flat white|cola|coke|energy drink|red bull|monster|black tea|green tea|tea|matcha|"
            r"pre-?workout))s?")
SOUND_DIR = DATA_DIR / "sounds"

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x1
ES_DISPLAY_REQUIRED = 0x2
MOUSEEVENTF_MOVE = 0x1
HWND_BROADCAST = 0xFFFF
WM_SYSCOMMAND = 0x0112
SC_MONITORPOWER = 0xF170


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


def plain_lines(listing: str) -> list[str]:
    """A to-do or calendar tool's lines for a board card: without ids and headings."""
    lines = []
    for line in listing.splitlines():
        line = re.sub(r"\s*\[id [^\]]*\]\s*", " ", line).strip()
        if line and not line.startswith(("Today is", "No tasks", "No events")) and not re.fullmatch(r"\d{4}-\d{2}-\d{2}:", line):
            lines.append(line[:90])
    return lines[:8]


def play_sound(on: bool | str):
    """True plays the Windows alarm on repeat, a file path plays that file, False stops."""
    if sys.platform != "win32":
        return
    import winsound

    if on:
        sound = on if isinstance(on, str) else RING_SOUND
        winsound.PlaySound(sound, winsound.SND_FILENAME | winsound.SND_ASYNC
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


def turn_screens_off():
    if sys.platform == "win32":
        ctypes.windll.user32.PostMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, 2)


def evening_screen(before: dict | None) -> dict | None:
    """None: dark mode and the screen dimmed to 40 %, returning what it was. A dict: put that
    back. Brightness works only on screens Windows can dim (laptops); dark mode everywhere."""
    if sys.platform != "win32" or os.environ.get("JARVIS_NO_WINDOWS_TASKS"):
        return None
    import winreg

    key_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
    names = ("AppsUseLightTheme", "SystemUsesLightTheme")
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0,
                        winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
        if before is None:
            saved = {}
            for name in names:
                try:
                    saved[name] = winreg.QueryValueEx(key, name)[0]
                except OSError:
                    saved[name] = 1
                winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, 0)
        else:
            for name in names:
                winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, int(before.get(name, 1)))
    if before is None:
        saved["brightness"] = screen_brightness(DIM_BRIGHTNESS)
        return saved
    if before.get("brightness") is not None:
        screen_brightness(int(before["brightness"]))
    return None


def screen_brightness(level: int) -> int | None:
    """Sets the built-in screen's brightness and returns the old one (None without one)."""
    script = ("$old = (Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness "
              "-ErrorAction Stop | Select-Object -First 1).CurrentBrightness; "
              "Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods | "
              f"Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=1; Brightness={level}}}"
              " | Out-Null; $old")
    try:
        result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                                check=False, capture_output=True, text=True, timeout=20,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return int(result.stdout.strip()) if result.returncode == 0 and result.stdout.strip() else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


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


def remove_task_script(name: str) -> str:
    """Removing a task that isn't there is fine; a removal that fails still says so."""
    return (f"if (Get-ScheduledTask -TaskName '{name}' -ErrorAction SilentlyContinue) "
            f"{{ Unregister-ScheduledTask -TaskName '{name}' -Confirm:$false }}")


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
    """The wake-up alarm, "good night", the evening and the sleep log."""

    async def setup(self):
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS nights (day TEXT PRIMARY KEY, bed REAL,"
                               " up REAL, alarm INTEGER, rating INTEGER)")
        columns = [row[1] for row in self.ctx.store.execute("PRAGMA table_info(nights)")]
        for column in ("rating", "latency"):
            if column not in columns:
                self.ctx.store.execute(f"ALTER TABLE nights ADD COLUMN {column} INTEGER")
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS drinks (at REAL, what TEXT)")
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT)")
        self.ringing: asyncio.Task | None = None
        self.ring_started = 0.0
        self.volume_before: int | None = None
        self.music_on = False
        self.ring_later_at = 0.0
        self.testing = False
        self.question = ""
        self.answer = ""
        self.still_up_at = 0.0
        self.asked_still_up = 0.0
        self.rate_until = 0.0
        self.latency_until = 0.0
        self.planned_at = 0.0
        self.holding_pc = False
        self.going_to_sleep: asyncio.Task | None = None
        self.sleep_later = False
        self.sleep_until = 0.0  # Growth is done: till then the PC may fall asleep as soon as nobody touches it
        self.unsubscribe = [self.ctx.bus.subscribe("heard", self.on_heard),
                            self.ctx.bus.subscribe("snooze", self.on_snooze),
                            self.ctx.bus.subscribe("phone_reply", self.on_phone_reply),
                            self.ctx.bus.subscribe("wake_at", self.on_wake_at),
                            self.ctx.bus.subscribe("night_shift_over", self.on_night_shift_over)]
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

    async def on_wake_at(self, due: float | None):
        """The timers plugin's next alarm: Windows wakes the PC a minute before it, so a
        "wake me in 2 hours" also rings when the PC was put to sleep."""
        if due is None or due - time.time() < TIMER_WAKE_EARLY_SECS:
            await self.run_windows(remove_task_script(TIMER_TASK_NAME))
            return
        at = datetime.fromtimestamp(due - TIMER_WAKE_EARLY_SECS).replace(microsecond=0)
        await self.run_windows(windows_wake_script(at, "", TIMER_TASK_NAME, once=True))

    def prompt_context(self) -> str:
        """So Claude can answer "will the alarm ring if the PC sleeps?" and "what does good
        night do?" correctly instead of guessing."""
        if self.setting("wake_up"):
            alarm = (f"The morning alarm is on: {self.setting('wake_time')} "
                     f"{self.setting('days')}"
                     + (", up to 20 minutes earlier at the end of a sleep cycle"
                        if self.setting("smart_wake") else "") + ".")
        else:
            alarm = "The morning alarm is off (\"turn on the morning alarm\" turns it on)."
        return (f"{alarm} Jarvis's alarms (the morning alarm and timer alarms) wake the PC from "
                "sleep by themselves: Windows wake tasks start the PC, then Jarvis rings. They do "
                "not work when the PC is shut down or hibernated, or when Jarvis was quit. "
                "\"Good night\" says the alarm time, turns the screens off and puts the PC to "
                "sleep after 30 seconds. \"Test the alarm\" puts the PC to sleep and rings two "
                "minutes later, to check it works. Also: \"No alarm tomorrow\", \"I'm away until "
                "Friday\", \"How did I sleep?\", \"Show my sleep\", \"Sleep report\".")

    async def on_settings_changed(self, key: str, value):
        if key in ("wake_up", "wake_time"):
            self.new_alarm_time()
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

    async def tool(self, name: str, args: dict) -> ToolResult | None:
        """Another plugin's "safe" tool, or None when that plugin is off or too slow."""
        if not self.ctx.run_tool:
            return None
        try:
            return await asyncio.wait_for(self.ctx.run_tool(name, args), 20)
        except TimeoutError:
            return None

    async def run_windows(self, script: str):
        try:
            await asyncio.to_thread(powershell, script)
        except (OSError, subprocess.SubprocessError) as error:
            self.ctx.log.warning(f"Couldn't change the Windows wake-up task: {error!r}")

    async def schedule_windows_wake(self):
        """With smart wake the PC wakes 20 minutes before the alarm time."""
        if not self.setting("wake_up"):
            await self.run_windows(remove_task_script(TASK_NAME))
            return
        await self.run_windows(windows_wake_script(
            self.pc_wakes_at(wake_moment(date.today(), self.setting("wake_time"))),
            self.setting("days")))

    def pc_wakes_at(self, alarm: datetime) -> datetime:
        return alarm - timedelta(minutes=SMART_WINDOW_MINUTES) if self.setting("smart_wake") else alarm

    async def watch(self):
        await keep_running("morning", lambda: self.check(datetime.now()), CHECK_EVERY_SECS)

    def bedtime(self) -> datetime | None:
        last = float(self.get("last_active", "0"))
        return datetime.fromtimestamp(last) if last else None

    def alarm_for(self, day: date) -> datetime | None:
        """That morning's alarm: the usual time, earlier for an early calendar event, or none
        (alarm off, a day it doesn't ring, skipped, or a day off in the calendar)."""
        if not self.setting("wake_up") or day.isoformat() == self.get("skip") or self.away(day):
            return None
        if not rings_on(day, self.setting("days")):
            return None
        if self.get("plan_day") == day.isoformat():
            if self.get("plan_kind") == "off":
                return None
            if self.get("plan_kind") == "early":
                return min(datetime.fromisoformat(self.get("plan_time")),
                           wake_moment(day, self.setting("wake_time")))
        return wake_moment(day, self.setting("wake_time"))

    def away(self, day: date) -> bool:
        return day.isoformat() <= self.get("away_until")

    def fall_asleep_minutes(self) -> int:
        """The user's own answers from the last two months, or 15 minutes."""
        rows = self.ctx.store.execute("SELECT latency FROM nights WHERE latency IS NOT NULL "
                                      "ORDER BY day DESC LIMIT 8").fetchall()
        return round(sum(row[0] for row in rows) / len(rows)) if rows else FALL_ASLEEP_MINUTES

    def next_alarm(self, now: datetime) -> datetime | None:
        for ahead in range(8):
            alarm = self.alarm_for(now.date() + timedelta(days=ahead))
            if alarm and alarm > now:
                return alarm
        return None

    def ring_time(self, alarm: datetime) -> datetime:
        if not self.setting("smart_wake"):
            return alarm
        return smart_moment(alarm, self.bedtime(), self.fall_asleep_minutes())

    async def check(self, now: datetime):
        """Every 20 seconds: time to ring, to ask "still up?", to plan tomorrow or to talk about
        bedtime? Otherwise note when the user was last at the PC, and log a night when they
        come back in the morning."""
        if self.ringing:
            return
        await self.sleep_when_quiet()
        stamp = now.timestamp()
        if self.ring_later_at and stamp >= self.ring_later_at:
            self.ring_later_at = 0.0
            self.start_ringing()
            return
        today = now.date().isoformat()
        alarm = self.alarm_for(now.date()) if self.get("rang") != today else None
        if alarm and 0 <= (now - self.ring_time(alarm)).total_seconds() < RING_LATE_SECS:
            self.put("rang", today)
            self.start_ringing()
            return
        waiting = bool(alarm) and timedelta(0) <= alarm - now <= timedelta(minutes=SMART_WINDOW_MINUTES)
        if waiting != self.holding_pc:
            self.holding_pc = waiting
            stay_awake("pc" if waiting else None)
        if await self.check_still_up(stamp):
            return
        if (now.hour >= PLAN_HOURS[0] or now.hour < PLAN_HOURS[1]) and (
                time.time() - self.planned_at >= PLAN_EVERY_SECS):
            await self.plan_tomorrow(now)
        await self.evening(now)
        await self.weekly(now)
        if self.ring_later_at or seconds_since_input() >= ACTIVE_WITHIN_SECS:
            return
        if self.get("screen_before") and now.hour in MORNING_HOURS:
            await self.restore_screen()
        last = float(self.get("last_active", "0"))
        if (last and NIGHT_PAUSE_SECS <= stamp - last < MAX_NIGHT_SECS and now.hour in MORNING_HOURS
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

    def morning_after(self, now: datetime) -> date:
        """The morning the user goes to sleep towards: tomorrow, or today after midnight."""
        return now.date() if now.hour < PLAN_HOURS[1] + 9 else now.date() + timedelta(days=1)

    async def plan_tomorrow(self, now: datetime) -> str:
        """Reads that morning in the calendar: an early first event moves the alarm earlier
        (a one-time Windows wake), a holiday or day off skips it. Returns what to tell the user."""
        self.planned_at = time.time()
        day = self.morning_after(now)
        if not (self.setting("wake_up") and self.setting("use_calendar")
                and rings_on(day, self.setting("days")) and day.isoformat() != self.get("skip")):
            return ""
        result = await self.tool("google__calendar_events", {"days": 2, "background": True})
        if not result or result.is_error:
            return ""
        usual = wake_moment(day, self.setting("wake_time"))
        plan = calendar_plan(result.content, day, usual, int(self.setting("ready_minutes")))
        old = (self.get("plan_day"), self.get("plan_kind"), self.get("plan_time"))
        if not plan:
            if old[0] == day.isoformat():
                self.put("plan_kind", "")
            return ""
        kind, wake, why = plan
        self.put("plan_day", day.isoformat())
        self.put("plan_kind", kind)
        self.put("plan_time", wake.isoformat() if wake else "")
        self.put("plan_why", why)
        if kind == "early" and old != (day.isoformat(), kind, wake.isoformat()):
            await self.run_windows(windows_wake_script(self.pc_wakes_at(wake), "", EARLY_TASK_NAME,
                                                       once=True))
        return self.plan_words(day)

    def plan_words(self, day: date) -> str:
        """Nothing when that alarm is off, skipped or already earlier than the plan."""
        if self.get("plan_day") != day.isoformat() or not self.setting("wake_up"):
            return ""
        why = self.get("plan_why")
        if self.get("plan_kind") == "off":
            return f"Tomorrow is a day off in your calendar ({why}), so no alarm."
        if self.get("plan_kind") == "early":
            wake = datetime.fromisoformat(self.get("plan_time"))
            if self.alarm_for(day) != wake:
                return ""
            return f"Early start tomorrow: {why}. I'll wake you at {wake:%H:%M}."
        return ""

    async def evening(self, now: datetime):
        """The bedtime reminder (with tomorrow's plan and the weekend drift), turning things
        down, and one nudge half an hour after bedtime. Only while the user is at the PC."""
        alarm = self.next_alarm(now)
        if not (alarm and self.setting("bedtime_reminder")) or seconds_since_input() >= 5 * 60:
            return
        if self.away(now.date()):
            return
        if alarm - now > timedelta(hours=16):
            return
        bed = alarm - timedelta(hours=self.goal_hours())
        remind = bed - timedelta(minutes=REMIND_BEFORE_BED_MINUTES)
        nudge = bed + timedelta(minutes=NUDGE_AFTER_BED_MINUTES)
        night = alarm.date().isoformat()
        if remind <= now < nudge and self.get("reminded") != night:
            self.put("reminded", night)
            said = [(f"It's {now:%H:%M}. To sleep {say_hours(self.goal_hours())} before your "
                    f"{alarm:%H:%M} alarm, go to bed by {bed:%H:%M}.")]
            if alarm.date() == now.date() + timedelta(days=1) or now.hour < PLAN_HOURS[1]:
                said.append(self.plan_words(alarm.date()))
            drink = self.late_caffeine(bed)
            if drink:
                said.append(f"You had a {drink[0]} at {drink[1]:%H:%M}; it may take you longer to "
                            "fall asleep.")
            drift = weekend_drift(self.nights(14))
            if alarm.weekday() == 0 and drift >= DRIFT_HOURS:
                said.append(f"Your weekend bedtimes were {drift:.0f} hours later than in the "
                            "week, so tonight matters for Monday.")
            await self.ctx.bus.publish("announce", " ".join(filter(None, said)))
            await self.wind_down()
        elif nudge <= now < nudge + timedelta(hours=3) and self.get("nudged") != night:
            self.put("nudged", night)
            await self.ctx.bus.publish("announce", (
                f"It's {now:%H:%M}, half an hour past your bedtime. Say good night when you're done."))

    async def weekly(self, now: datetime):
        """Sunday evening: the week's sleep report, spoken when the user is at the PC and
        always sent to their phone."""
        if (now.weekday() != 6 or now.hour < REPORT_HOUR or not self.setting("weekly_report")
                or self.get("weekly") == now.date().isoformat()):
            return
        self.put("weekly", now.date().isoformat())
        report = weekly_report(self.week(), self.goal_hours())
        if not report:
            return
        if seconds_since_input() < 5 * 60:
            await self.ctx.bus.publish("announce", report)
        await self.ctx.bus.publish("phone", f"😴 {report}")

    def week(self) -> list[tuple]:
        return self.ctx.store.execute("SELECT day, bed, up, rating FROM nights ORDER BY day DESC "
                                      "LIMIT 7").fetchall()

    def late_caffeine(self, bed: datetime) -> tuple[str, datetime] | None:
        """The last drink with caffeine today closer to bedtime than the cut-off."""
        hours = int(self.setting("caffeine_hours"))
        row = self.ctx.store.execute("SELECT what, at FROM drinks WHERE at > ? ORDER BY at DESC "
                                     "LIMIT 1", ((bed - timedelta(hours=hours)).timestamp(),)).fetchone()
        return (row[0], datetime.fromtimestamp(row[1])) if row else None

    async def dim_screen(self):
        if not self.setting("evening_screen") or self.get("screen_before"):
            return
        try:
            before = await asyncio.to_thread(evening_screen, None)
        except OSError as error:
            self.ctx.log.warning(f"Couldn't dim the screen: {error!r}")
            return
        if before:
            self.put("screen_before", json.dumps(before))

    async def restore_screen(self):
        saved = self.get("screen_before")
        if not saved:
            return
        self.put("screen_before", "")
        try:
            await asyncio.to_thread(evening_screen, json.loads(saved))
        except (OSError, ValueError) as error:
            self.ctx.log.warning(f"Couldn't put the screen back: {error!r}")

    async def wind_down(self):
        await self.dim_screen()
        if not self.setting("wind_down"):
            return
        level = await self.volume()
        if level is not None and level > WIND_DOWN_VOLUME:
            await self.volume(WIND_DOWN_VOLUME)
        await self.tool("media__control", {"action": "pause"})

    def start_ringing(self):
        self.ringing = asyncio.create_task(self.ring())

    async def ring(self):
        """Screen on, sunrise, good morning, then a sound that gets louder until the user is up."""
        self.ring_started = time.time()
        stay_awake("screen")
        turn_screen_on()
        if self.volume_before is None:
            self.volume_before = await self.volume()
        first_ring = not self.testing and self.get("briefed") != date.today().isoformat()
        kind = self.setting("challenge")
        if kind != "off" and not self.testing:
            self.question, self.answer = (math_question() if kind == "math" else
                                          (f"Say: {self.setting('challenge_phrase')}",
                                           self.setting("challenge_phrase")))
        await self.ctx.bus.publish("stage", True)
        await self.ctx.bus.publish("wakeup", {"ringing": True, "time": f"{datetime.now():%H:%M}",
                                              "question": self.question})
        try:
            if self.setting("talk_first") and first_ring:
                await self.say_good_morning()
                if await self.wait_for_touch(GREETING_SECS):
                    return
            elif self.question:
                await self.ctx.bus.publish("announce", f"To stop the alarm: {self.question}")
            await self.start_sound()
            loudest = self.setting("loudest")
            fade_steps = int(self.setting("fade_minutes")) * 60 // LOUDER_EVERY_SECS
            first = 5 if fade_steps else FIRST_VOLUME
            step = max(1, (loudest - first) // fade_steps) if fade_steps else LOUDER_BY
            level, phoned = first, False
            while time.time() - self.ring_started < RING_MAX_SECS:
                await self.volume(min(level, loudest))
                level += step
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
        result = await self.tool("weather__forecast", {"background": True})
        weather = weather_words(result.content) if result and not result.is_error else ""
        said = greeting(datetime.now(), self.call_me(), weather)
        if self.question:
            said += f" To stop the alarm: {self.question}"
        await self.ctx.bus.publish("announce", said)

    async def start_sound(self):
        """The chosen sound: the user's music (YouTube, through the media plugin), birdsong, a
        rising tone, chimes or the Windows alarm (also when the others fail)."""
        sound = self.setting("sound")
        music = (self.setting("music") or "").strip()
        if music and not self.testing and sound in ("alarm", "my music"):
            result = await self.tool("media__play_song", {"query": music})
            self.music_on = bool(result) and not result.is_error
        if self.music_on:
            return
        if sound not in ("alarm", "my music"):
            try:
                play_sound(str(await asyncio.to_thread(sound_file, sound, SOUND_DIR)))
                return
            except OSError as error:
                self.ctx.log.warning(f"Couldn't make the {sound} sound: {error!r}")
        play_sound(True)

    async def stop_sound(self):
        play_sound(False)
        if self.music_on:
            self.music_on = False
            await self.tool("media__control", {"action": "pause"})

    async def phone(self):
        """No touch for 5 minutes: maybe the PC didn't wake the user, or they're not near it."""
        how = f"answer: {self.question}" if self.question else "reply \"up\" or \"snooze\""
        await self.ctx.bus.publish("phone", (
            f"⏰ Wake-up alarm: it's {datetime.now():%H:%M} and nobody has touched the PC yet. "
            f"To stop it from here, {how}."))

    def touched(self) -> bool:
        """A key or the mouse after the first few seconds (the nudge that lit the screen is
        input too). With the wake-up challenge only the answer counts."""
        if self.question:
            return False
        since_start = time.time() - self.ring_started
        return since_start > TOUCH_GRACE_SECS and seconds_since_input() < since_start - TOUCH_GRACE_SECS

    async def volume(self, level: int | None = None) -> int | None:
        """Read or set the speaker volume for the alarm, through the system plugin's bus topic
        "alarm_volume" (system__set_volume needs a yes, and nobody answers while asleep).
        None when the system plugin is off or the speakers can't be reached."""
        asked = {"level": level}
        await self.ctx.bus.publish("alarm_volume", asked)
        return asked.get("now")

    def stop_ringing(self):
        if self.ringing:
            if self.ringing is not asyncio.current_task():
                self.ringing.cancel()
            self.ringing = None
            play_sound(False)

    async def woke_up(self, answered: bool = True, from_phone: bool = False):
        """The user is up (or 20 minutes went by). The first time this morning: log the night,
        show today's board, open the morning apps and ask for the briefing. A test or a
        "still up?" ring only stops."""
        self.stop_ringing()
        await self.stop_sound()
        self.ring_later_at = self.asked_still_up = 0.0
        self.question = self.answer = ""
        stay_awake(None)
        await self.restore_screen()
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
        slept = self.log_night(bed, now, alarm=True) if (
            MIN_NIGHT_SECS <= now - bed < MAX_NIGHT_SECS) else None
        self.put("last_active", now)
        if self.setting("still_up") and not from_phone:
            self.still_up_at = now + STILL_UP_AFTER_SECS
        self.rate_until = now + RATE_WITHIN_SECS
        await self.ctx.bus.publish("wakeup", {"ringing": False, "rate": True,
                                              "slept": say_length(slept) if slept else ""})
        await self.ctx.bus.publish("greeted", today)
        await self.morning_setup(slept)
        await self.ctx.bus.publish("ask", self.morning_ask(slept))

    def morning_ask(self, slept: float | None) -> str:
        """What Jarvis asks Claude for after the alarm: short after a short night (move the
        non-urgent to-dos, a nap time), with the day's top three after a good one. Once a week
        it also asks how long falling asleep took."""
        hours = (slept or 0) / 3600
        if slept and hours < SHORT_NIGHT_HOURS:
            nap = nap_time(datetime.now())
            how = ("I slept badly, so keep the briefing to two short spoken sentences: weather and "
                   "the one thing I must not miss today. Then offer to move today's non-urgent "
                   "to-dos to another day (ask before moving any) and suggest a 20-minute nap at "
                   f"{nap:%H:%M}.")
        elif slept and hours >= self.goal_hours():
            how = ("Give my morning briefing in four short spoken sentences: weather, then today's "
                   "to-dos and calendar. Then name my top 3 priorities for today.")
        else:
            how = ("Give my morning briefing in four short spoken sentences: weather, then today's "
                   "to-dos and calendar.")
        last = self.get("latency_asked")
        ask_latency = slept and (not last or date.fromisoformat(last)
                                 <= date.today() - timedelta(days=LATENCY_EVERY_DAYS))
        end = "End by asking me to rate my sleep from 1 to 5"
        if ask_latency:
            self.put("latency_asked", date.today().isoformat())
            self.latency_until = time.time() + RATE_WITHIN_SECS
            end += " and how many minutes it took me to fall asleep"
        return (f"Good morning! (Wake-up alarm, I just got up. {self.sleep_note(slept)}{how} "
                f"{end}.)")

    async def morning_setup(self, slept: float | None):
        """Today's board (sleep, to-dos, calendar) and the apps the user starts the day with."""
        if self.setting("today_board"):
            cards = []
            if slept:
                cards.append({"kind": "number", "title": "Slept", "value": say_length(slept),
                              "text": f"Goal: {self.goal_hours():g} hours"})
            for title, name, args in (("To do today", "todo__list", {"today": True}),
                                      ("Calendar today", "google__calendar_today", {})):
                result = await self.tool(name, {"background": True, **args})
                if result and not result.is_error and plain_lines(result.content):
                    cards.append({"kind": "list", "title": title, "points": plain_lines(result.content)})
            if cards:
                await self.ctx.bus.publish("board", {"title": f"Today, {date.today():%A %d %B}",
                                                     "cards": cards, "sources": []})
        for app in [name.strip() for name in (self.setting("open_apps") or "").split(",") if name.strip()]:
            await self.tool("system__open_app", {"name": app})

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
        self.question = self.answer = ""
        self.ring_later_at = time.time() + SNOOZE_MINUTES * 60
        until = datetime.fromtimestamp(self.ring_later_at)
        await self.ctx.bus.publish("wakeup", {"ringing": False, "snoozed": f"{until:%H:%M}"})
        return f"Okay, {SNOOZE_MINUTES} more minutes."

    def alarm_waiting(self) -> bool:
        return bool(self.ringing or (self.ring_later_at and not self.testing))

    async def on_heard(self, text: str):
        if self.going_to_sleep:
            self.going_to_sleep.cancel()
            self.going_to_sleep = None
        self.asked_still_up = 0.0
        if not self.alarm_waiting() or SNOOZE_WORDS.search(text):
            return
        if not self.question or is_answer(text, self.answer, self.setting("challenge")):
            await self.woke_up()
        else:
            await self.ctx.bus.publish("announce", f"Not quite. {self.question}")

    async def on_phone_reply(self, request: dict):
        """A message from the user's own Telegram chat while the alarm is on: "up" stops it
        (or the challenge's answer), "snooze" snoozes it. Anything else goes on to Jarvis."""
        if not self.alarm_waiting():
            return
        text = request["text"]
        if SNOOZE_WORDS.search(text):
            request["reply"] = await self.snooze()
        elif self.question:
            if is_answer(text, self.answer, self.setting("challenge")):
                await self.woke_up(from_phone=True)
                request["reply"] = "Alarm off. Good morning!"
            else:
                request["reply"] = f"Not quite. To stop it: {self.question}"
        elif UP_WORDS.search(text):
            await self.woke_up(from_phone=True)
            request["reply"] = "Alarm off. Good morning!"

    async def on_snooze(self, request: dict):
        """ "Snooze" goes to the timers plugin first; it hands it here when it has nothing to snooze."""
        if self.ringing:
            request["reply"] = await self.snooze()

    async def more_minutes(self, match: IntentMatch) -> str | None:
        return await self.snooze() if self.ringing else None

    async def answer_button(self, snooze: bool):
        """ "I'm up" or "9 more minutes" on the sunrise screen ("I'm up" isn't there while a
        challenge question is)."""
        if snooze:
            await self.snooze()
        elif self.alarm_waiting() and not self.question:
            await self.woke_up()

    def night(self, day: date) -> tuple | None:
        return self.ctx.store.execute("SELECT bed, up FROM nights WHERE day = ?",
                                      (day.isoformat(),)).fetchone()

    def log_night(self, bed: float, up: float, alarm: bool) -> float:
        """Keeps one night per morning (and its rating, if it was already given); returns how
        long it was."""
        day = datetime.fromtimestamp(up).date().isoformat()
        self.ctx.store.execute(
            "INSERT INTO nights (day, bed, up, alarm) VALUES (?, ?, ?, ?) ON CONFLICT(day) DO "
            "UPDATE SET bed = excluded.bed, up = excluded.up, alarm = excluded.alarm",
            (day, bed, up, int(alarm)))
        return up - bed

    def nights(self, count: int) -> list[tuple[str, float, float]]:
        return self.ctx.store.execute(
            "SELECT day, bed, up FROM nights ORDER BY day DESC LIMIT ?", (count,)).fetchall()

    def rate(self, rating: int) -> str:
        day = date.today().isoformat()
        if not self.ctx.store.execute("UPDATE nights SET rating = ? WHERE day = ?",
                                      (rating, day)).rowcount:
            return "I have no night logged for today to rate."
        self.rate_until = 0.0
        return f"Noted: {rating} out of 5."

    async def rate_button(self, rating: int):
        """One of the 1-5 buttons under "How did you sleep?" on the sunrise screen."""
        await self.ctx.bus.publish("wakeup", {"ringing": False, "rated": self.rate(int(rating))})

    async def rate_intent(self, match: IntentMatch) -> str | None:
        """A bare "four" counts only right after the briefing asked for it."""
        if not match.groups.get("asked") and time.time() > self.rate_until:
            return None
        said = match.groups["n"].lower()
        return self.rate(RATINGS.get(said) or int(said))

    async def caffeine(self, match: IntentMatch) -> str:
        """Logs a drink with caffeine; warns when it is closer to bedtime than the cut-off."""
        what = match.groups["what"].lower()
        now = datetime.now()
        self.ctx.store.execute("INSERT INTO drinks VALUES (?, ?)", (now.timestamp(), what))
        self.ctx.store.execute("DELETE FROM drinks WHERE at < ?", (now.timestamp() - 30 * 86400,))
        # In the morning the bedtime that counts is tonight's, not the one before today's alarm.
        alarm = self.next_alarm(now if now.hour < PLAN_HOURS[1]
                                else now + timedelta(hours=self.goal_hours()))
        if not alarm:
            return f"Noted, a {what} at {now:%H:%M}."
        bed = alarm - timedelta(hours=self.goal_hours())
        hours = int(self.setting("caffeine_hours"))
        if bed - now < timedelta(hours=hours):
            return (f"Noted. That {what} is less than {hours} hours before your {bed:%H:%M} "
                    "bedtime, so it may keep you up. Maybe make the next one decaf.")
        cut_off = bed - timedelta(hours=hours)
        return f"Noted, a {what} at {now:%H:%M}. Last caffeine today: by {cut_off:%H:%M}."

    def save_latency(self, minutes: int) -> str:
        day = date.today().isoformat()
        if not self.ctx.store.execute("UPDATE nights SET latency = ? WHERE day = ?",
                                      (minutes, day)).rowcount:
            return "I have no night logged for today."
        self.latency_until = 0.0
        return f"Noted: {say_length(minutes * 60)} to fall asleep."

    async def latency_intent(self, match: IntentMatch) -> str | None:
        """ "It took me an hour" or a bare "ten minutes" counts only right after the briefing asked for it."""
        if "fall asleep" not in match.text.lower() and time.time() > self.latency_until:
            return None
        minutes = minutes_said(match.groups["amount"])
        return None if minutes is None else self.save_latency(minutes)

    async def away_intent(self, match: IntentMatch) -> str | None:
        if re.fullmatch(r"\d{1,2}(?:[:.]\d{2})?(?: ?[ap]\.? ?m\.?| o'?clock)?", match.groups["until"].strip().lower()):
            return None  # "until 6" is a time of day, not the 6th
        last = until_day(match.groups["until"], date.today())
        if not last:
            return "Sorry, until when? Say a day like Friday or the 20th."
        self.put("away_until", last.isoformat())
        return (f"Okay, no alarm and no bedtime reminders until you're back; the alarm starts "
                f"again on {last + timedelta(days=1):%A %d %B}.")

    async def back_intent(self, match: IntentMatch) -> str | None:
        if not self.get("away_until"):
            return None
        self.put("away_until", "")
        alarm = self.next_alarm(datetime.now())
        return "Welcome back." + (f" Your next alarm is {alarm:%A} at {alarm:%H:%M}." if alarm else "")

    async def report_intent(self, match: IntentMatch) -> str:
        return weekly_report(self.week(), self.goal_hours()) or (
            "I need at least 3 nights this week for a report.")

    async def good_night(self, match: IntentMatch) -> str:
        self.put("last_active", time.time())
        now = datetime.now()
        if time.time() - self.planned_at >= PLAN_EVERY_SECS:
            await self.plan_tomorrow(now)
        parts = ["Good night."]
        alarm = self.next_alarm(now)
        day = self.morning_after(now)
        if plan := self.plan_words(day):
            parts.append(plan)
        elif alarm:
            soon = alarm.date() <= date.today() + timedelta(days=1)
            parts.append(f"I'll wake you at {alarm:%H:%M}" + ("." if soon else f" on {alarm:%A}."))
        if self.setting("sleep_pc") and await pin_missing(self.ctx.bus, self.ctx.current_request()):
            parts.append(SLEEP)
        elif self.setting("sleep_pc"):
            event = {}
            await self.ctx.bus.publish("may_sleep", event)
            self.sleep_later = bool(event.get("first"))
            parts.append(event.get("first") or f"The PC goes to sleep in {SLEEP_AFTER_SECS} seconds.")
            turn_screens_off()
            if not self.sleep_later:
                self.sleep_pc_in(SLEEP_AFTER_SECS)
        return " ".join(parts)

    async def on_night_shift_over(self, event):
        """Growth is done with its work of the night: now the PC may sleep."""
        if self.sleep_later:
            self.sleep_until = time.time() + SLEEP_LATER_SECS
        self.sleep_later = False
        await self.sleep_when_quiet()

    async def sleep_when_quiet(self):
        """After the night shift, once nobody touched the PC for a while. Somebody who is up again keeps it on."""
        if time.time() < self.sleep_until and seconds_since_input() >= ASLEEP_SECS:
            self.sleep_until = 0.0
            if not self.waking_up():
                await asyncio.to_thread(put_pc_to_sleep)

    def waking_up(self) -> bool:
        """The alarm rings, or is about to: a PC that falls asleep now would only have to wake up again."""
        alarm = self.next_alarm(datetime.now())
        return bool(self.ringing or alarm and alarm - datetime.now() < timedelta(seconds=ASLEEP_SECS))

    async def sleep_now(self, match: IntentMatch) -> str:
        """Only the PC, any time of day: no alarm, no wind-down."""
        self.sleep_pc_in(TEST_SLEEP_AFTER_SECS)
        return f"The PC goes to sleep in {TEST_SLEEP_AFTER_SECS} seconds. Move the mouse to keep it on."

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
        self.new_alarm_time()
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
        self.new_alarm_time()
        await self.schedule_windows_wake()
        return f"I'll wake you at {wake_time} {self.setting('days')}."

    def new_alarm_time(self):
        """After the user changed the alarm: a time that just passed doesn't ring now, and the
        calendar is read again for the new time."""
        self.planned_at = 0.0
        now = datetime.now()
        if wake_moment(now.date(), self.setting("wake_time")) <= now:
            self.put("rang", now.date().isoformat())

    async def skip_tomorrow(self, match: IntentMatch) -> str:
        """Shortly after midnight "tomorrow" is the morning that comes."""
        now = datetime.now()
        day = now.date() if now.hour < PLAN_HOURS[1] else now.date() + timedelta(days=1)
        if not self.alarm_for(day):
            return f"There's no alarm on {day:%A} anyway. Sleep in."
        return self.skip(day)

    def skip(self, day: date) -> str:
        self.put("skip", day.isoformat())
        return f"Okay, no alarm on {day:%A}. Sleep in."

    async def how_did_i_sleep(self, match: IntentMatch) -> str:
        nights = self.nights(7)
        if not nights:
            return "I have no nights yet. I start counting from your next one."
        day, bed, up = nights[0]
        night = "Last night" if day == date.today().isoformat() else (
            f"The last night I logged, before {date.fromisoformat(day):%A %d %B},")
        said = (f"{night} you slept {say_length(up - bed)}, from "
                f"{datetime.fromtimestamp(bed):%H:%M} to {datetime.fromtimestamp(up):%H:%M}.")
        if len(nights) > 1:
            average = sum(up - bed for _, bed, up in nights) / len(nights)
            said += f" Over the last {len(nights)} nights, {say_length(average)} on average."
        return said

    def rated_nights(self) -> list[tuple[float, float, int | None]]:
        return self.ctx.store.execute(
            "SELECT bed, up, rating FROM nights ORDER BY day DESC LIMIT 90").fetchall()

    async def what_helps(self, match: IntentMatch) -> str:
        found = insights(self.rated_nights(), self.goal_hours())
        if found:
            return " ".join(found)
        rated = sum(1 for _, _, rating in self.rated_nights() if rating)
        return (f"I need at least 10 rated nights to see a pattern; I have {rated}. "
                "Rate your sleep each morning, 1 to 5.")

    def sleep_board(self) -> dict | None:
        """The last 7 nights as a report board: hours per night, the average, the debt, the
        bedtimes and, with enough ratings, what goes with the better nights."""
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
        found = insights(self.rated_nights(), self.goal_hours())
        if found:
            cards.append({"kind": "list", "title": "What helps you sleep", "points": found})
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
            Intent(patterns=[r"(?:go to|enter) sleep(?: mode)?",
                             r"put (?:the |my |this )?(?:pc|computer|laptop) to sleep"],
                   handler=self.sleep_now, risk="confirm", confirm_prompt="Put the PC to sleep?",
                   examples=["Put the PC to sleep"]),
            Intent(patterns=[r"(?:just )?(?:five|5|ten|10|a few|some) more minutes(?: please)?"],
                   handler=self.more_minutes, examples=["Five more minutes"]),
            Intent(patterns=[(rf"(?P<asked>rate|rating)(?: (?:my|last night'?s?) sleep| last night)?"
                             rf"(?: (?:a|as|at))? {RATING}(?: out of (?:5|five))?"),
                             (rf"(?:i'?d say |about |maybe |a |it was a )?{RATING}"
                             rf"(?: out of (?:5|five))?(?: please)?")],
                   handler=self.rate_intent, examples=["Rate my sleep 4"]),
            Intent(patterns=[CAFFEINE], handler=self.caffeine, examples=["I just had a coffee"]),
            Intent(patterns=[r"(?P<asked>it took(?: me)?|took me) (?P<amount>.+?)(?: to fall asleep)?",
                             (r"(?P<amount>(?:about |around |maybe )?(?:\w+|\d+) minutes?|"
                             r"(?:about |around )?(?:half an|an|one) hour)")],
                   handler=self.latency_intent, examples=["It took me 10 minutes to fall asleep"]),
            Intent(patterns=[(r"i'?m (?:away|travell?ing|on (?:a )?trip|on holiday|on vacation|"
                             r"not (?:at )?home|out of town)(?: \w+)? (?:until|till|through) (?P<until>.+)"),
                             r"i'?m (?:away|travell?ing|on holiday|on vacation) (?P<until>for .+)",
                             r"(?:pause|stop) (?:the |my )?(?:morning )?alarm (?:until|till) (?P<until>.+)"],
                   handler=self.away_intent, examples=["I'm away until Friday"]),
            Intent(patterns=[r"i'?m (?:back|home)(?: again)?(?: from (?:my |the )?(?:trip|holiday|vacation))?"],
                   handler=self.back_intent, examples=["I'm back"]),
            Intent(patterns=[r"(?:give me |read me |what'?s )?(?:my |the )?(?:weekly )?sleep report",
                             r"how did i sleep this week overall"],
                   handler=self.report_intent, examples=["Sleep report"]),
            Intent(patterns=[r"what helps me sleep(?: better)?",
                             r"(?:any |my )?sleep (?:insights|tips|patterns|advice)"],
                   handler=self.what_helps, examples=["What helps me sleep?"]),
            Intent(patterns=[rf"test {ALARM}", r"test (?:the |my )?alarm(?: clock)?"],
                   handler=self.test_alarm, examples=["Test the alarm"], risk="confirm",
                   confirm_prompt=(f"Test the alarm? The PC goes to sleep in "
                                   f"{TEST_SLEEP_AFTER_SECS} seconds and wakes up to ring.")),
            Intent(patterns=[rf"(?:turn|switch) (?P<switch>on|off) {ALARM}",
                             rf"(?:turn|switch) {ALARM} (?P<switch>on|off)"],
                   handler=self.alarm_on_off, examples=["Turn off the morning alarm"]),
            Intent(patterns=[(rf"(?:set|change|move|put) {ALARM} (?:to|for|at) {CLOCK}"
                             rf"(?: (?P<days>every day|on weekdays|every weekday))?"),
                             (rf"wake me(?: up)? (?:at )?{CLOCK} (?P<days>every (?:morning|day)|each morning|"
                             rf"daily|on weekdays|every weekday)")],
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
                description="The user's nights: bedtime, wake-up, hours slept and their 1-5 "
                            "rating, newest first.",
                input_schema={"type": "object",
                              "properties": {"nights": {"type": "integer", "minimum": 1,
                                                        "maximum": 60, "default": 14}}},
                handler=self.sleep_log_tool,
            ),
            Tool(
                name="rate_sleep",
                description="Save the user's 1-5 rating of last night's sleep.",
                input_schema={"type": "object", "properties": {
                    "rating": {"type": "integer", "minimum": 1, "maximum": 5}},
                    "required": ["rating"]},
                handler=self.rate_sleep_tool,
            ),
            Tool(
                name="log_fall_asleep",
                description="Save how many minutes it took the user to fall asleep last night.",
                input_schema={"type": "object", "properties": {
                    "minutes": {"type": "integer", "minimum": 0, "maximum": 180}},
                    "required": ["minutes"]},
                handler=self.log_fall_asleep_tool,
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
                risk="confirm",
                confirm_prompt="Change your wake-up alarm?",
            ),
        ]

    async def sleep_log_tool(self, args: dict) -> ToolResult:
        rows = self.ctx.store.execute("SELECT day, bed, up, rating FROM nights ORDER BY day DESC "
                                      "LIMIT ?", (int(args.get("nights", 14)),)).fetchall()
        lines = [f"{day}: bed {datetime.fromtimestamp(bed):%a %H:%M}, up "
                 f"{datetime.fromtimestamp(up):%H:%M}, slept {say_length(up - bed)}"
                 + (f", rated {rating}/5" if rating else "") for day, bed, up, rating in rows]
        return ToolResult("\n".join(lines) or "No nights logged yet.")

    async def rate_sleep_tool(self, args: dict) -> ToolResult:
        said = self.rate(int(args["rating"]))
        return ToolResult(said, is_error=said.startswith("I have no"))

    async def log_fall_asleep_tool(self, args: dict) -> ToolResult:
        said = self.save_latency(int(args["minutes"]))
        return ToolResult(said, is_error=said.startswith("I have no"))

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
            alarm = self.next_alarm(datetime.now())
            said.append(self.skip(alarm.date()) if alarm else "There's no alarm to skip.")
        return ToolResult(" ".join(said) or "Nothing changed.")
