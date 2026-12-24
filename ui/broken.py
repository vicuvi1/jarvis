"""When the voice part breaks: what happened in plain words, and a report to give to Claude.

The report holds the build, Windows, which voice parts are chosen and the last errors in the log.
Keys, email addresses and the Windows user name are taken out; nothing leaves the PC by itself.
"""
import platform
import re
from pathlib import Path

from core.build import build_id
from voice.errors import SECRET

# What the error says -> what happened and what helps. The first that fits counts.
CAUSES = [
    (r"no space left|not enough space|errno 28", "The disk is full. Free some space and try again."),
    (r"memoryerror|bad allocation|paging file|out of memory", "The PC ran out of memory. Close a few big apps and try again."),
    (r"invalid_protobuf|protobuf parsing|invalid model|corrupt|not a valid", "A speech model on this PC is damaged. Choose another "
     "voice or speech recognition in Settings, or copy the report for Claude."),
    (r"winerror 126|winerror 127|dll load failed|no module named|modulenotfound", "A part of the app is missing. Settings > General > "
     "Updates > Install again puts it back."),
    (r"huggingface|max retries|name resolution|getaddrinfo|connecterror|connectionerror|offline mode",
     "A speech model couldn't be downloaded. Check the internet; Jarvis tries again by itself."),
    (r"portaudio|errno -99\d\d|invalid device|unanticipated host error|device unavailable",
     "Windows didn't give Jarvis the microphone or the speakers. Another app may be holding them, or one was unplugged."),
]
UNKNOWN = "The part that listens and speaks stopped, and I don't know why."
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
USER_FOLDER = re.compile(r"(?i)([a-z]:\\+users\\+|/home/|/Users/)[^\\/\s\"']+")
ENTRY = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d+ \| (\w+)")
ERRORS_KEPT = 3
LINES_PER_ERROR = 45
PARTS = ("listen_mode", "stt", "tts", "tts_engine", "language", "both_languages", "only_my_voice", "brain")


def what_happened(error: str) -> str:
    return next((words for pattern, words in CAUSES if re.search(pattern, error, re.IGNORECASE)), UNKNOWN)


def without_private(text: str) -> str:
    return USER_FOLDER.sub(r"\1[me]", EMAIL.sub("[email]", SECRET.sub("[hidden]", text)))


def last_errors(log_file: Path) -> list[str]:
    """The newest ERROR entries with their traceback; a long one keeps its end, where the reason is."""
    if not log_file.is_file():
        return []
    entries, keeping = [], False
    for line in log_file.read_text(encoding="utf-8", errors="replace").splitlines():
        start = ENTRY.match(line)
        if start:
            keeping = start.group(1) in ("ERROR", "CRITICAL")
            if keeping:
                entries.append([])
        if keeping:
            entries[-1].append(line)
    return ["\n".join(lines if len(lines) <= LINES_PER_ERROR else [lines[0], "…", *lines[-LINES_PER_ERROR:]])
            for lines in entries[-ERRORS_KEPT:]]


def report(error: str, settings, plugins: list[tuple], log_file: Path) -> str:
    """Markdown to paste to Claude. plugins: (name, status, error) of every plugin."""
    broken = [f"- {name}: {problem}" for name, status, problem in plugins if status == "failed"]
    chosen = ", ".join(f"{key} = {settings.get(key)}" for key in PARTS)
    errors = "\n\n".join(f"```\n{entry}\n```" for entry in last_errors(log_file))
    return without_private("\n".join([
        "# Jarvis: the voice part stopped", "",
        f"Error: {error}", f"Build: {build_id()}, {platform.platform()}, Python {platform.python_version()}", f"Chosen: {chosen}", "",
        "## Plugins that failed", "", *(broken or ["None"]), "",
        "## Last errors in the log", "", errors or "None", "",
        "Find the cause in the repository, explain it in plain words and fix it.",
    ]))
