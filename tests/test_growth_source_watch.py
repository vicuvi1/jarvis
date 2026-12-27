"""Growth notices what really changed in the source and reviews it once it stays the same
(plugins/growth/source_watch.py), through the real GrowthPlugin.tick with a made-up clock, a disposable
checkout and an empty profile. No chat turn, no model, no network."""
import subprocess
import threading
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from core import build
from core.bus import EventBus
from core.db import connect, open_shared
from plugins.growth import center, manifest, planner, report, reviews, source_watch
from plugins.growth import plugin as growth_plugin
from plugins.growth.watcher import Watcher

BUCHAREST = ZoneInfo("Europe/Bucharest")
START = datetime(2026, 3, 2, 9, 0, tzinfo=BUCHAREST).timestamp()  # a Monday morning
STABLE = 600  # the planner's digest_stable_mins, in seconds


def git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                   check=True, capture_output=True)


def checkout(folder):
    (folder / "core").mkdir(parents=True)
    (folder / "pyproject.toml").write_text('[project]\nname = "jarvis"\nversion = "0.0.1"\n', encoding="utf-8")
    (folder / "core" / "build.py").write_text("ROOT = None\n", encoding="utf-8")
    (folder / "core" / "one.py").write_text("VALUE = 1\n", encoding="utf-8")
    git(folder, "init", "-q")
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "start")
    return folder


class Checks:
    """Stands in for the local checks: it reads the checkout it is given and finds the word BUG."""

    def __init__(self):
        self.runs, self.during = 0, None

    def __call__(self, scope):
        self.runs += 1
        if self.during:
            self.during()
        found = []
        for file in sorted((scope["root"] / "core").glob("*.py")):
            if "BUG" in file.read_text(encoding="utf-8"):
                found.append({"rule": "test.bug", "component": "core", "build": scope["build"], "kind": "code",
                              "where": f"core/{file.name}", "observed": "BUG is written here.", "consequence": "x",
                              "confidence": "needs_verification", "proposal": "Remove it.", "test": "Read the file.",
                              "fingerprint": f"test.bug|core|{file.name}", "evidence": []})
        return {"findings": found, "checked": [{"check": "code", "what": "The stand-in check", "reused": False}],
                "evidence": "runtime"}


@pytest.fixture
async def desk(tmp_path, monkeypatch):
    tree = checkout(tmp_path / "checkout")
    saved = {"review_quiet_from": 0, "review_quiet_until": 0}
    app = SimpleNamespace(private=False)
    ctx = SimpleNamespace(main_db=connect(tmp_path / "main.db"), store=open_shared(tmp_path / "growth.db"),
                          bus=EventBus(), is_private=lambda: app.private, settings=SimpleNamespace(get=saved.get))
    checks, clock = Checks(), SimpleNamespace(now=START)
    monkeypatch.setattr(report, "EXAM", tmp_path / "exam.json")
    monkeypatch.setattr(build, "build_id", lambda: "b1")
    monkeypatch.setattr(reviews, "ZONE", BUCHAREST)
    monkeypatch.setattr(manifest, "packed", lambda: None)
    monkeypatch.setattr(manifest, "RUNNING_FROM", tree)
    monkeypatch.setattr(reviews, "sources", lambda: [("code", checks)])
    monkeypatch.setattr(growth_plugin, "idle_secs", lambda: 3600)  # the owner is away
    monkeypatch.setattr("psutil.sensors_battery", lambda: SimpleNamespace(power_plugged=True, percent=100), raising=False)
    monkeypatch.setattr("psutil.cpu_percent", lambda interval=None: 2.0)

    async def start():
        plugin = growth_plugin.GrowthPlugin(ctx)
        await plugin.setup()
        plugin.task.cancel()  # the test is the minute timer
        plugin.watcher.clock = lambda: clock.now
        return plugin

    made = SimpleNamespace(tree=tree, ctx=ctx, app=app, checks=checks, clock=clock, start=start, plugin=await start())
    made.plugin.watcher.page("review_auto", True)
    await made.plugin.tick()  # the first review of the clean checkout
    assert kinds(made) == ["first"] and source_watch.state(ctx.store)["reviewed"]
    yield made
    await made.plugin.teardown()
    ctx.store.close()
    ctx.main_db.close()


