"""Stand-ins for the candidate tests. Everything here is invented: a tiny project with a wrong
duration formatter, in a Git repository of its own, and patches written in this file."""
import difflib
import subprocess
from pathlib import Path

BROKEN = '''"""Says how long something takes."""


def format_duration(seconds):
    minutes, rest = divmod(seconds, 60)
    if minutes:
        return f"{minutes} min"
    return f"{rest} sec"
'''
FIXED = BROKEN.replace('''    if minutes:
        return f"{minutes} min"
''', '''    if minutes and rest:
        return f"{minutes} min {rest} sec"
    if minutes:
        return f"{minutes} min"
''')
OLD_TESTS = '''from fixture.duration import format_duration


def test_whole_minutes():
    assert format_duration(60) == "1 min"
    assert format_duration(120) == "2 min"


def test_seconds_only():
    assert format_duration(45) == "45 sec"
'''
NEW_TEST = '''from fixture.duration import format_duration


def test_the_remaining_seconds_are_kept():
    assert format_duration(61) == "1 min 1 sec"
'''

def git(folder, *args):
    subprocess.run(args=["git", "-C", str(folder), "-c", "user.name=Stand-in", "-c", "user.email=stand-in@example.com",
                    "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args], check=True, capture_output=True)


def make_project(folder: Path, files: dict | None = None):
    """A separate little Git repository with the wrong formatter and its passing checks."""
    files = {"fixture/__init__.py": "", "fixture/duration.py": BROKEN, "tests/__init__.py": "",
             "tests/test_duration.py": OLD_TESTS, "README.md": "An invented project for the workshop tests.\n"} | (files or {})
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
    git(folder, "init", "-q")
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "an invented project")


def commit(folder: Path, files: dict):
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "a later change")


def diff(changes: dict) -> str:
    """A git-style patch: {path: (before or None for a new file, after)}."""
    parts = []
    for path, (before, after) in changes.items():
        lines = difflib.unified_diff((before or "").splitlines(), after.splitlines(), f"a/{path}", f"b/{path}", lineterm="")
        body = "\n".join(lines)
        if before is None:
            body = body.replace(f"--- a/{path}", "--- /dev/null")
        parts.append(f"diff --git a/{path} b/{path}\n" + ("new file mode 100644\n" if before is None else "") + body + "\n")
    return "".join(parts)


def good_patch(test_name: str, test: str = NEW_TEST, fixed: str = FIXED) -> str:
    return diff({"fixture/duration.py": (BROKEN, fixed), test_name: (None, test)})
