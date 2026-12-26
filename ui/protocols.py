"""The Protocols page: make, change, try and start protocols (plugins/protocols).

A click in the window is the yes that voice asks for. Steps that send, delete or pay still ask.
"""
import asyncio
import itertools
import time
from datetime import datetime

from loguru import logger

from core.schedule import next_due
from core.work import step_title
from plugins.protocols import templates, triggers
from plugins.protocols.hands import CantDo, pick_spot
from plugins.protocols.recorder import Recorder
from plugins.protocols.steps import NOT_A_STEP, STEP_ANYWAY

NOT_READY = "Jarvis is still starting, or the protocols plugin is off."
POINT_AT_IT = "Point at the spot and press Control."
RECORDING = "Recording. Do it once, then come back to my window."
RUNS_ON_CARD = 3
WINDOW_GONE_SECS = 0.6
TRY_TIMEOUT_SECS = 150


class ProtocolPage:
    def __init__(self, app):
        self.app = app

    @property
    def plugin(self):
        return self.app.plugin("protocols")

    def all(self, error: str = "", message: str = "") -> dict:
        plugin = self.plugin
        if not plugin:
            return {"protocols": [], "running": False, "error": NOT_READY, "message": "",
                    "tools": {}, "sources": {}, "templates": []}
        return {"protocols": [one | {"when": self.when(one), "next": self.next_run(one),
                                     "runs": [{key: run[key] for key in ("started", "status", "test", "report")}
                                              for run in plugin.runs(one["id"], RUNS_ON_CARD)]}
                              for one in plugin.all()],
                "running": plugin.is_running(), "error": error, "message": message,
                "tools": self.step_tools(), "sources": triggers.SOURCES,
                "templates": [{"key": key, "title": one["title"],
                               "description": one["description"]}
                              for key, one in templates.all_templates().items()]}

    @staticmethod
    def next_run(protocol: dict) -> float | None:
        """When its schedules start it next, as a timestamp."""
        now = datetime.now()
        found = [next_due(int(trigger["at"][:2]) * 60 + int(trigger["at"][3:]), trigger["days"], now)
                 for trigger in protocol["triggers"] if trigger["kind"] == "schedule"]
        return min((moment.timestamp() for moment in found if moment), default=None)

    def copy(self, number: int) -> dict:
        """The same steps under a new name, without what starts it by itself."""
        def make(plugin):
            old = next((one for one in plugin.all() if one["id"] == number), None)
            if not old:
                raise CantDo("That protocol is gone.")
            names = {one["name"] for one in plugin.all()}
            base = old["name"][:32]
            name = next(f"{base} {count}" for count in itertools.count(2) if f"{base} {count}" not in names)
            plugin.save(name, old["steps"], None, {"inputs": old["inputs"], "on_error": old["on_error"], "triggers": []},
                        note=f"copy of {old['name']}")
            return f"Copied as “{name}”."

        return self.change(make)

    @staticmethod
    def when(protocol: dict) -> list[str]:
        """What starts it besides its name, in plain words, for its card."""
        said = [f"“{phrase}”" for trigger in protocol["triggers"] if trigger["kind"] == "voice"
                for phrase in trigger["phrases"][1:]]
        return said + [triggers.schedule_text(trigger) if trigger["kind"] == "schedule"
                       else triggers.event_text(trigger)
                       for trigger in protocol["triggers"] if trigger["kind"] != "voice"]

    def step_tools(self) -> dict[str, str]:
        """The tools a "Use a Jarvis tool" step can choose, full name -> plain words."""
        tools = self.plugin.ctx.agent_tools() if self.plugin.ctx.agent_tools else {}
        return {name: f"{step_title(name)} ({'asks you first' if tool.risk != 'safe' else name})"
                for name, tool in sorted(tools.items())
                if not name.startswith(NOT_A_STEP) or name in STEP_ANYWAY}

    def save(self, number: int | None, name: str, steps: list[dict],
             triggers_: list[dict] | None = None) -> dict:
        extra = {"triggers": triggers_} if triggers_ is not None else None
        return self.change(lambda plugin: plugin.save(name, steps, number, extra,
                                                      note="changed on the page"))

    def test_run(self, name: str) -> dict:
        """Only reads run for real; what it would do outward is written down (History)."""
        async def start(plugin):
            return plugin.start(name, "window", test=True)

        return self.change(lambda plugin: self.app.engine.run(start(plugin)))

    def history(self, number: int) -> dict:
        plugin = self.plugin
        return {"runs": plugin.runs(number) if plugin else [], "error": "" if plugin else NOT_READY}

    def versions(self, number: int) -> dict:
        plugin = self.plugin
        return {"versions": plugin.versions(number) if plugin else [],
                "error": "" if plugin else NOT_READY}

    def restore(self, number: int, version: int) -> dict:
        return self.change(lambda plugin: plugin.restore(number, version)
                           or f"Version {version} is back.")

    def add_template(self, key: str) -> dict:
        """The click is the yes the voice tool asks for."""
        plugin = self.plugin
        if not plugin:
            return self.all()
        result = self.app.engine.run(plugin.add_template_tool({"template": key}))
        return self.all(error=result.content if result.is_error else "",
                        message="" if result.is_error else result.content)

    def delete(self, number: int) -> dict:
        return self.change(lambda plugin: plugin.delete(number))

    def run(self, name: str) -> dict:
        async def start(plugin):
            return plugin.start(name)

        return self.change(lambda plugin: self.app.engine.run(start(plugin)))

    def change(self, action) -> dict:
        if not self.plugin:
            return self.all()
        try:
            return self.all(message=action(self.plugin) or "")
        except CantDo as problem:
            return self.all(error=str(problem))

    def try_step(self, step: dict) -> dict:
        """Do one step now. Jarvis's own window goes away first when the step needs the app
        behind it."""
        if not self.plugin:
            return {"error": NOT_READY}
        if step.get("do") in ("type", "keys", "arrange"):
            self.app.window.minimize()
            time.sleep(WINDOW_GONE_SECS)
        try:
            problem = self.app.engine.run(self.plugin.try_step(step), timeout=TRY_TIMEOUT_SECS)
        except Exception as error:  # noqa: BLE001
            logger.warning(f"Trying a protocol step failed: {type(error).__name__}")
            problem = "Something went wrong."
        if problem:
            self.app.show_window()  # it is told on the page
        return {"error": problem or ""}

    def pick(self) -> dict:
        """The user points at the spot to click. Jarvis's window makes room for it."""
        try:
            self.make_room(POINT_AT_IT)
            spot = pick_spot()
            return {"spot": spot, "error": "" if spot else "No spot chosen."}
        except CantDo as problem:
            return {"spot": None, "error": str(problem)}
        finally:
            self.app.show_window()

    def record(self) -> dict:
        """The user does it once. Coming back to Jarvis's window ends the recording."""
        if not self.plugin:
            return {"steps": [], "notes": [], "error": NOT_READY}
        if self.plugin.is_running():
            return {"steps": [], "notes": [], "error": "A protocol is running."}
        own_keys = {f"ctrl+{digit}" for digit in (
            "1", self.app.settings.get("dictation_key"), self.app.settings.get("explain_key"),
            self.app.settings.get("stop_key"))}
        try:
            self.make_room(RECORDING)
            recorded = Recorder(own_keys).run()
            return {**recorded, "error": "" if recorded["steps"] else "Nothing was recorded."}
        except Exception as error:  # noqa: BLE001
            logger.warning(f"Recording a protocol failed: {type(error).__name__}")
            return {"steps": [], "notes": [], "error": "The recording didn't work."}
        finally:
            self.app.show_window()

    def make_room(self, what_to_do: str):
        self.app.window.minimize()
        asyncio.run_coroutine_threadsafe(
            self.app.manager.bus.publish("announce", what_to_do), self.app.engine.loop)
