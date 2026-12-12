"""The Protocols page: make, change, try and start protocols (plugins/protocols).

A click in the window is the yes that voice asks for. Steps that send, delete or pay still ask.
"""
import asyncio
import time

from loguru import logger

from plugins.protocols.hands import CantDo, pick_spot
from plugins.protocols.recorder import Recorder

NOT_READY = "Jarvis is still starting, or the protocols plugin is off."
POINT_AT_IT = "Point at the spot and press Control."
RECORDING = "Recording. Do it once, then come back to my window."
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
            return {"protocols": [], "running": False, "error": NOT_READY, "message": ""}
        return {"protocols": plugin.all(), "running": plugin.is_running(), "error": error,
                "message": message}

    def save(self, number: int | None, name: str, steps: list[dict]) -> dict:
        return self.change(lambda plugin: plugin.save(name, steps, number))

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
        return {"error": problem or ""}

    def pick(self) -> dict:
        """The user points at the spot to click. Jarvis's window makes room for it."""
        self.make_room(POINT_AT_IT)
        try:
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
            "1", self.app.settings.get("dictation_key"), self.app.settings.get("explain_key"))}
        self.make_room(RECORDING)
        try:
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
