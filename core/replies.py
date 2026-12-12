"""A reply has two parts: what Jarvis says out loud, and what it only shows in the window.

Claude puts a line with only --- between them (see VOICE_SYSTEM_PROMPT). When it forgets, the
written part starts at the first line that looks like a table, heading, list or code, because
those make no sense when they are read out loud.
"""
import re

WRITTEN_STARTS = re.compile(
    r"(?:^|\n)[ \t]*(?:-{3,}[ \t]*(?:\n|$)|(?=\||#{1,6} |```|[-*•] |\d{1,2}\. ))")
# The beginning of a line that could still become the start of a written part.
UNDECIDED = re.compile(r"(?:^|\n)[ \t]*(?:-+|#+|`+|[*•]|\d{1,2}\.?)?[ \t]*$")


def split_reply(text: str) -> tuple[str, str | None]:
    """(spoken part, written part). The written part is None when there isn't one."""
    start = WRITTEN_STARTS.search(text)
    if not start:
        return text, None
    return text[:start.start()], text[start.end():]


def spoken_part(text: str) -> str:
    return split_reply(text)[0]


def sure_length(text: str) -> int:
    """How much of an unfinished reply is spoken for certain, whatever comes next."""
    tail = UNDECIDED.search(text)
    return tail.start() if tail else len(text)
