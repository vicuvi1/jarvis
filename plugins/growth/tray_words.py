"""Growth's one line in the tray menu: the mode, and what it is doing or waits for. Read only."""
from datetime import datetime

from plugins.growth import modes, reviews


def clock(when: float, now: float) -> str:
    at = datetime.fromtimestamp(when)
    return at.strftime("%H:%M") if at.date() == datetime.fromtimestamp(now).date() else at.strftime("%a %H:%M")


def line(watcher, now: float) -> str:
    """ "Growth: Observe · next review 10:00". Empty when Growth is not there."""
    if watcher is None or watcher.closed:
        return ""
    store = watcher.ctx.store
    with watcher.lock:
        if not watcher.enabled():
            return "Growth: Off"
        at, mode = reviews.state(store), modes.state(store)
        title = modes.MODES[modes.current(store, True, bool(at["auto"]))][0]
        paused = store.execute("SELECT paused_until FROM planner").fetchone()[0]
        if mode["stopped"]:
            doing = "stopped by you"
        elif paused and paused > now:
            doing = f"paused until {clock(paused, now)}"
        elif at["stage"] != "idle":
            doing = "reviewing now"
        elif at["auto"] and (at["retry"] or at["due"]):
            doing = f"next review {clock(at['retry'] or at['due'], now)}"
        else:
            doing = "nothing planned"
    return f"Growth: {title} · {doing}"
