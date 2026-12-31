"""Which files of a Jarvis checkout Growth may read: one rule for every purpose, with a few values that
differ per purpose (PURPOSES). "manifest" is the list a built app carries (path and hash, no text); "rules" is
what the code check reads and indexes. Both leave out the same things: links, anything outside the checkout,
hidden names, data, logs, build products and names that look like a key or a login.
"""
import re
from pathlib import Path

# No "phone" here: that hid the Android app (…/app/jarvis/phone) and plugins/phone from every check. The finished
# app in the top folder "phone" is outside of the folders below anyway.
NEVER = {"__pycache__", "node_modules", "build", "dist", "data", "logs", "fonts", "models"}
PRIVATE = re.compile(r"(?i)^\.|\.env|secret|credential|keystore|token|password|\.pem$|\.key$|\.min\.js$|\.lock$")
PURPOSES = {
    "manifest": {"folders": ("core", "brain", "voice", "ui", "plugins", "tests", "scripts", "android/app/src"),
                 "files": ("pyproject.toml", "jarvis.spec", "jarvis.pyw"),
                 "kinds": (".py", ".js", ".css", ".html", ".json", ".kt", ".toml", ".spec", ".xml"),
                 "never": set(), "largest": 400_000},
    "rules": {"folders": ("core", "brain", "voice", "ui", "plugins", "tests", "scripts", "android/app/src"), "files": (),
              "kinds": (".py", ".js", ".html", ".json", ".css", ".kt"),
              "never": {"fixtures", "voice-samples", "mockups", "spike"}, "largest": 600_000},
}


def allowed(root: Path, path: Path, purpose: str) -> bool:
    """May this file be read for that purpose? Never a link, a file whose real place is outside the
    checkout, a hidden or private-looking name, a folder of data or build products, or a file too large
    to be code."""
    rules = PURPOSES[purpose]
    inside = path.relative_to(root)
    name = inside.as_posix()
    in_folder = any(name.startswith(folder + "/") for folder in rules["folders"])
    if not in_folder and name not in rules["files"]:
        return False
    if path.suffix not in rules["kinds"] or (NEVER | rules["never"]) & set(inside.parts) or any(part.startswith(".") for part in inside.parts):
        return False
    if PRIVATE.search(path.name) or path.is_symlink():
        return False
    try:
        return path.is_file() and path.resolve().is_relative_to(root.resolve()) and path.stat().st_size <= rules["largest"]
    except OSError:
        return False