def kinds(desk) -> list[str]:
    return [kind for (kind,) in desk.ctx.store.execute("SELECT kind FROM review_runs ORDER BY started")]


def edit(desk, name: str, text: str):
    (desk.tree / "core" / name).write_text(text, encoding="utf-8")


async def at(desk, seconds: float):
    """The minute timer fires at START + seconds."""
    desk.clock.now = START + seconds
    await desk.plugin.tick()


def jobs(desk) -> list[tuple]:
    return desk.ctx.store.execute("SELECT type, status, outcome FROM jobs WHERE type='changed_files' ORDER BY id").fetchall()


def findings(desk) -> list[str]:
    return [one["where"] for one in desk.plugin.watcher.page("view")["review"]["findings"]]


async def test_every_edit_restarts_the_wait_and_the_review_comes_ten_quiet_minutes_after_the_last(desk):
    seen = []
    for moment, name, text in ((60, "one.py", "VALUE = 2\n"), (500, "one.py", "VALUE = 3\n"), (550, "two.py", "NEW = 1\n")):
        edit(desk, name, text)  # a second edit of a changed file, then a file git doesn't know yet
        await at(desk, moment)
        state = source_watch.state(desk.ctx.store)
        seen.append(state["seen"])
        assert state["since"] == START + moment
    assert len(set(seen)) == 3 and kinds(desk) == ["first"]
    await at(desk, 660)  # ten minutes after the first edit: not stable, the last one was at 550
    await at(desk, 550 + STABLE - 1)
    assert jobs(desk) == [] and kinds(desk) == ["first"]
    await at(desk, 550 + STABLE)
    assert jobs(desk) == [("changed_files", "done", "done")]
    await at(desk, 550 + STABLE + 60)  # the review queue's own next step
    assert kinds(desk) == ["first", "changed"] and desk.checks.runs == 2
    assert source_watch.state(desk.ctx.store)["reviewed"] == seen[-1]
    for later in (2000, 5000, 40000):  # nothing new: nothing is reviewed again
        await at(desk, later)
    assert kinds(desk) == ["first", "changed"] and len(jobs(desk)) == 1 and desk.checks.runs == 2
    assert desk.ctx.main_db.execute("SELECT COUNT(*) FROM history").fetchone()[0] == 0, "no chat turn was needed"
    assert desk.ctx.main_db.execute("SELECT COUNT(*) FROM usage").fetchone()[0] == 0, "and no model was asked"


async def test_a_source_that_comes_back_is_reviewed_again_and_what_was_said_about_the_other_goes(desk):
    first = source_watch.state(desk.ctx.store)["seen"]
    edit(desk, "one.py", "VALUE = 1  # BUG\n")  # A -> B
    await at(desk, 60)
    await at(desk, 60 + STABLE)
    await at(desk, 120 + STABLE)
    assert kinds(desk) == ["first", "changed"] and findings(desk) == ["core/one.py"]
    edit(desk, "one.py", "VALUE = 1\n")  # B -> A: the very content that was reviewed first
    await at(desk, 2000)
    state = source_watch.state(desk.ctx.store)
    assert state["seen"] == first and state["reviewed"] != first and state["generation"] == 3
    await at(desk, 2000 + STABLE)
    await at(desk, 2060 + STABLE)
    assert kinds(desk) == ["first", "changed", "changed"]
    assert findings(desk) == [], "the finding about B is not shown for A"
    assert source_watch.state(desk.ctx.store)["reviewed"] == first
    assert [status for _, status, _ in jobs(desk)] == ["done", "done"]


