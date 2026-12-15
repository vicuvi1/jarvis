"""Which build of Jarvis is running, saved with each turn's timings so a slow week can be traced
to a change. Never a secret or a device id: an environment value, a BUILD file next to the app,
or the git commit the source checkout is on, else "unknown"."""
import os
import subprocess
import sys
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@cache
def build_id() -> str:
    if os.environ.get("JARVIS_BUILD"):
        return os.environ["JARVIS_BUILD"][:40]
    for folder in (Path(getattr(sys, "_MEIPASS", ROOT)), ROOT):
        build_file = folder / "BUILD"
        if build_file.is_file():
            return build_file.read_text(encoding="utf-8").strip()[:40] or "unknown"
    return git_commit(ROOT / ".git") or "unknown"


def git_commit(git: Path) -> str | None:
    """The short commit HEAD points at, read from the files (git itself may not be installed)."""
    try:
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref: "):
            return head[:7]
        ref = head[5:]
        if (git / ref).is_file():
            return (git / ref).read_text(encoding="utf-8").strip()[:7]
        for line in (git / "packed-refs").read_text(encoding="utf-8").splitlines():
            if line.endswith(f" {ref}"):
                return line[:7]
    except OSError:
        return None
    return None


def stamp(folder: Path, root: Path = ROOT) -> Path:
    """Writes the BUILD file for a built app (jarvis.spec): the commit, plus "+dirty" when the
    checkout had uncommitted changes ("+unchecked" without git), so its turns name its source."""
    try:
        commit = git_output(root, "rev-parse", "--short=7", "HEAD")
        mark = "+dirty" if git_output(root, "status", "--porcelain", "--untracked-files=no") else ""
    except (OSError, subprocess.SubprocessError):
        commit, mark = git_commit(root / ".git") or "unknown", "+unchecked"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "BUILD"
    path.write_text(commit + mark, encoding="utf-8")
    return path


def git_output(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=30,
                          check=True).stdout.strip()
