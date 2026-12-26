"""Before a release: is exactly the Android app that belongs to it in the folder "phone"?

    python scripts/check_phone_app.py [version]     (the version of pyproject.toml without one)

Fails (exit 1) when there is no app, more than one, a file that isn't named Jarvis-<x.y.z>.apk,
or an app newer than the release. An app of an older version is fine when android/ didn't change
since. Prints the file's name, size and SHA-256 for the release's record. The signature is the
phone's and Android's to check (scripts/phone_app.py verifies it when it builds the app).
"""
import hashlib
import re
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
NAME = re.compile(r"Jarvis-(\d+)\.(\d+)\.(\d+)\.apk")


def numbers(version: str) -> tuple:
    return tuple(int(part) for part in version.lstrip("v").split("."))


def check(folder: Path, version: str) -> tuple[Path, str]:
    """The one app file and its SHA-256. Raises ValueError with what is wrong."""
    apps = sorted(folder.glob("*.apk")) if folder.is_dir() else []
    if not apps:
        raise ValueError(f"No Android app in {folder.name}/: run scripts/phone_app.py --push.")
    if len(apps) > 1:
        raise ValueError(f"More than one Android app: {', '.join(app.name for app in apps)}.")
    named = NAME.fullmatch(apps[0].name)
    if not named:
        raise ValueError(f"{apps[0].name} is not named Jarvis-<version>.apk.")
    if tuple(map(int, named.groups())) > numbers(version):
        raise ValueError(f"{apps[0].name} is newer than this release ({version}).")
    if apps[0].stat().st_size < 100_000:
        raise ValueError(f"{apps[0].name} is too small to be the app.")
    return apps[0], hashlib.sha256(apps[0].read_bytes()).hexdigest()


def main() -> None:
    version = re.search(r'(?m)^version = "([\d.]+)"', (PROJECT / "pyproject.toml").read_text(encoding="utf-8"))[1]
    if len(sys.argv) > 1 and re.fullmatch(r"v?\d+\.\d+\.\d+", sys.argv[1]):  # a tag; a branch name is not one
        version = sys.argv[1]
    try:
        app, digest = check(PROJECT / "phone", version)
    except ValueError as problem:
        sys.exit(str(problem))
    print(f"{app.name}  {app.stat().st_size} bytes  sha256 {digest}")


if __name__ == "__main__":
    main()
