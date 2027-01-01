"""What a paired phone may read about Growth: the morning sentences, the mode and a few counts and times.

Only words our own code wrote from numbers, never a finding, a file, a model, a path or a command. The
phone app plugin asks on bus topic "growth_report" and sends on what is filled in; it can change nothing here.
"""
import re

from plugins.growth import ledger, modes, purse, reviews, voice_health

AWAY_SECS = 86400  # how far back the sentences look when the owner has seen every notice
# Shaped like a path of this PC or a key: such a sentence is left out whole, whatever wrote it
NOT_FOR_A_PHONE = re.compile(r"[A-Za-z]:[\\/]|\\\\|/(?:home|Users|etc|var)/|\bsk-|\b[A-Za-z0-9_-]{32,}\b|Bearer ", re.IGNORECASE)


def plain(text: str) -> str:
    """The sentence as it is, or nothing when it holds what a phone must not get."""
    return "" if NOT_FOR_A_PHONE.search(text) else text


def report(watcher, now: float) -> dict:
    """The phone's read-only report. {"private": True} in private chat, {"off": True} while Growth is off."""
    with watcher.lock:
        if watcher.ctx.is_private():
            return {"private": True}
        if watcher.closed or not watcher.enabled():
            return {"off": True}
        store = watcher.ctx.store
        at, last = reviews.state(store), reviews.last_run(store)
        since = ledger.report_start(store, now - AWAY_SECS)
        told = modes.morning(store, since, now)
        approvals = store.execute("SELECT COUNT(*) FROM runs WHERE state='awaiting_approval'").fetchone()[0]
        paused, until = store.execute("SELECT paused, paused_until FROM planner").fetchone()
        coverage = reviews.coverage_words(last)
        health = voice_health.diagnose(voice_health.recent(watcher.ctx.main_db, now))
        night = watcher.night.view_last(now - AWAY_SECS)
        words = f"{plain(night)} {plain(told['words'])}".strip()
        if health["samples"]:
            tail = f", p95 {health['p95']} ms" if health["p95"] is not None else ""
            words += f" PC voice this week · median {health['median']} ms{tail} across {health['samples']} timed replies."
        if health["findings"]:
            words += " Recurring voice issues detected. Open Growth on the PC for details."
        return {
            "mode": modes.MODES[modes.current(store, True, bool(at["auto"]))][0],
            "stopped": bool(modes.state(store)["stopped"]),
            "words": words, "since": told["since"], "until": told["until"],
            "coverage": plain(f"The last review: {coverage}.") if coverage else "",
            "waiting": approvals + len(purse.open_holds(store)),
            "last_review": last and {"ended": last["ended"], "outcome": last["outcome"]},
            "next_due": at["retry"] or at["due"],
            "paused_until": until if paused and until and now < until else None,
            "synced": now}
