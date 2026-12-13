"""Turn provider errors into a screen message and a short spoken explanation."""
import anthropic
from pipecat.utils.errors import ErrorCategory

KEY_REJECTED = ("Claude rejected the API key. Check ANTHROPIC_API_KEY "
                "(setx ANTHROPIC_API_KEY \"sk-ant-...\") and restart Jarvis.")
NO_CREDIT = "Your Anthropic account is out of credit. Add credit at console.anthropic.com."
OTHER_KEY_REJECTED = ("{name} rejected its API key. Remove it and add it again in the settings, "
                      "under AI that answers.")
OTHER_NO_CREDIT = "Your {name} account is out of credit."
OTHER_UNREACHABLE = "{name} isn't answering properly. Details are on screen."
CLAUDE_UNREACHABLE = "I can't reach Claude right now. Please try again in a moment."
OFFLINE = "I'm offline. Timers, volume, routines and other instant commands still work."


def describe_error(frame, provider, from_llm):
    offline = (frame.category is ErrorCategory.CONNECTIVITY
               or isinstance(frame.exception, anthropic.APIConnectionError))
    if not from_llm:
        return str(frame.error), "", offline
    auth = frame.category in (ErrorCategory.AUTHENTICATION, ErrorCategory.AUTHORIZATION)
    if provider:
        name = provider["name"]
        if auth:
            return OTHER_KEY_REJECTED.format(name=name), f"{name} rejected its API key.", offline
        if frame.category is ErrorCategory.QUOTA:
            message = OTHER_NO_CREDIT.format(name=name)
            return message, message, offline
        return f"{name}: {frame.error}", OTHER_UNREACHABLE.format(name=name), offline
    if offline:
        return OFFLINE, OFFLINE, True
    if auth:
        return KEY_REJECTED, "Claude rejected my API key. Details are on screen.", False
    if frame.category is ErrorCategory.QUOTA:
        return NO_CREDIT, "Your Anthropic account is out of credit.", False
    return str(frame.error), CLAUDE_UNREACHABLE, False
