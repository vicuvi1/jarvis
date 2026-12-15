"""Which build of Jarvis is running, saved with each turn's timings so a slow week can be traced
to a change. Never a secret or a device id: an environment value, a BUILD file next to the app,
or the git commit the source checkout is on, else "unknown"."""
import os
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
