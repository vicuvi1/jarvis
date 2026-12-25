"""Exactly what changed in each version: every commit between two releases, read from git.

An installed Jarvis has no git, so the build packs the list as changes.json next to the app
(jarvis.spec), and the release workflow writes the same list under the notes on the GitHub
release page. That is how an older Jarvis can show the changes of versions it doesn't have
yet. Uses only the standard library: the release workflow runs it before anything is installed."""
import json
import re
import subprocess
import sys
import tomllib
from collections import Counter
from functools import cache
from itertools import pairwise
from pathlib import Path

from plugins.updates.notes import as_text, version_numbers

ROOT = Path(__file__).resolve().parent.parent.parent
CHANGES_FILE = "changes.json"
HEADING = "### Every change"
MOST_PLACES = 4
LONGEST_TEXT = 700
PLACES = {"ui": "window", "voice": "voice", "brain": "brain", "core": "core", "packaging": "installer",
          "tests": "tests", "documentation": "documentation", "scripts": "scripts", ".github": "release"}
LINE = re.compile(r"- (.+) \(([0-9a-f]{7,12}), (\d+) files?, \+(\d+) -(\d+)(?:; (.*))?\)")
START, FIELD = "\x1e", "\x1f"


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8",
                          timeout=30, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout


def place_of(path: str) -> str:
    """The part of Jarvis a file belongs to, in a word: "google", "window", "voice"."""
    folder, _, rest = path.partition("/")
    if folder == "plugins" and "/" in rest:
        return rest.split("/")[0].replace("_", " ")
    return PLACES.get(folder, "") if rest else ""


def without_trailers(text: str) -> str:
    """A commit's explanation without its "Co-Authored-By:" lines."""
    lines = [line for line in text.strip().splitlines() if not re.match(r"[\w-]+-by: ", line, re.IGNORECASE)]
    return "\n".join(lines).strip()[:LONGEST_TEXT]


def read_commit(text: str) -> dict:
    commit, when, title, more, files = text.split(FIELD)
    plus = minus = count = 0
    places = Counter()
    for line in files.strip().splitlines():
        added, removed, path = line.split("\t")
        count += 1
        plus += int(added) if added.isdigit() else 0  # "-" for pictures and fonts
        minus += int(removed) if removed.isdigit() else 0
        places[place_of(path)] += 1
    del places[""]
    return {"title": title, "id": commit, "when": when, "files": count, "plus": plus, "minus": minus,
            "where": ", ".join(name for name, _ in places.most_common(MOST_PLACES)), "more": without_trailers(more)}


def commits(root: Path, since: str, until: str) -> list[dict]:
    """Every commit after `since` up to `until`, newest first, without the merges."""
    form = START + FIELD.join(["%h", "%cs", "%s", "%b", ""])
    log = git(root, "log", "--no-merges", "--no-renames", "--abbrev=7", "--numstat", f"--format={form}", f"{since}..{until}")
    return [read_commit(one) for one in log.split(START)[1:]]


def from_git(root: Path = ROOT) -> dict[str, list[dict]]:
    """Version → its commits, for every version tag; what came after the newest tag belongs to
    the version in pyproject.toml. The first version has no list. {} without git's history."""
    try:
        tags = {version_numbers(tag): tag for tag in git(root, "tag", "--list", "v*").split() if version_numbers(tag)}
        project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        if version_numbers(project) not in tags:
            tags[version_numbers(project)] = "HEAD"
        ordered = sorted(tags)
        return {as_text(new): commits(root, tags[old], tags[new])
                for old, new in pairwise(ordered)}
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return {}


@cache
def all_changes() -> dict[str, list[dict]]:
    """The list packed into the installed app; a source checkout asks git, once."""
    if not getattr(sys, "frozen", False):
        return from_git()
    try:
        return json.loads((Path(sys._MEIPASS) / CHANGES_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def pack(folder: Path) -> Path:
    """Writes changes.json for the build (jarvis.spec)."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / CHANGES_FILE
    path.write_text(json.dumps(from_git(), ensure_ascii=False), encoding="utf-8")
    return path


def as_markdown(changes: list[dict]) -> str:
    """The list for the GitHub release page; read_markdown reads it back."""
    if not changes:
        return ""
    lines = []
    for one in changes:
        where = f"; {one['where']}" if one["where"] else ""
        files = f"{one['files']} file{'' if one['files'] == 1 else 's'}"
        lines.append(f"- {one['title']} ({one['id']}, {files}, +{one['plus']} -{one['minus']}{where})")
    return f"{HEADING}\n\n" + "\n".join(lines)


def read_markdown(body: str) -> tuple[list[str], list[dict]]:
    """A release page's text as (what's new, every change). Only ever shown as plain text."""
    notes, _, listed = body.replace("\r\n", "\n").partition(HEADING)
    items = [line.strip().removeprefix("- ").removeprefix("* ") for line in notes.splitlines()
             if line.strip() and not line.lstrip().startswith("#")]
    changes = []
    for line in listed.splitlines():
        if found := LINE.fullmatch(line.strip()):
            title, commit, files, plus, minus, where = found.groups()
            changes.append({"title": title, "id": commit, "when": "", "files": int(files), "plus": int(plus),
                            "minus": int(minus), "where": where or "", "more": ""})
    return items, changes
