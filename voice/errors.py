"""Turn provider errors into a screen message and a short spoken explanation."""

import anthropic
from pipecat.utils.errors import ErrorCategory

from core.privacy import SECRET

KEY_REJECTED = ("Claude rejected the API key. Paste a new one in the settings, under "
                "AI that answers.")
NO_CREDIT = "Your Anthropic account is out of credit. Add credit at console.anthropic.com."
OTHER_KEY_REJECTED = ("{name} rejected its API key. Remove it and add it again in the settings, "
                      "under AI that answers.")
OTHER_NO_CREDIT = "Your {name} account is out of credit."
OTHER_UNREACHABLE = "{name} isn't answering properly. Details are on screen."
CLAUDE_UNREACHABLE = "I can't reach Claude right now. Please try again in a moment."
VOICE_SILENT = "The voice couldn't say that. The answer is here to read."
OFFLINE = "I'm offline. Timers, volume, routines and other instant commands still work."


SHOWN_CHARS = 160


def plain_error(text: str) -> str:
    """An error's own text as the window may show it: its last line only (no traceback or
    file paths), without anything that looks like a key or token, at most SHOWN_CHARS."""
    lines = [line.strip() for line in str(text).splitlines() if line.strip()]
    if not lines:
        return "Something went wrong."
    line = lines[-1] if lines[0].startswith("Traceback") else lines[0]
    line = SECRET.sub("[hidden]", line)
    return line if len(line) <= SHOWN_CHARS else line[:SHOWN_CHARS - 1].rstrip() + "…"


def describe_error(frame, provider, from_llm):
    offline = (frame.category is ErrorCategory.CONNECTIVITY
               or isinstance(frame.exception, anthropic.APIConnectionError))
    if not from_llm:
        silent = "completed with no audio" in str(frame.error)  # Pipecat's words for it
        return VOICE_SILENT if silent else plain_error(frame.error), "", offline
    auth = frame.category in (ErrorCategory.AUTHENTICATION, ErrorCategory.AUTHORIZATION)
    if provider:
        name = provider["name"]
        if auth:
            return OTHER_KEY_REJECTED.format(name=name), f"{name} rejected its API key.", offline
        if frame.category is ErrorCategory.QUOTA:
            message = OTHER_NO_CREDIT.format(name=name)
            return message, message, offline
        return f"{name}: {plain_error(frame.error)}", OTHER_UNREACHABLE.format(name=name), offline
    if offline:
        return OFFLINE, OFFLINE, True
    if auth:
        return KEY_REJECTED, "Claude rejected my API key. Details are on screen.", False
    if frame.category is ErrorCategory.QUOTA:
        return NO_CREDIT, "Your Anthropic account is out of credit.", False
    return plain_error(frame.error), CLAUDE_UNREACHABLE, False
