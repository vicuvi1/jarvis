"""Stage: switches the window to the big screen (the hologram) and back, by voice."""
import re

from core.plugin import BasePlugin, Intent, IntentMatch

PLEASE = r"(?: please)?"
SCREEN = r"(?:the )?(?:big screen|full ?screen|hologram|hud)(?: mode| view)?"
BARE = re.compile(r"(?:go )?back to normal(?: please)?", re.IGNORECASE)


class StagePlugin(BasePlugin):
    """ "Big screen" and "back to normal": the window does the rest (bus topic "stage")."""

    def intents(self) -> list[Intent]:
        return [
            Intent(patterns=[rf"(?:go |switch to |open )?{SCREEN}{PLEASE}",
                             rf"(?:go|make it) (?:big|full ?screen){PLEASE}"],
                   handler=self.go_big, quick=True, examples=["Big screen", "Hologram mode"]),
            Intent(patterns=[rf"(?:go )?back to (?:the )?normal(?: window| view| screen)?{PLEASE}",
                             rf"(?:exit|leave|close) {SCREEN}{PLEASE}",
                             rf"small screen{PLEASE}"],
                   handler=self.go_small, quick=True, examples=["Back to normal"]),
        ]

    async def go_big(self, match: IntentMatch) -> str:
        await self.ctx.bus.publish("stage", True)
        return "Going big."

    async def go_small(self, match: IntentMatch) -> str | None:
        """Just "back to normal" while Work, Study or Night mode is on ends that mode (bus topic
        "mode", as the modes plugin does), not the big screen."""
        mode = self.ctx.settings.app_settings.get("mode")
        if mode and mode != "normal" and BARE.fullmatch(match.text.strip().rstrip(".!?,")):
            event = {"name": "normal", "done": False}
            await self.ctx.bus.publish("mode", event)
            return "Back to normal." if event["done"] else None
        await self.ctx.bus.publish("stage", False)
        return "Back to normal."
