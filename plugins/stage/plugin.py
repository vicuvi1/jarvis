"""Stage: switches the window to the big screen (the hologram) and back, by voice."""
from core.plugin import BasePlugin, Intent, IntentMatch

PLEASE = r"(?: please)?"
SCREEN = r"(?:the )?(?:big screen|full ?screen|hologram|hud)(?: mode| view)?"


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

    async def go_small(self, match: IntentMatch) -> str:
        await self.ctx.bus.publish("stage", False)
        return "Back to normal."
