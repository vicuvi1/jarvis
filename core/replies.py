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


SOURCE_LINE = re.compile(r"^- (.+) — (https://\S+)$", re.MULTILINE)


def listed_sources(result: str) -> list[dict]:
    """The pages a web tool names at its end ("- title — url", plugins/web sources_text)."""
    listed = result.rpartition("\nSources:\n")[2] if "\nSources:\n" in result else ""
    return [{"title": title[:120], "url": url} for title, url in SOURCE_LINE.findall(listed)]


# The last line of a written part may offer what the user could say next: "Next: Book it | Compare
# hotels". The window draws buttons from it (ui/web/answer.js, the same rule); nobody else needs it.
NEXT_STEPS = re.compile(r"\n+[ \t]*Next: *([^\n]+?)[ \t]*\s*$")


def without_next_steps(text: str) -> str:
    _spoken, written = split_reply(text)
    return NEXT_STEPS.sub("", text) if written else text