async def test_a_restart_keeps_the_wait_and_sees_what_changed_while_jarvis_was_closed(desk):
    edit(desk, "one.py", "VALUE = 2\n")
    await at(desk, 100)
    await desk.plugin.teardown()
    desk.plugin = await desk.start()  # Jarvis starts again five minutes later
    await at(desk, 400)
    assert source_watch.state(desk.ctx.store)["since"] == START + 100, "the wait didn't start again"
    await at(desk, 100 + STABLE)
    await at(desk, 160 + STABLE)
    assert kinds(desk) == ["first", "changed"]

    await desk.plugin.teardown()
    edit(desk, "three.py", "ADDED = 1\n")  # changed while Jarvis was closed
    desk.plugin = await desk.start()
    await at(desk, 5000)
    assert source_watch.state(desk.ctx.store)["since"] == START + 5000
    await at(desk, 5000 + STABLE)
    await at(desk, 5060 + STABLE)
    assert kinds(desk) == ["first", "changed", "changed"]


async def test_a_night_asleep_is_one_review_on_waking_not_one_per_missed_minute(desk):
    edit(desk, "one.py", "VALUE = 2\n")
    await at(desk, 60)
    for seconds in (9 * 3600, 9 * 3600 + 60, 9 * 3600 + 120, 9 * 3600 + 180):  # the PC slept for nine hours
        await at(desk, seconds)
    assert kinds(desk) == ["first", "changed"] and len(jobs(desk)) == 1 and desk.checks.runs == 2


async def test_private_chat_the_microphone_and_a_pause_hold_it_and_nothing_is_lost(desk):
    edit(desk, "one.py", "VALUE = 2\n")
    await at(desk, 60)
    desk.app.private = True
    edit(desk, "one.py", "VALUE = 3\n")
    await at(desk, 60 + STABLE)
    seen_in_private = source_watch.state(desk.ctx.store)
    assert seen_in_private["since"] == START + 60 and jobs(desk) == [], "nothing is read or queued in private chat"
    desk.app.private = False
    await at(desk, 2000)  # the edit made meanwhile is seen now, and waits its own ten minutes
    assert source_watch.state(desk.ctx.store)["since"] == START + 2000

    await desk.ctx.bus.publish("engine", {"type": "status", "value": "listening"})  # the owner is talking
    await at(desk, 2000 + STABLE)
    assert jobs(desk) == []
    held = [one for one in planner.held(desk.ctx.store, desk.clock.now, desk.plugin.pc_facts(desk.clock.now))
            if one["type"] == "changed_files"]
    assert [one["why"] for one in held] == ["The microphone is in use"]
    await desk.ctx.bus.publish("engine", {"type": "status", "value": "idle"})

    planner.pause(desk.ctx.store, desk.clock.now, desk.clock.now + 3600)  # the owner paused Growth for an hour
    await at(desk, 2060 + STABLE)
    assert jobs(desk) == [] and kinds(desk) == ["first"]
    await at(desk, 2060 + STABLE + 3600)
    await at(desk, 2120 + STABLE + 3600)
    assert kinds(desk) == ["first", "changed"] and desk.checks.runs == 2


async def test_a_source_edited_during_its_review_is_not_called_reviewed(desk):
    edit(desk, "one.py", "VALUE = 2\n")
    await at(desk, 60)
    await at(desk, 60 + STABLE)
    desk.checks.during = lambda: edit(desk, "one.py", "VALUE = 2  # BUG\n")  # the owner saves in the middle
    await at(desk, 120 + STABLE)
    desk.checks.during = None
    state = source_watch.state(desk.ctx.store)
    assert kinds(desk) == ["first", "changed"] and state["reviewed"] != state["seen"]
    assert state["since"] == START + 120 + STABLE, "the wait began again with that edit"
    await at(desk, 120 + 2 * STABLE)
    await at(desk, 180 + 2 * STABLE)
    assert kinds(desk) == ["first", "changed", "changed"] and findings(desk) == ["core/one.py"]
    state = source_watch.state(desk.ctx.store)
    assert state["reviewed"] == state["seen"]


