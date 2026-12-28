"""The parts Growth's higher modes rest on: one lock shared with the updater, the start-up check that works
without Growth, and the one door through which a change is switched on."""
import re
from pathlib import Path

import pytest

from core import change_lock, growth_start
from plugins.growth import center, coordinator, ledger, modes, promotion, versions
from tests.test_growth_reviews import room, view  # noqa: F401

NOW = 1_800_000_000.0
PLUGIN = Path(center.__file__).parent


@pytest.fixture
def folder(tmp_path):
    return change_lock.folder()


def pack(px=16, parent="b1"):
    return {"schema": versions.SCHEMA, "parent": parent, "tokens": {"growth-card-pad": px}, "strings": {}}


# The lock

def test_an_update_and_a_change_of_growths_never_hold_the_lock_together(folder):
    assert change_lock.take(change_lock.UPDATE, NOW)
    assert not change_lock.take(change_lock.GROWTH, NOW + 5) and change_lock.holder(NOW + 5) == "update"
    assert not change_lock.give_back(change_lock.GROWTH), "only its owner gives it back"
    assert change_lock.give_back(change_lock.UPDATE) and change_lock.holder(NOW + 6) == ""
    assert versions.lock(folder, "growth", NOW + 7) and not change_lock.take(change_lock.UPDATE, NOW + 8), "versions.py uses the same file"


def test_a_lock_left_by_a_crash_is_taken_over_after_ten_minutes_unless_it_was_kept(folder):
    change_lock.take(change_lock.UPDATE, NOW)
    assert change_lock.keep(change_lock.UPDATE, NOW + 500) and not change_lock.keep(change_lock.GROWTH, NOW + 500)
    assert not change_lock.take(change_lock.GROWTH, NOW + 900), "a long download kept it"
    assert change_lock.take(change_lock.GROWTH, NOW + 1200)


async def test_the_updater_waits_for_growth_and_gives_the_lock_back_at_the_next_start(tmp_path):
    from types import SimpleNamespace

    from plugins.updates.plugin import UpdatesPlugin

    async def nothing(topic, question=None):
        return None

    updater = UpdatesPlugin.__new__(UpdatesPlugin)
    updater.ctx = SimpleNamespace(bus=SimpleNamespace(publish=nothing))
    updater.voice, updater.voice_since = "idle", 0
    change_lock.take(change_lock.GROWTH, __import__("time").time())
    assert await updater.what_is_in_the_way() == "a change Growth is switching on"
    change_lock.give_back(change_lock.GROWTH)
    assert await updater.what_is_in_the_way() == ""


# The start-up check

def switched_on(room, px=16):  # noqa: F811
    """The owner's own try of one spacing value, left without the page confirming it."""
    room.watcher.clock = lambda: NOW
    answer = view(room, "pack_try", {"token": "growth-card-pad", "px": px})
    assert "error" not in answer, answer
    return answer["pack"]["digest"]


def test_a_change_that_never_reported_is_undone_at_the_second_start_without_growth(room, folder):  # noqa: F811
    switched_on(room)
    assert growth_start.active()
    first = growth_start.check(NOW + 10)
    assert first["state"] == "pending_health" and growth_start.active(), "one start is allowed"
    growth_start.forget()
    second = growth_start.check(NOW + 20)
    assert second["reverted"] and second["disable_auto"] and not growth_start.active()
    assert (folder / versions.LEFT).exists(), "what it undid is left for Growth to write down"

    center.start(room.store, NOW + 30)  # Growth opens later
    assert not (folder / versions.LEFT).exists()
    assert modes.state(room.store)["frozen"] == center.UNDONE_AT_START
    assert versions.records(room.store)[0]["kind"] == "rollback"
    assert any(one["kind"] == "reverted" for one in ledger.since_seen(room.store)["items"]), "and the owner is told"


def test_starting_without_growths_changes_undoes_the_active_one_whatever_its_state(room, folder):  # noqa: F811
    digest = switched_on(room)
    versions.running(room.store, NOW + 1, folder, digest, dict.fromkeys(versions.CHECKS, True))
    assert growth_start.check(NOW + 5)["state"] == "verified"
    growth_start.forget()
    told = growth_start.check(NOW + 6, ["--no-growth-changes"])
    assert told["reverted"] and told["reason"] == growth_start.ASKED and not growth_start.active()


def test_the_trays_undo_works_from_the_files_alone(room, folder):  # noqa: F811
    assert growth_start.undo(NOW) == "There is no change of Growth's to undo."
    switched_on(room)
    assert "undone" in growth_start.undo(NOW + 1) and not growth_start.active()


def test_files_it_cannot_read_never_stop_jarvis_from_starting(folder, monkeypatch):
    def broken(*args):
        raise RuntimeError("anything")

    monkeypatch.setattr(versions, "recover", broken)
    assert growth_start.check(NOW) == growth_start.STUCK


# The one door

def test_only_the_promotion_controller_switches_a_change_on():
    callers = [path.name for path in PLUGIN.glob("*.py") if re.search(r"versions\.activate\(", path.read_text(encoding="utf-8"))]
    assert callers == ["promotion.py"]
    core = [path.name for path in (PLUGIN.parent.parent / "core").glob("*.py") if "versions.activate(" in path.read_text(encoding="utf-8")]
    assert core == []


