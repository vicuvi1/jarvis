"""The one door through which a change of Growth's becomes active.

Everything else in Growth can only propose. This file checks again, right before the switch and by its own
reading of the facts, that the change is still what was allowed, and only then calls `versions.activate`.
No other file may call it (a test checks). It takes no word of a model, a worker or the page for anything:

  who allowed it   "owner": an approval of exactly this digest, parent and policy that is still in time, made
                   by a click in the window on this PC (versions.approve). "rule": the owner's Auto rule
                   fits in every part (modes.eligible); nothing else can.
  what it is       a pack of spacing numbers, validated here again from the value itself.
  when             Growth not stopped, the same decisions as when it was planned, the parent still running,
                   no official update in progress (the shared lock, core/change_lock.py), nothing that a
                   restart would cut off, room on the disk for the way back.

A refusal changes nothing and says every reason. What was switched on is written into the audit trail with
who allowed it. The change still has to show that it works: until the page reports it, it is only pending,
and the start-up check (core/growth_start.py) undoes it otherwise.
"""
from pathlib import Path

from core import change_lock
from plugins.growth import modes, versions

WAYS = ("owner", "rule")
UPDATE_FIRST = "An update of Jarvis is in progress."


class Refused(Exception):
    """Nothing was switched on. `reasons` are sentences for the owner."""

    def __init__(self, reasons: list[str]):
        super().__init__(" ".join(reasons))
        self.reasons = reasons


def problems(store, now: float, folder: Path, pack, by: str, facts: dict) -> list[str]:
    """Every reason this pack may not be switched on at this moment; empty when it may. Changes nothing.
    facts: {"running_build", "busy": [..], "free_bytes", "revision" (of the decisions when it was planned),
    and for "rule" everything modes.eligible asks for plus "evaluated_at"}."""
    if by not in WAYS:
        return ["Only the owner or the owner's rule can switch a change on."]
    try:
        pack = versions.validate(pack)
    except ValueError as error:
        return [str(error)]
    name, running = versions.digest(pack), facts.get("running_build")
    wrong = []
    stopped = modes.may_go(store, facts.get("revision"))
    if stopped:
        wrong.append(stopped)
    if change_lock.holder(now, folder) == change_lock.UPDATE or facts.get("official_update"):
        wrong.append(UPDATE_FIRST)
    if by == "owner":
        allowed = versions.approved(store, now, name, name, running or "", facts.get("bundle") or name,
                                    str(modes.state(store)["revision"]))
    else:
        change = {"kind": "pack", "pack": pack, "parent": pack["parent"], "revision": facts.get("revision"),
                  "evaluated_at": facts.get("evaluated_at")}
        rule = modes.eligible(store, now, change, facts)
        wrong.extend(reason for reason in rule if reason not in wrong)
        allowed = not rule
    wrong.extend(reason for reason in versions.preflight(store, now, folder, pack, pack["parent"], running, facts.get("busy") or [],
                                                         facts.get("free_bytes"), approved=allowed) if reason not in wrong)
    return wrong


def promote(store, now: float, folder: Path, pack, by: str, facts: dict, story: dict | None = None) -> dict:
    """Stages the pack and swaps the pointer to it, under the shared lock. Raises Refused with every reason."""
    wrong = problems(store, now, folder, pack, by, facts)
    if wrong:
        raise Refused(wrong)
    pack = versions.validate(pack)
    name = versions.digest(pack)
    if not change_lock.take(change_lock.GROWTH, now, folder):
        raise Refused(["Another change or an update is in progress. Try again in a moment."])
    try:
        versions.stage(store, now, folder, pack, story)
        made = versions.activate(store, now, folder, name)
    except ValueError as error:
        raise Refused([str(error)]) from error
    finally:
        change_lock.give_back(change_lock.GROWTH, folder)
    store.execute("INSERT INTO audit VALUES (?,?,?,?,?,?)",
                  (now, "change switched on", name[:12], "", "; ".join(versions.changes(pack))[:200], "owner" if by == "owner" else "rule"))
    if by == "rule":
        modes.activated(store, now)
    return {"digest": name, "pending": made, "by": by}
