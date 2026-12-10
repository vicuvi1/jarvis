"""Zero-LLM intent router: answers what a plugin intent matches, without calling Claude."""
from dataclasses import dataclass

from brain.confirm import ConfirmGate, PendingAction
from core.plugin_manager import PluginManager

CONFIRM_INTENT_PROMPT = "Should I do that? Say yes or no."


@dataclass
class RouterReply:
    """What to say. needs_confirmation: the action waits in the confirm gate for a yes."""

    text: str
    needs_confirmation: bool = False


class Router:
    """Matches a sentence against every loaded plugin intent."""

    def __init__(self, manager: PluginManager, confirm: ConfirmGate):
        self.manager = manager
        self.confirm = confirm

    async def answer(self, text: str) -> RouterReply | None:
        """The reply for a matching intent, or None when Claude should answer."""
        found = self.manager.match(text)
        if not found:
            return None
        info, intent, match = found
        if intent.risk == "confirm":
            self.confirm.ask(PendingAction(
                prompt=CONFIRM_INTENT_PROMPT,
                run=lambda: self.manager.run_intent(info, intent, match),
                from_tool=False,
            ))
            return RouterReply(CONFIRM_INTENT_PROMPT, needs_confirmation=True)
        return RouterReply(await self.manager.run_intent(info, intent, match))
