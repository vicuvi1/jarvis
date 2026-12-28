"""The check that runs at every start of Jarvis, before the window and before any plugin is loaded.

Growth can switch on a small change of its own room (a pack of spacing numbers, plugins/growth/versions.py).
Such a change has to show that it works. This file is the part that still works when Growth itself cannot
open: it needs no plugin, no database and no page. It only looks at the files of the versions folder:

  - a change that was being switched on when Jarvis closed ends as the whole old or the whole new version,
  - one that did not report in time, or in two starts, is undone,
  - starting Jarvis with `--no-growth-changes` undoes the active change whatever state it is in.

What it undid is left as a note; Growth writes it into its history when it opens and stops switching
changes on by itself until the owner has looked. The tray's "Undo Growth's last change" uses `undo`.
"""
from core import change_lock
from plugins.growth import versions  # plain functions over files; nothing of the plugin is started

BYPASS = "--no-growth-changes"
ASKED = "You started Jarvis without Growth's changes."
FROM_TRAY = "You chose Undo in the tray."
STUCK = {"state": "stuck", "reverted": False, "disable_auto": True, "reason": versions.CANNOT_WRITE, "back_to": ""}

_checked = None


def check(now: float, arguments=()) -> dict:
    """Run once per start. Never raises: a start-up check that breaks the start would be worse than none."""
    global _checked
    where = change_lock.folder()
    try:
        if BYPASS in arguments and (where / versions.ACTIVE).exists():
            _checked = versions.rollback(None, now, where, ASKED) | {"disable_auto": True}
        else:
            _checked = versions.recover(None, now, where)
    except Exception:  # noqa: BLE001 - whatever is wrong with those files, Jarvis still starts
        _checked = dict(STUCK)
    return _checked


def result() -> dict | None:
    """What this start's check found, or None when it did not run (tests, the headless hub)."""
    return _checked


def forget():
    global _checked
    _checked = None


def active() -> bool:
    """Is a change of Growth's switched on right now? Read from the files alone."""
    return bool(versions._pointed(change_lock.folder()))


def undo(now: float) -> str:
    """Takes the active change back without Growth's help. Returns what to tell the owner."""
    where = change_lock.folder()
    if not (where / versions.ACTIVE).exists():
        return "There is no change of Growth's to undo."
    try:
        versions.rollback(None, now, where, FROM_TRAY)
    except ValueError as error:
        return str(error)
    return "Growth's last change is undone. It shows the next time the Growth room opens."