async def test_a_change_takes_back_the_review_that_was_asked_for_the_source_before(desk):
    edit(desk, "one.py", "VALUE = 2\n")
    await at(desk, 60)
    desk.clock.now = START + 60 + STABLE
    desk.plugin.watcher.look_at_source()
    desk.plugin.watcher.more()  # asks for the review (nudge), which the next minute would run
    assert reviews.state(desk.ctx.store)["nudge"] == 1
    edit(desk, "one.py", "VALUE = 3\n")
    await at(desk, 120 + STABLE)
    assert reviews.state(desk.ctx.store)["nudge"] == 0 and kinds(desk) == ["first"]
    queued = planner.enqueue(desk.ctx.store, desk.clock.now, {"type": "changed_files", "source": "older", "period": "0"})
    edit(desk, "one.py", "VALUE = 4\n")
    await at(desk, 200 + STABLE)
    assert planner.one(desk.ctx.store, queued["id"])["status"] == "cancelled"


async def test_taking_the_source_folder_away_ends_the_watching(desk, monkeypatch):
    edit(desk, "one.py", "VALUE = 2\n")
    await at(desk, 60)
    monkeypatch.setattr(manifest, "RUNNING_FROM", None)  # an installed app, and the owner removes the folder
    desk.plugin.watcher.page("review_source", "")
    await at(desk, 60 + STABLE)
    await at(desk, 120 + STABLE)
    state = source_watch.state(desk.ctx.store)
    assert state["seen"] == "" and state["reviewed"] == "" and jobs(desk) == [] and kinds(desk) == ["first"]
    assert desk.plugin.pc_facts(desk.clock.now)["source_digest"] == ""


def test_the_fingerprint_follows_content_not_git(tmp_path):
    tree, cache = checkout(tmp_path / "checkout"), {}
    start, files = source_watch.fingerprint(tree, cache)
    assert files == 2 and source_watch.fingerprint(tree, cache) == (start, 2)
    seen = {start}

    def changed(what) -> str:
        found = source_watch.fingerprint(tree, cache)[0]
        assert found not in seen, what
        seen.add(found)
        return found

    (tree / "core" / "one.py").write_text("VALUE = 2\n", encoding="utf-8")
    changed("an edit")
    (tree / "core" / "new.py").write_text("X = 1\n", encoding="utf-8")
    changed("a file git doesn't know")
    (tree / "core" / "new.py").rename(tree / "core" / "renamed.py")
    changed("a rename")
    (tree / "core" / "renamed.py").unlink()
    (tree / "core" / "one.py").write_text("VALUE = 1\n", encoding="utf-8")
    assert source_watch.fingerprint(tree, cache)[0] == start, "the same content again is the same fingerprint"
    assert set(cache) == {"core/build.py", "core/one.py"}

    for outside in ("notes.txt", "core/.env", "core/secret_key.py", "data/x.py", "core/__pycache__/one.py", "core/big.bin"):
        path = tree / outside
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("TOKEN = 'x'\n", encoding="utf-8")
    assert source_watch.fingerprint(tree, cache)[0] == start, "files a review may not read change nothing"
    assert source_watch.fingerprint(tmp_path / "nowhere", {}) == ("", 0)


def test_only_changed_files_are_read_again(tmp_path, monkeypatch):
    tree, cache, read = checkout(tmp_path / "checkout"), {}, []
    real = type(tree).read_bytes
    monkeypatch.setattr(type(tree), "read_bytes", lambda path: read.append(path.name) or real(path))
    source_watch.fingerprint(tree, cache)
    assert sorted(read) == ["build.py", "one.py"]
    read.clear()
    source_watch.fingerprint(tree, cache)
    assert read == []
    (tree / "core" / "one.py").write_text("VALUE = 22\n", encoding="utf-8")
    source_watch.fingerprint(tree, cache)
    assert read == ["one.py"]