def facts(room, **more):  # noqa: F811
    return {"running_build": "b1", "busy": [], "free_bytes": 10**9, "revision": modes.state(room.store)["revision"]} | more


def test_without_the_owners_approval_of_exactly_this_pack_nothing_is_switched_on(room, folder):  # noqa: F811
    with pytest.raises(promotion.Refused) as refused:
        promotion.promote(room.store, NOW, folder, pack(), "owner", facts(room))
    assert "no approval of yours" in " ".join(refused.value.reasons) and not growth_start.active()
    name = versions.digest(versions.validate(pack()))
    versions.approve(room.store, NOW, name, name, "b1", name, str(modes.state(room.store)["revision"]), versions.OWNER)
    with pytest.raises(promotion.Refused):  # another value than the one approved
        promotion.promote(room.store, NOW, folder, pack(18), "owner", facts(room))
    made = promotion.promote(room.store, NOW, folder, pack(), "owner", facts(room))
    assert made["by"] == "owner" and growth_start.active() and change_lock.holder(NOW) == ""
    assert room.store.execute("SELECT who FROM audit WHERE what='change switched on'").fetchone() == ("owner",)


def test_an_update_in_progress_stop_and_a_changed_decision_each_refuse(room, folder):  # noqa: F811
    name = versions.digest(versions.validate(pack()))

    def approve():
        versions.approve(room.store, NOW, name, name, "b1", name, str(modes.state(room.store)["revision"]), versions.OWNER)

    approve()
    change_lock.take(change_lock.UPDATE, NOW)
    assert promotion.UPDATE_FIRST in promotion.problems(room.store, NOW, folder, pack(), "owner", facts(room))
    change_lock.give_back(change_lock.UPDATE)
    planned = facts(room)
    modes.stop(room.store, NOW)
    assert "You stopped Growth." in promotion.problems(room.store, NOW, folder, pack(), "owner", facts(room))
    modes.go_on(room.store, NOW)
    assert "Your Growth settings changed since this was planned." in promotion.problems(room.store, NOW, folder, pack(), "owner", planned)
    approve()
    assert promotion.problems(room.store, NOW, folder, pack(), "owner", facts(room, busy=["a call"]))[0].startswith("Jarvis is busy")
    assert promotion.problems(room.store, NOW, folder, pack(), "owner", facts(room)) == []


def test_a_rule_can_switch_nothing_on_while_auto_is_not_proven(room, folder):  # noqa: F811
    with pytest.raises(promotion.Refused) as refused:
        promotion.promote(room.store, NOW, folder, pack(), "rule", facts(room, verdict={"outcome": "Improved"}, checks={"ok": True},
                                                                         policy_ok=True, rollback_tested=True, idle=True, evaluated_at=NOW))
    assert "Auto is not switched on." in refused.value.reasons and not growth_start.active()
    with pytest.raises(promotion.Refused):
        promotion.promote(room.store, NOW, folder, pack(), "a model", facts(room))


# What the higher modes wait for

def test_each_higher_mode_says_what_it_really_waits_for(room):  # noqa: F811
    room.watcher.clock = lambda: NOW
    found = coordinator.facts(room.watcher, NOW)
    assert found["connector"] is False and found["connector_why"] == coordinator.NO_WORKER
    assert found["launcher"] is False and len(found["auto"]) == 2, "no cost is unknown, so that one is met"
    assert found["backend"]["verified"] is False, "no source folder and no Docker image: nowhere to try a candidate"
    by_name = {mode["name"]: mode for mode in view(room, "overview")["modes"]}
    assert by_name["observe"]["missing"] == [] and len(by_name["prepare"]["missing"]) == 2
    assert any("start-up check" in need for need in by_name["review"]["missing"])
    assert sum("Not shown on this PC yet" in need for need in by_name["auto"]["missing"]) == 2
    for name in ("prepare", "review", "auto"):
        with pytest.raises(ValueError, match="is not available yet"):
            view(room, "mode", {"name": name, "confirmed": True})
    growth_start.check(NOW)  # the real app ran the check at start
    assert coordinator.facts(room.watcher, NOW)["launcher"] is True


# The tray

def test_the_trays_line_says_the_mode_and_what_growth_is_doing(room):  # noqa: F811
    from plugins.growth import tray_words

    room.watcher.clock = lambda: NOW
    assert tray_words.line(None, NOW) == ""
    view(room, "toggle", True)
    assert tray_words.line(room.watcher, NOW) == "Growth: Observe · nothing planned"
    view(room, "review_auto", True)
    assert tray_words.line(room.watcher, NOW).startswith("Growth: Observe · next review ")
    view(room, "pause_until_tomorrow")
    assert "paused until" in tray_words.line(room.watcher, NOW)
    assert room.watcher.not_now() == ("Paused by you", "You paused Growth."), "a pause also holds the reviews back"
    assert room.watcher.not_now(manual=True) is None, "but not a review you ask for yourself"
    view(room, "resume")
    view(room, "stop")
    assert tray_words.line(room.watcher, NOW) == "Growth: Observe · stopped by you"
    view(room, "toggle", False)
    assert tray_words.line(room.watcher, NOW) == "Growth: Off"
