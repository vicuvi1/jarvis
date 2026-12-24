"""Window layouts: remember where every window is under a name, and put them back later.

A window is found again by its program (and, with several windows of it, by the most alike title). Windows of
apps that aren't open are named, not started. Nothing is closed.
"""
import ctypes
import json
from ctypes import wintypes
from difflib import SequenceMatcher

SHOW_MINIMIZED = 2
SHOW_MINIMIZE_NO_ACTIVATE = 7
DESKTOP_TITLE = "Program Manager"


class Placement(ctypes.Structure):
    """Windows' WINDOWPLACEMENT: normal place, and whether it is maximized or minimized."""

    _fields_ = [("length", wintypes.UINT), ("flags", wintypes.UINT), ("showCmd", wintypes.UINT),
                ("ptMinPosition", wintypes.POINT), ("ptMaxPosition", wintypes.POINT), ("rcNormalPosition", wintypes.RECT)]


def place_of(window: int) -> dict:
    """{"show", "box"}; the box also tells on which screen a maximized window is."""
    placement = Placement(length=ctypes.sizeof(Placement))
    ctypes.windll.user32.GetWindowPlacement(wintypes.HWND(window), ctypes.byref(placement))
    box = placement.rcNormalPosition
    return {"show": placement.showCmd, "box": [box.left, box.top, box.right, box.bottom]}


def put_at(window: int, place: dict) -> bool:
    placement = Placement(length=ctypes.sizeof(Placement), rcNormalPosition=wintypes.RECT(*place["box"]))
    placement.showCmd = SHOW_MINIMIZE_NO_ACTIVATE if place["show"] == SHOW_MINIMIZED else place["show"]
    return bool(ctypes.windll.user32.SetWindowPlacement(wintypes.HWND(window), ctypes.byref(placement)))


def matches(saved: list[dict], windows: list[tuple[int, str, str]]) -> tuple[list[tuple[int, dict]], list[str]]:
    """Which open window gets which saved place, and the programs that have no window now."""
    free, pairs, missing = list(windows), [], []
    for one in saved:
        same = [window for window in free if window[2] == one["program"]]
        if not same:
            missing.append(one["program"])
            continue
        best = max(same, key=lambda window: SequenceMatcher(None, window[1], one["title"]).ratio())
        free.remove(best)
        pairs.append((best[0], one))
    return pairs, sorted(set(missing))


class Layouts:
    def __init__(self, store):
        self.store = store
        store.execute("CREATE TABLE IF NOT EXISTS layouts (name TEXT PRIMARY KEY, windows TEXT)")

    def names(self) -> list[str]:
        return [name for (name,) in self.store.execute("SELECT name FROM layouts ORDER BY name")]

    def save(self, name: str, windows: list[tuple[int, str, str]]) -> int:
        saved = [{"program": program, "title": title, **place_of(handle)}
                 for handle, title, program in windows if title != DESKTOP_TITLE]
        if saved:
            self.store.execute("INSERT OR REPLACE INTO layouts VALUES (?, ?)", (name, json.dumps(saved)))
        return len(saved)

    def restore(self, name: str, windows: list[tuple[int, str, str]]) -> tuple[int, list[str]] | None:
        """(windows put back, programs that aren't open), or None for a name nobody saved."""
        row = self.store.execute("SELECT windows FROM layouts WHERE name = ?", (name,)).fetchone()
        if not row:
            return None
        pairs, missing = matches(json.loads(row[0]), windows)
        # The one that was on top is put back last, so it is on top again
        return sum(put_at(handle, place) for handle, place in reversed(pairs)), missing

    def delete(self, name: str) -> bool:
        return self.store.execute("DELETE FROM layouts WHERE name = ?", (name,)).rowcount > 0
