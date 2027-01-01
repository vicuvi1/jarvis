"""Desktop Growth room and the night shift. No model tools, no code execution."""
import asyncio
import sys
import time
from datetime import datetime

import psutil

from core.loops import keep_running
from core.plugin import BasePlugin, Intent
from plugins.growth import center, cues, phone_report, source_watch
from plugins.growth.night import RESTS
from plugins.growth.watcher import INTERVAL, Watcher

# What the voice engine says it is doing (bus topic "engine"), as a reason to leave a review for later
SPEECH = {"listening": "you are talking", "thinking": "Jarvis is answering", "speaking": "Jarvis is speaking",
          "loading": "the voice is starting"}
CALL_SECS = 10 * 60  # a phone's live line counts as a call this long, or until it says it ended
BUSY_CPU = 80  # percent, over the last minute
LOW_BATTERY = 20  # percent, and not on the charger
NIGHT_INTERVAL = 5  # seconds between two parts of the night shift
ES_SYSTEM_REQUIRED = 1


def keep_awake():
    """Windows counts its time to sleep from here again; it can still turn the screen off."""
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.kernel32.SetThreadExecutionState(ES_SYSTEM_REQUIRED)


def idle_secs() -> int:
    """Seconds since the last key or mouse movement; 0 where Windows can't be asked."""
    try:
        import ctypes

        class LastInput(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

        last = LastInput(cbSize=ctypes.sizeof(LastInput))
        ctypes.windll.user32.GetLastInputInfo(ctypes.byref(last))
        return max(0, (ctypes.windll.kernel32.GetTickCount() - last.dwTime) // 1000)
    except Exception:  # noqa: BLE001 - not Windows, or no desktop
        return 0


def pc_state() -> str:
    """Why the PC itself should be left alone: a low battery or heavy work. A PC that can't say how its
    battery is (no battery, a headless machine, a sensor that fails) has an unknown one, never a low one."""
    try:
        battery = psutil.sensors_battery()
    except Exception:  # noqa: BLE001 - psutil raises different things per system when there is nothing to read
        battery = None
    if battery is not None and not battery.power_plugged and battery.percent < LOW_BATTERY:
        return "a low battery"
    try:
        return "heavy work" if psutil.cpu_percent(None) > BUSY_CPU else ""
    except Exception:  # noqa: BLE001
        return ""


def online() -> bool:
    """Is any network adapter connected? Nothing is sent to find out; no adapter, or no answer, is "no"."""
    try:
        return any(state.isup for name, state in psutil.net_if_stats().items() if not name.lower().startswith(("lo", "loopback")))
    except Exception:  # noqa: BLE001
        return False


class GrowthPlugin(BasePlugin):
    async def setup(self):
        self.watcher = Watcher(self.ctx)
        self.engine, self.call_until, self.cut_off, self.pc = "idle", 0.0, "", ""
        self.cues, self.cue_seen, self.play_cue = cues.Cues(), None, cues.play
        loop = asyncio.get_running_loop()
        self.watcher.busy = self.busy_with
        self.watcher.pc_facts = self.pc_facts
        self.watcher.wake = lambda: asyncio.run_coroutine_threadsafe(self.tick(), loop)
        self.task = asyncio.create_task(keep_running("Growth", self.tick, INTERVAL))
        self.night = self.watcher.night
        self.night.idle_secs, self.night.pc, self.night_goes_on = idle_secs, self.night_pc, False
        self.night_task = asyncio.create_task(keep_running("Growth at night", self.night_step, NIGHT_INTERVAL))
        self.heard = [self.ctx.bus.subscribe("phone_feedback", self.on_phone_feedback),
                      self.ctx.bus.subscribe("engine", self.on_engine),
                      self.ctx.bus.subscribe("live_call", self.on_live_call),
                      self.ctx.bus.subscribe("live_call_end", self.on_live_call_end),
                      self.ctx.bus.subscribe("growth_report", self.on_growth_report),
                      self.ctx.bus.subscribe("may_sleep", self.on_may_sleep)]

    async def on_growth_report(self, event):
        """The phone app asks for the read-only report (phone_report.py) and gets it in its own dict."""
        if isinstance(event, dict):
            event.update(await asyncio.to_thread(phone_report.report, self.watcher, time.time()))

    def night_pc(self) -> str:
        """Why the PC should be left alone at night: the shift only works on the charger."""
        try:
            battery = psutil.sensors_battery()
        except Exception:  # noqa: BLE001 - nothing to read
            battery = None
        return "the PC runs on its battery" if battery is not None and not battery.power_plugged else self.pc

    async def night_step(self):
        """The night shift's next part (night.py). While it works Windows doesn't fall asleep by itself; when it
        is over the morning plugin hears about it and may put the PC to sleep."""
        going = await self.night.step()
        if going:
            if self.night.waits in ("", RESTS):  # not while it waits for a person, or for the charger
                keep_awake()
        elif self.night_goes_on:
            await self.ctx.bus.publish("night_shift_over")
        self.night_goes_on = going

    async def on_may_sleep(self, event):
        """The user said good night and the PC is about to sleep: Growth works first."""
        if isinstance(event, dict) and await asyncio.to_thread(self.night.good_night):
            self.night_goes_on = True
            event["first"] = "I'll look through my own code first, then the PC goes to sleep."

    async def on_phone_feedback(self, event):
        if isinstance(event, dict):
            self.watcher.phone_feedback(event)

    async def on_engine(self, event):
        if isinstance(event, dict) and event.get("type") == "status":
            self.engine = event.get("value") or "idle"

    async def on_live_call(self, event):
        self.call_until = time.time() + CALL_SECS

    async def on_live_call_end(self, event):
        self.call_until = 0.0

    def busy_with(self, manual=False) -> str:
        """What comes before a review right now, in a few words; "" when nothing does. Speech and calls
        always count, also in the middle of a review. The quiet hours, heavy work and a low battery only
        hold back the reviews Jarvis starts by itself (manual: the owner pressed "Review now")."""
        if self.engine in SPEECH:
            return SPEECH[self.engine]
        if time.time() < self.call_until:
            return "a call"
        if self.cut_off:
            return self.cut_off
        if manual:
            return ""
        quiet_from, quiet_until = self.ctx.settings.get("review_quiet_from"), self.ctx.settings.get("review_quiet_until")
        hour = datetime.now().hour
        if quiet_from != quiet_until and (quiet_from <= hour < quiet_until if quiet_from < quiet_until
                                          else hour >= quiet_from or hour < quiet_until):
            return "quiet hours"
        return self.pc

    async def look_around(self):
        """Once a minute: what a restart would cut off (bus topic "may_close": a phone call, a protocol, a job
        on the screen) and how the PC is. Asked here, never in the middle of a review."""
        event = {"busy": []}
        await self.ctx.bus.publish("may_close", event)
        self.cut_off = str(event["busy"][0])[:80] if event["busy"] else ""
        self.pc = pc_state()

    async def tick(self):
        await asyncio.to_thread(self.watcher.check)
        await self.look_around()
        if restored := await asyncio.to_thread(self.watcher.check_voice):
            await self.ctx.bus.publish("growth_voice_restored", restored)
        await asyncio.to_thread(self.watcher.beat)
        await asyncio.to_thread(self.watcher.look_at_source)
        await asyncio.to_thread(self.watcher.review)
        await asyncio.to_thread(self.watcher.more)
        await self.cue()

    async def cue(self):
        """At most one small sound for what Growth just reached (cues.py), only when the owner switched them on.
        Whatever goes wrong here stays here: a sound must never stop the minute timer."""
        try:
            settings = {name: self.ctx.settings.get(name) for name in cues.SETTINGS}
            if not settings["cues"]:
                self.cue_seen = None
                return
            events, self.cue_seen = await asyncio.to_thread(cues.new_events, self.ctx.store, self.cue_seen)
            facts = {"engine": self.engine, "call": time.time() < self.call_until or bool(self.cut_off),
                     "private": self.ctx.is_private(), "locked": cues.locked(), "route": cues.route()}
            name = self.cues.due(events, time.time(), facts, settings, datetime.now().hour) if events else None
            if name:
                await asyncio.to_thread(self.play_cue, cues.tone(name, settings["cue_volume"]), cues.RATE)
        except Exception as error:  # noqa: BLE001
            self.ctx.log.warning("Growth could not play a cue (%s).", type(error).__name__)

    def pc_facts(self, now) -> dict:
        """How the PC is, for the schedule (planner.py). Only what was observed: what can't be known is None
        or the careful answer, never a guess that would let more happen. Reads the store; changes nothing."""
        try:
            battery, known = psutil.sensors_battery(), True
        except Exception:  # noqa: BLE001
            battery, known = None, False
        memory, disk = psutil.virtual_memory(), psutil.disk_usage(str(center.FOLDER.anchor or "/"))
        digest, since = source_watch.pending(self.ctx.store)
        return {"source_digest": digest, "digest_since": since, "idle_secs": idle_secs(),
                "on_ac": (battery.power_plugged if battery is not None else True) if known else None,
                "mic": self.engine in SPEECH, "call": time.time() < self.call_until, "locked": cues.locked(),
                "online": online(), "cpu": psutil.cpu_percent(None), "free_memory_mb": memory.available // 2**20,
                "free_disk_mb": disk.free // 2**20, "new_evidence": self.watcher.new_evidence(),
                "private": self.ctx.is_private(), "active_ms_today": self.watcher.active_today(now)}

    def unsubscribe(self):
        """Growth no longer hears the bus (it was switched off or is closing)."""
        for stop in getattr(self, "heard", []):
            stop()
        self.heard = []

    async def teardown(self):
        self.unsubscribe()
        if hasattr(self, "task"):
            self.task.cancel()
            self.night_task.cancel()
            await asyncio.gather(self.task, self.night_task, return_exceptions=True)
            with self.watcher.lock:
                self.watcher.closed = True

    def intents(self):
        return [Intent([r"(?:open|show) (?:the )?growth(?: room)?", r"how are you growing"],
                       self.open_room, examples=["Open Growth"], priority=10),
                Intent([r"stop growing"], self.stop, examples=["Stop growing"]),
                Intent([r"what did (?:growth|you) (?:find|do|fix) (?:last night|tonight|while i (?:slept|was (?:asleep|sleeping)))",
                        r"how did the night shift go"], self.last_night, examples=["What did Growth find last night?"])]

    def local(self):
        return not self.ctx.is_private() and self.ctx.current_request().get("channel") not in (
            "telegram", "phone")

    async def open_room(self, match):
        if not self.local():
            return "Growth is available on the desktop outside private chat."
        await self.ctx.bus.publish("open_growth")
        return "Here's Growth."

    async def last_night(self, match):
        if self.ctx.is_private():
            return "Growth is paused in private chat."
        if self.night.run():
            return "I'm still looking through my code."
        words = await asyncio.to_thread(self.night.words)
        return words or "I haven't worked at night yet. You can switch that on in Growth."

    async def stop(self, match):
        if not self.local():
            return "Use the Growth switch on the desktop."
        await asyncio.to_thread(self.watcher.page, "toggle", False)
        await self.ctx.bus.publish("growth_stopped")
        return "Growth is off."
