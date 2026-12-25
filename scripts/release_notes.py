"""Print the "What's new" notes of one Jarvis version and every change in it, for its GitHub
release page. Older versions of Jarvis read both from there (plugins/updates/changes.py).

    python scripts\\release_notes.py v0.3.0

The release workflow runs this for the tag it builds. It stops with an error when the tag is
not the version in pyproject.toml (the updater looks for JarvisSetup-<tag's version>.exe) or
when plugins/updates/notes.py has no entry for it.
"""
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from plugins.updates.changes import as_markdown, from_git
from plugins.updates.notes import notes_of

version = sys.argv[1].lstrip("vV") if len(sys.argv) > 1 else ""
project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
if version != project:
    sys.exit(f"The tag says {version or 'nothing'}, pyproject.toml says {project}. Make them the same.")
note = notes_of(version)
if not note:
    sys.exit(f"plugins/updates/notes.py has no entry for {version}. Add one.")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
changes = as_markdown(from_git(ROOT).get(version, []))
if not changes:
    sys.exit("Git's history isn't here, so the list of changes is empty. Fetch the history and the tags first.")
print("\n".join(f"- {item}" for item in note["items"]))
print(f"\n{changes}")
