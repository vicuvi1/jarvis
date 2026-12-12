"""Zero-LLM intent router: answers what a plugin intent matches, without calling Claude."""
import re
from dataclasses import dataclass

from brain.confirm import ConfirmGate, PendingAction
from core.plugin_manager import PluginManager

CONFIRM_INTENT_PROMPT = "Should I do that? Say yes or no."

# Words speech recognition heard instead of the real one, taken from the user's recordings.
# Only tried when the sentence as heard matches no intent, and the fixed sentence must then
# match an intent completely, so a real "send" or "still" elsewhere is never changed.
SOUND_ALIKES = {
    "chime": "time",
    "send": "set",
    "stove": "stop",
    "still": "stop",
    "opens": "open",
    "opened": "open",
}
SOUND_ALIKE_WORDS = re.compile(r"\b(" + "|".join(SOUND_ALIKES) + r")\b", re.IGNORECASE)


def fix_sound_alikes(text: str) -> str:
    """ "What chime is it?" -> "What time is it?"."""
    return SOUND_ALIKE_WORDS.sub(lambda word: SOUND_ALIKES[word[0].lower()], text)


@dataclass
class RouterReply:
    """What to say. needs_confirmation: the action waits in the confirm gate for a yes."""

    text: str
    needs_confirmation: bool = False
    plugin: str = ""


class Router:
    """Matches a sentence against every loaded plugin intent."""

    def __init__(self, manager: PluginManager, confirm: ConfirmGate):
        self.manager = manager
        self.confirm = confirm

    async def answer(self, text: str) -> RouterReply | None:
        """The reply for a matching intent, or None when Claude should answer (no intent
        matched, or the intent's handler returned None: "that's not for me after all")."""
        found = self.manager.match(text) or self.manager.match(fix_sound_alikes(text))
        if not found:
            return None
        info, intent, match = found
        if intent.risk == "confirm":
            prompt = CONFIRM_INTENT_PROMPT
            if intent.confirm_prompt:
                groups = {key: value or "" for key, value in match.groups.items()}
                prompt = f"{intent.confirm_prompt.format(**groups)} Say yes or no."
            self.confirm.ask(PendingAction(
                prompt=prompt,
                run=lambda: self.manager.run_intent(info, intent, match),
                from_tool=False,
            ))
            return RouterReply(prompt, needs_confirmation=True, plugin=info.name)
        reply = await self.manager.run_intent(info, intent, match)
        return None if reply is None else RouterReply(reply, plugin=info.name)
