"""Why a call to an outside service or app failed, as a short stable code.

Each code has one short sentence to say, one recovery step and one action for the window
(`ui/app.py` shows it). The provider's own error text, email addresses and tokens never go
into these messages or the logs: a plugin turns the provider's structured data (HTTP status,
error reason) into a code and says only the code's sentences.
"""
import re
from dataclasses import dataclass

from core.plugin import ToolResult


@dataclass(frozen=True)
class Reason:
    say: str
    fix: str
    action: str = ""
    transient: bool = False


# Actions the window knows: "connect" opens the Connect panel for that plugin, "retry" asks
# again, "" shows nothing to press.
REASONS = {
    "not_set_up": Reason("{service} isn't set up yet.", "Set it up under Connect in Jarvis settings.",
                         "connect"),
    "sign_in_needed": Reason("{service} needs you to sign in.",
                             "Press Connect in Jarvis and sign in.", "connect"),
    "sign_in_pending": Reason("I opened the {service} sign-in in your browser.",
                              "Finish it there, then ask me again."),
    "sign_in_cancelled": Reason("The {service} sign-in didn't finish.",
                                "Press Connect in Jarvis to try again.", "connect"),
    "permission_denied": Reason("{service} didn't give Jarvis permission for that.",
                                "Press Connect in Jarvis and allow access.", "connect"),
    "rate_limited": Reason("{service} asked Jarvis to slow down.", "Try again in a minute.",
                           "retry", transient=True),
    "timeout": Reason("{service} took too long to answer.", "Try again in a moment.", "retry",
                      transient=True),
    "offline": Reason("I can't reach {service}.", "Check the internet connection, then try again.",
                      "retry", transient=True),
    "service_down": Reason("{service} is having problems right now.", "Try again later.", "retry",
                           transient=True),
    "bad_answer": Reason("{service} sent an answer I couldn't read.", "Try again later.", "retry",
                         transient=True),
    "not_found": Reason("{service} couldn't find that item.", "Ask me to look it up again."),
    "refused": Reason("{service} refused that request.", "Check what you asked for, then try again."),
    "unknown_outcome": Reason("I couldn't tell whether {service} got it.",
                              "Nothing was repeated. Check before trying again."),
    "stale": Reason("{service} isn't answering, so this is from earlier ({age} ago).",
                    "Ask again later for a fresh one.", "retry"),
    "no_location": Reason("I don't know your city yet.", "Say: my city is, and its name.",
                          "connect"),
    "unknown_place": Reason("I couldn't find a place called {place}.",
                            "Check the spelling, or add the country."),
    "ambiguous_location": Reason("There's more than one {place}: {options}.",
                                 "Say which one, with its country."),
    "unknown_app": Reason("I don't know an app called {name}.",
                          "Say its name as the Start menu shows it."),
    "not_open": Reason("{name} isn't open.", "Say its name as its window shows it."),
    "launch_failed": Reason("Windows couldn't start {name}.",
                            "Check that it is still installed, then try again."),
    "not_verified": Reason("{name} was started, but no window showed up yet.",
                           "Look for it in the taskbar."),
}
# About a whole account (Google), not one of its services: said with the account's name.
ACCOUNT_REASONS = {"not_set_up", "sign_in_needed", "sign_in_pending", "sign_in_cancelled"}


def explain(code: str, **names) -> str:
    """The sentence to say and the recovery step, e.g. "Gmail took too long to answer. Try
    again in a moment." """
    reason = REASONS[code]
    text = f"{reason.say.format(**names)} {reason.fix.format(**names)}"
    return text[0].upper() + text[1:]


def _pattern(reason: Reason) -> re.Pattern:
    words = re.split(r"(\{\w+\})", f"{reason.say} {reason.fix}")
    text = "".join(".+?" if re.fullmatch(r"\{\w+\}", word) else re.escape(word) for word in words)
    return re.compile(text, re.IGNORECASE | re.DOTALL)


PATTERNS = {code: _pattern(reason) for code, reason in REASONS.items()}


def code_of(text: str) -> str:
    """The code of a sentence explain() made (a tool's error text as the window gets it), or ""
    for any other text. Lets the window offer the code's one recovery step."""
    text = text.strip()
    return next((code for code, pattern in PATTERNS.items() if pattern.fullmatch(text)), "")


def failure(code: str, *, transient: bool | None = None, **names) -> ToolResult:
    """A failed tool result with its stable code. transient: may be tried again (only reads
    should say so: for the action journal, transient means it may have happened)."""
    reason = REASONS[code]
    return ToolResult(explain(code, **names), is_error=True, reason=code,
                      transient=reason.transient if transient is None else transient)


def log_status(result: ToolResult) -> str:
    """The tool log's status: errors, empty answers and unverified results are counted apart."""
    if result.is_error:
        return "error"
    if result.empty:
        return "empty"
    return "unverified" if result.reason == "not_verified" else "ok"