async def test_the_look_at_the_files_never_holds_the_rooms_lock(desk, monkeypatch):
    watcher, free = desk.plugin.watcher, []
    real = source_watch.fingerprint

    def slow(root, cache):
        def room():  # the window asking for the room while the files are read
            got = watcher.lock.acquire(timeout=2)
            free.append(got)
            if got:
                watcher.lock.release()

        other = threading.Thread(target=room)
        other.start()
        other.join()
        return real(root, cache)

    monkeypatch.setattr(source_watch, "fingerprint", slow)
    edit(desk, "one.py", "VALUE = 2\n")
    await at(desk, 60)
    assert free and all(free)


async def test_the_pc_is_described_by_what_was_observed_or_not_at_all(desk, monkeypatch):
    facts = desk.plugin.pc_facts(desk.clock.now)
    assert facts["locked"] is None, "not Windows: whether the screen is locked is unknown, never 'no'"
    assert facts["new_evidence"] is None
    assert facts["online"] in (True, False)
    monkeypatch.setattr("psutil.net_if_stats", lambda: {"lo": SimpleNamespace(isup=True)})
    assert desk.plugin.pc_facts(desk.clock.now)["online"] is False
    monkeypatch.setattr("psutil.net_if_stats", lambda: {"lo": SimpleNamespace(isup=True), "eth0": SimpleNamespace(isup=True)})
    assert desk.plugin.pc_facts(desk.clock.now)["online"] is True
    monkeypatch.setattr("psutil.net_if_stats", lambda: 1 / 0)
    assert desk.plugin.pc_facts(desk.clock.now)["online"] is None
    desk.ctx.store.execute("INSERT INTO jobs (key, type, status, created, started, ended, active_ms) VALUES "
                           "('k', 'watchlist', 'done', ?, ?, ?, 4200)", (desk.clock.now,) * 3)
    assert desk.plugin.pc_facts(desk.clock.now)["active_ms_today"] == planner.active_today(desk.ctx.store, desk.clock.now) > 0

    store, now = desk.ctx.store, desk.clock.now
    unknown = planner.FACTS | {"online": None, "locked": None, "on_ac": True, "idle_secs": 3600}
    state = planner._load(store, now, unknown)
    assert planner._blocked(state, now, unknown, "watchlist") == "Can't tell whether the PC is online"
    assert planner._blocked(state, now, unknown, "visual") == "Can't tell whether the PC is unlocked"
    assert planner._blocked(state, now, unknown | {"online": False}, "watchlist") == "Waiting for the internet"
    assert planner._blocked(state, now, unknown | {"locked": True}, "visual") == "Waiting for the PC to be unlocked"


async def test_the_schedule_shows_only_what_the_minute_timer_really_starts(desk):
    edit(desk, "one.py", "VALUE = 2\n")
    await at(desk, 60)
    shown = center.schedule(desk.plugin.watcher, desk.clock.now)
    assert {one["type"] for one in shown["day"]} <= {*center.DISPATCHED, "idle"}
    assert {one["type"] for one in shown["held"]} <= set(center.DISPATCHED)
    assert shown["next"]["type"] in ("", *center.DISPATCHED)
    assert any(one["type"] == "changed_files" and one["at"] == START + 60 + STABLE for one in shown["day"])


def test_a_second_window_keeps_one_state(tmp_path):
    store = open_shared(tmp_path / "growth.db")
    ctx = SimpleNamespace(main_db=connect(tmp_path / "main.db"), store=store, is_private=lambda: False)
    Watcher(ctx)
    source_watch.observe(store, 10, "aaaa", 3)
    Watcher(ctx)  # the next start creates nothing anew
    assert source_watch.state(store)["seen"] == "aaaa" and source_watch.state(store)["generation"] == 1
    assert source_watch.mark_reviewed(store, 20, "bbbb") is False and source_watch.mark_reviewed(store, 20, "aaaa") is True
    store.close()
    ctx.main_db.close()
