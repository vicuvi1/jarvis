"""Changed files start an honest unattended review (handoff 01): the real minute timer (GrowthPlugin.tick) with a
clock the test moves, over a real folder of source files. No Git, no model, no network."""
from types import SimpleNamespace

import pytest

from plugins.growth import cues, planner, source_watch
from plugins.growth import plugin as growth_plugin
from plugins.growth.plugin import GrowthPlugin
from plugins.growth.watcher import Watcher
from tests.test_growth_reviews import MONDAY, room, runs, view  # noqa: F401

STABLE = 600  # the planner's ten minutes


@pytest.fixture
def pc(room, monkeypatch):  # noqa: F811
    """The plugin on the room's watcher, a source folder of its own, and a PC that is idle and on power."""
    source = room.tmp / "source"
    (source / "core").mkdir(parents=True)
    (source / "ui" / "web").mkdir(parents=True)
    (source / "core" / "one.py").write_text("ONE = 1\n", encoding="utf-8")
    (source / "ui" / "web" / "look.css").write_text("a { color: red }\n", encoding="utf-8")
    state = SimpleNamespace(idle=3600, power=True, online=True, locked=False)
    monkeypatch.setattr(growth_plugin, "idle_secs", lambda: state.idle)
    monkeypatch.setattr(growth_plugin, "online", lambda: state.online)
    monkeypatch.setattr(growth_plugin, "pc_state", lambda: "")
    monkeypatch.setattr(growth_plugin.psutil, "sensors_battery", lambda: SimpleNamespace(power_plugged=state.power, percent=90))
    monkeypatch.setattr(growth_plugin.psutil, "cpu_percent", lambda *a: 5)
    monkeypatch.setattr(cues, "locked", lambda: state.locked)

    async def publish(topic, event=None):
        return None

    def make(watcher):
        made = GrowthPlugin.__new__(GrowthPlugin)
        made.ctx = SimpleNamespace(store=room.store, main_db=room.db, is_private=room.ctx.is_private, bus=SimpleNamespace(publish=publish),
                                   settings=SimpleNamespace(get=lambda name: {"cues": False}.get(name, 0)),
                                   log=SimpleNamespace(warning=lambda *said: None))
        made.watcher, made.engine, made.call_until, made.cut_off, made.pc = watcher, "idle", 0.0, "", ""
        made.cues, made.cue_seen, made.play_cue = cues.Cues(), None, lambda *a: None
        watcher.busy, watcher.pc_facts = made.busy_with, made.pc_facts
        watcher.source_root = lambda: {"root": source, "same": True}
        return made

    room.ctx.main_db = room.db
    view(room, "review_auto", True)
    room.source, room.pc, room.make = source, state, make
    room.plugin = make(room.watcher)
    return room


async def tick(pc, at):
    pc.clock.now = MONDAY + at
    await pc.plugin.tick()


def edit(pc, name, text):
    path = pc.source / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def changed_reviews(pc):
    return [kind for kind, _, _ in runs(pc)].count("changed")


async def test_three_different_edits_restart_the_wait_and_one_review_follows(pc):
    await tick(pc, 0)
    assert [kind for kind, _, _ in runs(pc)] == ["first"] and source_watch.pending(pc.store) == ("", None)
    edit(pc, "core/one.py", "ONE = 11\n")
    await tick(pc, 60)
    first = source_watch.pending(pc.store)
    assert first[0] and first[1] == MONDAY + 60
    edit(pc, "core/one.py", "ONE = 111\n")
    await tick(pc, 500)
    second = source_watch.pending(pc.store)
    edit(pc, "core/new_and_untracked.py", "NEW = True\n")  # Git would not know this file
    await tick(pc, 550)
    third = source_watch.pending(pc.store)
    assert len({first[0], second[0], third[0]}) == 3, "each edit, and a new file, is another fingerprint"
    assert (second[1], third[1]) == (MONDAY + 500, MONDAY + 550), "and each one starts the wait again"

    await tick(pc, 550 + STABLE - 1)
    assert planner.listing(pc.store) == [] and changed_reviews(pc) == 0, "a second too early: no work"
    await tick(pc, 550 + STABLE)
    assert [job["type"] for job in planner.listing(pc.store)] == ["changed_files"] and changed_reviews(pc) == 0
    await tick(pc, 550 + STABLE + 60)
    assert changed_reviews(pc) == 1, "the next tick: exactly one review"
    for later in range(2, 30):
        await tick(pc, 550 + STABLE + 60 * later)
    assert changed_reviews(pc) == 1 and source_watch.pending(pc.store) == ("", None), "and never again for the same source"


async def test_an_edit_after_the_review_is_reviewed_again_without_a_commit(pc):
    await tick(pc, 0)
    edit(pc, "ui/web/look.css", "a { color: blue }\n")  # a stylesheet counts
    for at in range(60, 60 + STABLE + 121, 60):
        await tick(pc, at)
    assert changed_reviews(pc) == 1
    edit(pc, "ui/web/look.css", "a { color: green; }\n")
    for at in range(2000, 2000 + STABLE + 121, 60):
        await tick(pc, at)
    assert changed_reviews(pc) == 2
    edit(pc, "ui/web/look.css", "a { color: blue }\n")  # back to what was reviewed before the last one
    for at in range(4000, 4000 + STABLE + 121, 60):
        await tick(pc, at)
    assert changed_reviews(pc) == 3, "an earlier state that is not the reviewed one is looked at again"


