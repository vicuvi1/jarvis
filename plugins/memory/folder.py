"""The memory as a Markdown file in a folder the user picks: their Obsidian vault or a Google
Drive folder. Jarvis writes "About me.md" there; the user can edit it in Obsidian, and Jarvis
takes their edits back the next time it looks (once a minute and after each change).

Facts that look like a password, key or card number stay only on this PC: they are never
written to the file, and an edit of the file never removes them.

The bridge from the other notes: a line the user marks with #jarvis anywhere in their vault is
offered as a memory (tagged_notes). Jarvis only reads those notes and never changes them.
"""
import os
import re
from datetime import datetime
from pathlib import Path

FILE_NAME = "About me.md"
JARVIS_FOLDER = "Jarvis"
MAX_FACTS = 500
MAX_NOTE_BYTES = 2 * 1024 * 1024
# "#jarvis", but not "#jarvis-ideas", "#jarvis/todo" or the end of a web address
TAG = re.compile(r"(?<![\w/#])#jarvis(?![\w/-])", re.IGNORECASE)
LINE_START = re.compile(r"^\s*(?:[-*]\s+(?:\[[ x]\]\s+)?|#+\s+|>\s*)")
SECRET = re.compile(
    r"\b(password|passcode|api[ _-]?key|access token|secret key|pin code|otp)\b|"
    r"\b(?:pin|code)\b\D{0,15}\d{4,}|sk-[\w-]{12,}|(?:\d[ -]?){13,19}", re.IGNORECASE)
HEADER = (
    "# About me\n\n"
    "What Jarvis remembers about you, one fact per line. You can add, change or delete lines "
    "that start with \"- \": Jarvis reads them back within a minute. A file without any such "
    "line changes nothing: to clear the memory, say \"forget everything\". Passwords, keys and "
    "card numbers are never written here. In any other note of this vault, put #jarvis on a "
    "line and Jarvis asks whether to remember it.\n\n"
)


def looks_secret(text: str) -> bool:
    return bool(SECRET.search(text))


def memory_file(folder: str) -> Path | None:
    """The file in the chosen folder, or None when no folder is set or it can't be reached
    (Google Drive not running). The folder itself is made when its parent exists."""
    if not folder or not os.path.isabs(folder):
        return None
    path = Path(folder)
    if not path.is_dir():
        if not path.parent.is_dir():
            return None
        path.mkdir()
    return path / FILE_NAME


def as_markdown(facts: list[str], now: float) -> str:
    stamp = datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M")
    lines = [f"- {fact}" for fact in facts if not looks_secret(fact)]
    return f"---\nupdated: {stamp}\n---\n{HEADER}" + "\n".join(lines) + "\n"


def facts_in(markdown: str, max_length: int) -> list[str]:
    """The "- " lines of the file, cleaned, without duplicates."""
    found, seen = [], set()
    for line in markdown.splitlines():
        match = re.fullmatch(r"\s*[-*]\s+(?:\[[ x]\]\s+)?(.+?)\s*", line)
        if not match:
            continue
        fact = match[1].rstrip(".")
        if fact and len(fact) <= max_length and fact.lower() not in seen:
            seen.add(fact.lower())
            found.append(fact)
    return found[:MAX_FACTS]


def tagged_facts(markdown: str, max_length: int) -> list[str]:
    """What a note offers Jarvis: every line with #jarvis, without the tag. When the tag stands
    alone on a line it means the whole note: every "- " line of it."""
    lines = markdown.splitlines()
    if any(TAG.fullmatch(line.strip()) for line in lines):
        return facts_in(TAG.sub("", markdown), max_length)
    found, seen = [], set()
    for line in lines:
        if not TAG.search(line):
            continue
        fact = " ".join(LINE_START.sub("", TAG.sub("", line)).split()).rstrip(".")
        if fact and len(fact) <= max_length and fact.lower() not in seen:
            seen.add(fact.lower())
            found.append(fact)
    return found


def tagged_notes(vault: str, since: float, max_length: int) -> tuple[list[str], float]:
    """The tagged lines of every note in the vault that changed after `since`, and the time of
    the newest change seen. Jarvis's own file and hidden folders (.obsidian, .trash) are left out."""
    found, newest = [], since
    if not vault or not os.path.isabs(vault) or not os.path.isdir(vault):
        return found, newest
    for place, folders, files in os.walk(vault):
        folders[:] = [name for name in folders if not name.startswith(".")]
        for name in files:
            if not name.lower().endswith(".md") or name == FILE_NAME:
                continue
            path = Path(place, name)
            try:
                changed, size = path.stat().st_mtime, path.stat().st_size
                if changed <= since or size > MAX_NOTE_BYTES:
                    continue
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                continue
            newest = max(newest, changed)
            found += tagged_facts(text, max_length)
    return found, newest


def read(path: Path) -> tuple[str | None, float]:
    """The file's text and modification time; (None, 0.0) when it isn't there yet."""
    if not path.exists():
        return None, 0.0
    return path.read_text(encoding="utf-8"), path.stat().st_mtime


def write(path: Path, text: str) -> float:
    """Write the whole file at once (a half-written file is never synced) and return its
    modification time."""
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, path)
    return path.stat().st_mtime
