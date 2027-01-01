"""Words from the phone that reached the PC late: Telegram keeps them for a day while the PC is off or asleep.
"Turn off the lights" from last night must not run this morning, so only a question is still answered, and
that answer may look things up but do nothing (Router.answer, the tool bridge and the hub check "late")."""
import re

LATE_SECS = 10 * 60
NOT_NOW = ("This message reached the PC long after it was sent, so nothing is done for it any more. Answer what "
           "was asked, and tell the user to send it again if this should still be done.")
# "Can you turn off the lights?" is a command, so a question mark alone says nothing.
ASKS = re.compile(
    r"(?:(?:hey|hi|hello|ok|okay|so|and|please|jarvis|salut|bună|buna|te rog)\b[\s,.!]*)*"
    r"(?:what|who|whose|whom|when|where|why|which|how|is|are|am|was|were|do|does|did|has|have|tell me|explain|"
    r"can you (?:tell me|explain)|"
    r"ce|cine|când|cand|unde|cum|cât|cat|câte|cate|câți|cati|câtă|cata|care|de ce|este|e|sunt|am|ai|are|"
    r"spune-mi|spune mi|explică|explica|explică-mi|explica-mi)(?:['’]|\b(?!-))", re.IGNORECASE)


def only_asks(text: str) -> bool:
    """The user wants to know something. In doubt it isn't a question: then it isn't done, and they are told."""
    return bool(ASKS.match(text.strip()))