async def test_removing_and_renaming_count_and_private_files_do_not(pc):
    await tick(pc, 0)
    edit(pc, "core/.env", "KEY=1\n")
    edit(pc, "core/my_password.py", "X = 1\n")
    edit(pc, "data/notes.py", "X = 1\n")
    edit(pc, "core/fixtures/sample.py", "X = 1\n")
    await tick(pc, 60)
    assert source_watch.pending(pc.store) == ("", None), "keys, data and fixtures are never part of it"
    (pc.source / "core" / "one.py").rename(pc.source / "core" / "two.py")
    await tick(pc, 120)
    renamed = source_watch.pending(pc.store)[0]
    (pc.source / "core" / "two.py").unlink()
    await tick(pc, 180)
    assert renamed and source_watch.pending(pc.store)[0] not in ("", renamed)


async def test_the_wait_goes_on_after_a_restart_and_starts_again_when_the_source_changed_meanwhile(pc):
    await tick(pc, 0)
    edit(pc, "core/one.py", "ONE = 2\n")
    await tick(pc, 60)

    def restart():
        watcher = Watcher(pc.ctx)
        watcher.clock = lambda: pc.clock.now
        pc.watcher, pc.plugin = watcher, pc.make(watcher)

    restart()
    await tick(pc, 300)
    assert source_watch.pending(pc.store)[1] == MONDAY + 60, "the same source: the wait is not started again"
    await tick(pc, 60 + STABLE)
    await tick(pc, 60 + STABLE + 60)
    assert changed_reviews(pc) == 1
    edit(pc, "core/one.py", "ONE = 3\n")  # edited while Jarvis is closed
    restart()
    await tick(pc, 5000)
    assert source_watch.pending(pc.store)[1] == MONDAY + 5000


async def test_battery_speech_and_a_locked_or_private_pc_hold_it_back(pc):
    await tick(pc, 0)
    edit(pc, "core/one.py", "ONE = 5\n")
    await tick(pc, 60)
    pc.pc.power = False
    await tick(pc, 60 + STABLE)
    held = planner.held(pc.store, pc.clock.now, pc.plugin.pc_facts(pc.clock.now))
    assert planner.listing(pc.store) == [] and [one["why"] for one in held if one["type"] == "changed_files"] == ["Waiting for AC power"]
    pc.pc.power, pc.plugin.engine = True, "speaking"
    await tick(pc, 60 + STABLE + 60)
    assert planner.listing(pc.store) == [], "nothing is queued or taken while Jarvis speaks"
    pc.plugin.engine, pc.app.private = "idle", True
    await tick(pc, 60 + STABLE + 120)
    assert planner.listing(pc.store) == []
    pc.app.private = False
    await tick(pc, 60 + STABLE + 180)
    await tick(pc, 60 + STABLE + 240)
    assert changed_reviews(pc) == 1


async def test_a_look_that_cannot_finish_says_unknown_and_keeps_what_was_known(pc, monkeypatch):
    await tick(pc, 0)
    edit(pc, "core/one.py", "ONE = 6\n")
    await tick(pc, 60)
    known = source_watch.state(pc.store)
    monkeypatch.setattr(source_watch, "MOST_FILES", 1)
    await tick(pc, 120)
    after = source_watch.state(pc.store)
    assert not after["complete"] and (after["observed"], after["since"]) == (known["observed"], known["since"])
    assert source_watch.pending(pc.store) == ("", None) and source_watch.shown(pc.store)["unknown"]
    await tick(pc, 60 + STABLE + 60)
    assert planner.listing(pc.store) == [], "nothing starts on an unknown source"


async def test_a_job_queued_before_a_crash_and_one_whose_lease_ran_out_are_taken_up_again(pc):
    await tick(pc, 0)
    edit(pc, "core/one.py", "ONE = 7\n")
    await tick(pc, 60)
    pc.clock.now = MONDAY + 60 + STABLE
    facts = pc.plugin.pc_facts(pc.clock.now)
    job = next(one for one in planner.due(pc.store, pc.clock.now, facts) if one["type"] == "changed_files")
    planner.enqueue(pc.store, pc.clock.now, job)  # ...and Jarvis closed before it was claimed
    await tick(pc, 60 + STABLE + 60)
    assert [one["status"] for one in planner.listing(pc.store)] == ["done"]
    await tick(pc, 60 + STABLE + 120)
    assert changed_reviews(pc) == 1

    edit(pc, "core/one.py", "ONE = 8\n")
    await tick(pc, 3000)
    pc.clock.now = MONDAY + 3000 + STABLE
    again = next(one for one in planner.due(pc.store, pc.clock.now, pc.plugin.pc_facts(pc.clock.now)) if one["type"] == "changed_files")
    planner.enqueue(pc.store, pc.clock.now, again)
    planner.claim(pc.store, "a window that crashed", pc.clock.now, lease=30)
    await tick(pc, 3000 + STABLE + 20)
    assert [one["status"] for one in planner.listing(pc.store)].count("claimed") == 1, "its lease still holds"
    await tick(pc, 3000 + STABLE + 120)
    assert sorted(one["status"] for one in planner.listing(pc.store)) == ["done", "done"]


async def test_a_preview_of_the_schedule_moves_nothing(pc):
    await tick(pc, 0)
    edit(pc, "core/one.py", "ONE = 9\n")
    before = source_watch.state(pc.store)
    pc.clock.now = MONDAY + 30
    view(pc, "schedule")
    view(pc, "overview")
    assert source_watch.state(pc.store) == before, "only the minute timer looks at the source"
    assert view(pc, "overview")["source"]["files"] == 2
