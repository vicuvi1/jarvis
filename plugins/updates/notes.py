"""What's new: one entry per Jarvis version, newest first, in plain words.

Add an entry here with every release (a test checks that the version in pyproject.toml has
one). The window shows these after an update and under Settings > General > Updates, and the
release workflow puts the newest entry on the GitHub release page."""

NOTES = [
    {"version": "0.3.0", "date": "2026-12-24", "items": [
        "Jarvis updates itself: Settings > General > Updates has \"Check now\" and \"Update now\". "
        "It downloads the new installer, checks it, installs it and starts Jarvis again. "
        "By voice: \"update Jarvis\".",
        "\"Install again\" (or \"reinstall Jarvis\") installs the newest version over the one "
        "you have, for when something in the app's own files is broken.",
        "What's new: after each update Jarvis shows what changed, once. Every version's notes "
        "and the list of updates installed on this PC stay in Settings > General > Updates.",
        "Before you update, the same place shows what the new version brings.",
    ]},
    {"version": "0.2.0", "date": "2026-12-24", "items": [
        "Four background jobs at once, with a Tasks list, a thread per job and follow-ups.",
        "A check-in every few hours: important email without an answer and promises due soon.",
        "Quick answers without Claude: sums, units, currency, other cities' time and dates.",
        "Study coach with flashcards and a spoken quiz, and \"why is my PC slow?\".",
        "A preview under the mouse for files, pins and projects.",
        "Fixes from real use: closing documents by name, repeated failures, the chat position.",
    ]},
    {"version": "0.1.0", "date": "2026-12-22", "items": [
        "The first installer: Jarvis as a Windows app with a Start menu and desktop shortcut.",
        "Paste the Claude key in the window (Connect), no environment variable needed.",
        "The redesigned window: one set of colours, one accent, calmer screens.",
    ]},
]


def version_numbers(version: str) -> tuple[int, ...]:
    """ "v1.2.0" -> (1, 2, 0), so versions compare as numbers ("1.10" is newer than "1.9")."""
    numbers = []
    for part in version.strip().lstrip("vV").split("."):
        if not part.isdigit():
            return ()
        numbers.append(int(part))
    return tuple(numbers)


def as_text(numbers: tuple[int, ...]) -> str:
    return ".".join(str(number) for number in numbers)


def notes_between(older: str, newer: str) -> list[dict]:
    """The entries for versions after `older`, up to and including `newer` (newest first)."""
    low, high = version_numbers(older), version_numbers(newer)
    return [note for note in NOTES if low < version_numbers(note["version"]) <= high]


def notes_of(version: str) -> dict | None:
    return next((note for note in NOTES if note["version"] == version), None)
