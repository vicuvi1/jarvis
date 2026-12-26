"""The Android app that comes with Jarvis: phone/Jarvis-<version>.apk, next to the program.

The phone gets it from this PC, the first time (the page offers it in the phone's browser) and for every
update (the app says "New update ready"). So the phone never has to look anywhere else, and the app
always fits the Jarvis it talks to. Android itself refuses an update that isn't signed with the same key
as the app on the phone. scripts/phone_app.py makes the file.
"""
import re
from pathlib import Path

from core.paths import PROJECT_DIR

FOLDER = PROJECT_DIR / "phone"
NAME = re.compile(r"Jarvis-(\d+)\.(\d+)\.(\d+)\.apk")


def phone_app() -> tuple[str, Path] | None:
    """(version, file) of the newest app in the folder, None without one."""
    found = [(tuple(map(int, name.groups())), path) for path in FOLDER.glob("*.apk")
             if (name := NAME.fullmatch(path.name))]
    if not found:
        return None
    numbers, path = max(found)
    return ".".join(map(str, numbers)), path
