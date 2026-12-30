"""Round 4 / 02: Jarvis is reviewed also when its owner hasn't used it. The queue (plugins/growth/reviews.py)
with a pretend clock, stand-in sources and a temporary profile: no conversation rows, no key, no network."""
import json
import threading
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from core import build
from core.db import connect, open_shared
from plugins.growth import manifest, report, reviews
from plugins.growth.watcher import Watcher
from tests.test_first_plugins import jarvis  # noqa: F401

DAY = 86400
BUCHAREST = ZoneInfo("Europe/Bucharest")
MONDAY = datetime(2026, 3, 2, 9, 0, tzinfo=BUCHAREST).timestamp()  # four weeks before the clocks go forward
FOUND = {"rule": "settings.search.misses_action", "component": "settings", "build": "b1", "kind": "ui",
         "where": "ui/web/prefs.js:settingTargets", "observed": "Searching for OpenRouter finds nothing.",
         "consequence": "The owner can't find where to add a service.", "confidence": "verified",
         "proposal": "List actions as well as fields.", "test": "Type OpenRouter, press Enter: Model has the focus.",
         "fingerprint": "settings.search.misses_action|settings|openrouter", "evidence": ["capture:1f3a"]}


class Source:
    """A stand-in check. It works only when what it looks at changed (scope["cache"]), like the real ones."""

    def __init__(self, name, findings=(), wait=None):
        self.name, self.findings, self.wait = name, list(findings), wait
        self.calls, self.worked, self.version = [], 0, 1

    def __call__(self, scope):
        self.calls.append(scope["area"])
        key = f"{self.name}:{scope['build']}:{self.version}"
        reused = key in scope["cache"]
        if not reused:
            if self.wait:
                self.wait(scope)
            self.worked += 1
            scope["cache"][key] = "done"
        if scope["stop"]():
            return {"findings": [], "checked": [], "evidence": "runtime"}
        return {"findings": [dict(one, build=scope["build"]) for one in self.findings],
                "checked": [{"check": self.name, "what": f"The {self.name} checks", "reused": reused}],
                "evidence": "runtime"}


@pytest.fixture
def room(tmp_path, monkeypatch):
    db = connect(tmp_path / "test.db")
    store = open_shared(tmp_path / "growth.db")
    app = SimpleNamespace(private=False)
    ctx = SimpleNamespace(main_db=db, store=store, is_private=lambda: app.private)
    monkeypatch.setattr(report, "EXAM", tmp_path / "exam.json")
    monkeypatch.setattr(build, "build_id", lambda: "b1")
    monkeypatch.setattr(reviews, "ZONE", BUCHAREST)
    monkeypatch.setattr(manifest, "packed", lambda: None)
    code, ui = Source("code"), Source("ui")
    monkeypatch.setattr(reviews, "sources", lambda: [("code", code), ("ui", ui)])
    clock = SimpleNamespace(now=MONDAY)
    watcher = Watcher(ctx)
    watcher.clock = lambda: clock.now
    watcher.source_root = lambda: None
    yield SimpleNamespace(db=db, store=store, watcher=watcher, app=app, code=code, ui=ui, clock=clock, ctx=ctx,
                          tmp=tmp_path)
    store.close()
    db.close()


def view(room, action="view", value=None):
    return room.watcher.page(action, value)


def runs(room):
    return room.store.execute("SELECT kind, outcome, area FROM review_runs ORDER BY started").fetchall()


def test_an_empty_profile_is_reviewed_without_a_single_conversation(room):
    """Before: Growth on, an empty talk log, looked at on days 0, 1 and 7: no ideas and no trace of any review."""
    room.code.findings = [FOUND]
    for day in (0, 1, 7):
        room.clock.now = MONDAY + day * DAY
        room.watcher.review()
        assert view(room)["ideas"] == [] and view(room)["review"]["auto"] is False
    assert runs(room) == [], "nothing runs before the owner says so"

    view(room, "review_auto", True)
    room.watcher.review()
    seen = view(room)["review"]
    assert runs(room) == [("first", "done", "all")]
    assert [one["rule"] for one in seen["findings"]] == ["settings.search.misses_action"]
    assert seen["status"] == "1 new issue" and seen["last"]["found"] == 1 and seen["last"]["ended"] == room.clock.now
    assert room.db.execute("SELECT COUNT(*) FROM turns").fetchone()[0] == 0
    assert room.db.execute("SELECT COUNT(*) FROM history").fetchone()[0] == 0, "no chat turn is made up"
    assert room.db.execute("SELECT COUNT(*) FROM usage").fetchone()[0] == 0, "and nothing was spent"


def test_a_clean_build_says_no_new_issues_and_what_was_checked(room):
    view(room, "review_auto", True)
    room.watcher.review()
    seen = view(room)["review"]
    assert seen["status"] == "No new issues" and seen["findings"] == []
    assert [(one["check"], one["reused"]) for one in seen["last"]["checked"]] == [("code", False), ("ui", False)]
    assert seen["coverage"]["state"] == "limited" and "source" in seen["coverage"]["words"].lower()
    room.clock.now += 3600  # the page is opened an hour later: the review's own time stays
    assert view(room)["review"]["last"]["ended"] == MONDAY


def test_a_week_and_a_month_without_use_never_repeat_the_work(room):
    view(room, "review_auto", True)
    room.watcher.review()
    for minute in range(1, 6):  # the minute timer goes on
        room.clock.now = MONDAY + minute * 60
        room.watcher.review()
    assert len(runs(room)) == 1
    for day in range(1, 36):
        room.clock.now = MONDAY + day * DAY
        room.watcher.review()
    kinds = [kind for kind, _, _ in runs(room)]
    assert kinds.count("first") == 1 and kinds.count("weekly") == 5
    assert (room.code.worked, room.ui.worked) == (1, 1), "unchanged inputs are never worked on again"
    idle = [area for kind, _, area in runs(room) if kind == "idle"]
    assert idle[0:10:2] == list(reviews.AREAS), "while idle it goes round the areas, every second time"
    assert set(idle[1:10:2]) <= {"voice", "setup", "phone calls", "all"}, "and in between the area that waited longest"
    last = view(room)["review"]["last"]
    assert all(one["reused"] for one in last["checked"])


def test_seven_missed_weeks_are_caught_up_once(room):
    view(room, "review_auto", True)
    room.watcher.review()
    room.clock.now = MONDAY + 50 * DAY  # the PC was off all that time
    for _ in range(5):
        room.watcher.review()
        room.clock.now += 60
    assert [kind for kind, _, _ in runs(room)] == ["first", "weekly"]
    due = datetime.fromtimestamp(view(room)["review"]["due"], BUCHAREST)
    assert (due.weekday(), due.hour) == (6, 10) and 0 < due.timestamp() - room.clock.now <= 7 * DAY


def test_the_weekly_review_keeps_its_hour_across_the_clock_change_and_midnight(room):
    view(room, "review_auto", True)
    room.watcher.review()
    due = []
    for week in range(5):  # the clocks go forward on 29 March 2026
        room.clock.now = view(room)["review"]["due"] + 1
        room.watcher.review()
        due.append(datetime.fromtimestamp(view(room)["review"]["due"], BUCHAREST))
    assert {(one.weekday(), one.hour, one.minute) for one in due} == {(6, 10, 0)}
    assert len({one.utcoffset() for one in due}) == 2, "the weeks really cross the change"
    room.clock.now = datetime(2026, 4, 11, 23, 59, 30, tzinfo=BUCHAREST).timestamp()
    before = len(runs(room))
    room.watcher.review()
    room.clock.now += 60  # past midnight
    room.watcher.review()
    assert len(runs(room)) - before <= 1


def test_a_clock_set_back_or_forward_never_doubles_the_work(room):
    view(room, "review_auto", True)
    room.watcher.review()
    room.clock.now = MONDAY - 400 * DAY  # the PC's clock was wrong
    room.watcher.review()
    room.clock.now = MONDAY + 2
    room.watcher.review()
    assert len(runs(room)) == 1


def test_a_new_build_gets_one_focused_review(room, monkeypatch):
    view(room, "review_auto", True)
    room.watcher.review()
    monkeypatch.setattr(build, "build_id", lambda: "b2")
    room.clock.now += 120
    room.watcher.review()
    room.clock.now += 60
    room.watcher.review()
    assert [kind for kind, _, _ in runs(room)] == ["first", "build"]
    assert (room.code.worked, room.ui.worked) == (2, 2)
    assert view(room)["review"]["last"]["build"] == "b2"


def test_two_windows_do_the_review_once(room):
    view(room, "review_auto", True)
    other = Watcher(room.ctx)
    other.clock, other.source_root = room.watcher.clock, room.watcher.source_root
    started, go = threading.Event(), threading.Event()
    room.code.wait = lambda scope: (started.set(), go.wait(5))
    first = threading.Thread(target=room.watcher.review)
    first.start()
    assert started.wait(5)
    other.review()  # the second window, while the first one is at work
    assert view(room)["review"]["stage"] != "idle"
    go.set()
    first.join(5)
    other.review()
    assert runs(room) == [("first", "done", "all")] and room.code.worked == 1


def test_a_review_cut_by_a_crash_is_caught_up_once(room):
    view(room, "review_auto", True)

    def dies(scope):
        raise SystemExit("Jarvis was closed")

    room.code.wait = dies
    with pytest.raises(SystemExit):
        room.watcher.review()
    assert view(room)["review"]["stage"] != "idle"
    room.code.wait = None
    again = Watcher(room.ctx)  # the next start
    again.clock, again.source_root = room.watcher.clock, room.watcher.source_root
    room.clock.now += 30
    again.review()
    assert runs(room) == [("first", "running", "all")], "the other one's lease still holds"
    room.clock.now += reviews.LEASE_SECS
    again.review()
    room.clock.now += 60
    again.review()
    assert [(kind, outcome) for kind, outcome, _ in runs(room)] == [("first", "interrupted"), ("first", "done")]
    assert "closed" in room.store.execute("SELECT why FROM review_runs").fetchone()[0]


@pytest.mark.parametrize(("busy", "words"), [
    ("a call", "Waiting for a quiet moment"), ("Jarvis is speaking", "Waiting for a quiet moment"),
    ("dictation", "Waiting for a quiet moment"), ("quiet hours", "Waiting for a quiet moment"),
    ("heavy work", "Waiting for the PC"), ("a low battery", "Waiting for the PC")])
def test_a_review_waits_for_speech_calls_and_the_pc(room, busy, words):
    view(room, "review_auto", True)
    room.watcher.busy = lambda manual=False: ("" if manual and busy in ("quiet hours", "heavy work", "a low battery") else busy)
    room.watcher.review()
    seen = view(room)["review"]
    assert runs(room) == [] and seen["status"] == words and busy in seen["why"]
    assert (room.code.calls, room.ui.calls) == ([], []), "nothing was read"
    room.watcher.busy = lambda manual=False: ""
    room.clock.now += 60
    room.watcher.review()
    assert runs(room) == [("first", "done", "all")]


def test_speech_in_the_middle_ends_the_review_at_once_and_nothing_of_it_is_kept(room):
    view(room, "review_auto", True)
    room.code.findings = [FOUND]
    room.ui.wait = lambda scope: setattr(room.watcher, "busy", lambda manual=False: "Jarvis is speaking")
    room.watcher.review()
    seen = view(room)["review"]
    assert runs(room) == [("first", "interrupted", "all")] and seen["findings"] == []
    assert seen["status"] == "Waiting for a quiet moment" and seen["stage"] == "idle"
    room.watcher.busy = lambda manual=False: ""
    room.clock.now += reviews.RETRY_SECS + 1
    room.watcher.review()
    assert [outcome for _, outcome, _ in runs(room)] == ["interrupted", "done"]
    assert len(view(room)["review"]["findings"]) == 1


def test_private_halfway_drops_the_result(room):
    view(room, "review_auto", True)
    room.code.findings = [FOUND]
    room.ui.wait = lambda scope: setattr(room.app, "private", True)
    room.watcher.review()
    assert view(room) == {"private": True}
    room.app.private = False
    seen = view(room)["review"]
    assert seen["findings"] == [] and runs(room) == [("first", "interrupted", "all")]
    assert "Private" in seen["why"]
    assert room.watcher.review_status(room.clock.now, private=True) == "Paused in Private"


def test_stop_ends_it_and_it_is_not_tried_again_before_the_next_week(room):
    view(room, "review_auto", True)
    room.code.findings = [FOUND]
    room.ui.wait = lambda scope: room.watcher.page("review_stop")
    room.watcher.review()
    assert runs(room) == [("first", "stopped", "all")] and view(room)["review"]["findings"] == []
    for minute in range(1, 30):
        room.clock.now += 60
        room.watcher.review()
    assert len(runs(room)) == 1
    room.ui.wait = None
    view(room, "review_now")  # the owner's own word starts it again
    room.watcher.review()
    assert [kind for kind, _, _ in runs(room)] == ["first", "now"]
    assert len(view(room)["review"]["findings"]) == 1


def test_growth_off_and_the_one_switch_stop_every_review(room):
    view(room, "review_auto", True)
    view(room, "review_auto", False)  # one action
    room.clock.now += 30 * DAY
    room.watcher.review()
    assert runs(room) == [] and view(room)["review"]["status"] == "Reviews are off"
    view(room, "review_auto", True)
    view(room, "toggle", False)
    room.watcher.review()
    assert runs(room) == []
    with pytest.raises(ValueError):
        view(room, "review_auto", "yes")


def test_run_now_says_what_would_be_reused_and_a_recheck_does_the_work_again(room):
    view(room, "review_auto", True)
    room.watcher.review()
    would = view(room, "review_preview")["review"]["would"]
    assert [(one["check"], one["reused"]) for one in would] == [("code", True), ("ui", True)]
    view(room, "review_now")
    room.watcher.review()
    assert (room.code.worked, room.ui.worked) == (1, 1)
    view(room, "review_now", {"recheck": True})
    room.watcher.review()
    assert (room.code.worked, room.ui.worked) == (2, 2)
    assert [kind for kind, _, _ in runs(room)] == ["first", "now", "now"]


def test_a_finding_that_is_gone_goes_and_later_and_never_hold(room):
    view(room, "review_auto", True)
    room.code.findings = [FOUND, dict(FOUND, rule="calls.late_ticket", fingerprint="calls.late_ticket|phone|a")]
    room.watcher.review()
    assert len(view(room)["review"]["findings"]) == 2
    view(room, "never", FOUND["fingerprint"])
    assert [one["rule"] for one in view(room)["review"]["findings"]] == ["calls.late_ticket"]
    room.code.findings, room.code.version = [FOUND], 2  # the second one was fixed
    view(room, "review_now")
    room.watcher.review()
    assert view(room)["review"]["findings"] == [] and view(room)["review"]["status"] == "No new issues"


def test_what_a_source_gives_is_checked_before_it_is_kept(room):
    view(room, "review_auto", True)
    room.code.findings = [FOUND, dict(FOUND, where="C:\\Users\\someone\\jarvis\\ui\\web\\prefs.js", fingerprint="a"),
                          dict(FOUND, kind="rumour", fingerprint="b"), {"rule": "half"},
                          dict(FOUND, observed="x" * 5000, fingerprint="c")]

    def breaks(scope):
        raise ValueError("a check that is broken")

    room.ui.wait = breaks
    room.watcher.review()
    seen = view(room)["review"]
    assert [one["fingerprint"] for one in seen["findings"]] == [FOUND["fingerprint"]]
    assert seen["last"]["rejected"] == 4
    assert {"check": "ui", "what": "This check failed (ValueError)", "reused": False, "state": "failed"} in seen["last"]["checked"]
    assert seen["last"]["outcome"] == "incomplete", "a review with a broken check never counts as a whole one"


def source_tree(folder, commit="b1"):
    (folder / "core").mkdir(parents=True)
    (folder / ".git").mkdir()
    (folder / ".git" / "HEAD").write_text(commit + "0" * 33, encoding="utf-8")
    (folder / "pyproject.toml").write_text('[project]\nname = "jarvis"\nversion = "0.10.0"\n', encoding="utf-8")
    (folder / "core" / "build.py").write_text("def build_id():\n    return 'x'\n", encoding="utf-8")
    (folder / ".env").write_text("OPENAI_API_KEY=sk-dummy-secret-1234567890", encoding="utf-8")
    (folder / "data").mkdir()
    (folder / "data" / "jarvis.db").write_text("the owner's words", encoding="utf-8")
    return folder


def test_the_manifest_has_no_source_no_paths_of_this_pc_and_no_secrets(room, monkeypatch):
    tree = source_tree(room.tmp / "checkout")
    room.code.findings = [FOUND]
    made = manifest.make(tree, "b1", reviews.sources(), clean=True)
    text = json.dumps(made)
    assert made["build"] == "b1" and made["version"] == manifest.VERSION
    assert made["files"] == 2 and "core/build.py" in made["paths"] and ".env" not in text and "data/" not in text
    assert made["symbols"]["core/build.py"] == ["build_id"]
    assert made["rules"] == ["settings.search.misses_action"] and made["counts"] == {"ui": 1}
    assert str(room.tmp) not in text and "sk-dummy" not in text and "return 'x'" not in text and "owner's words" not in text
    assert manifest.usable(made, "b1") == "" and manifest.usable(made, "b1+dirty") == ""
    assert "another build" in manifest.usable(made, "b2")
    assert "changed" in manifest.usable(dict(made, counts={"ui": 0}), "b1")
    assert "newer" in manifest.usable(dict(made, version=99), "b1") and "no review" in manifest.usable(None, "b1")
    path = manifest.write(room.tmp / "stamp", tree, "b1")
    assert manifest.read(path)["build"] == "b1"
    (room.tmp / "stamp" / manifest.NAME).write_text("{not json", encoding="utf-8")
    assert manifest.read(path) is None


def test_what_can_be_seen_is_said_build_only_matching_source_another_version_or_nothing(room, monkeypatch):
    view(room, "review_auto", True)
    packed = manifest.make(source_tree(room.tmp / "made"), "b1", [("code", Source("code", [FOUND]))], clean=True)

    monkeypatch.setattr(manifest, "packed", lambda: packed)  # the installed app, no source
    room.watcher.review()
    seen = view(room)["review"]
    assert seen["coverage"] == {"state": "build_only", "words": "Build evidence only"}
    assert [(one["rule"], one["evidence_kind"]) for one in seen["findings"]] == [("settings.search.misses_action", "build")]
    assert room.code.calls == ["all"] and room.watcher.last_scope["root"] is None

    stale = manifest.make(room.tmp / "made", "b0", [], clean=True)  # the manifest of another build
    monkeypatch.setattr(manifest, "packed", lambda: stale)
    view(room, "review_now")
    room.watcher.review()
    seen = view(room)["review"]
    assert seen["coverage"]["state"] == "limited" and "another build" in seen["coverage"]["words"]
    assert [bool(one.get("stale")) for one in seen["findings"]] == [True] and seen["last"]["checked"], \
        "what nobody could look at again stays, marked stale; what can still be checked is checked"

    monkeypatch.setattr(manifest, "packed", lambda: packed)
    tree = source_tree(room.tmp / "checkout")
    room.watcher.source_root = lambda: manifest.checkout(tree, "b1")
    monkeypatch.setattr(manifest, "is_dirty", lambda root: False)
    view(room, "review_now")
    room.watcher.review()
    assert view(room)["review"]["coverage"] == {"state": "running_build", "words": "Checked against the source of the running build"}
    assert room.watcher.last_scope["root"] == tree

    (tree / ".git" / "HEAD").write_text("c9" + "0" * 38, encoding="utf-8")  # the checkout moved on
    view(room, "review_now")
    room.watcher.review()
    seen = view(room)["review"]
    assert seen["coverage"] == {"state": "source_ahead", "words": "Source version differs"}
    assert room.watcher.last_scope["root"] == tree

    for wrong in (room.tmp / "nowhere", room.tmp):  # missing, and a folder that is no Jarvis
        with pytest.raises(ValueError):
            view(room, "review_source", str(wrong))
    assert manifest.checkout(room.tmp / "nowhere", "b1")["root"] is None


def test_a_checkout_the_owner_chose_is_kept_and_only_its_allowed_files_are_seen(room, monkeypatch):
    tree = source_tree(room.tmp / "checkout")
    (tree / "outside.txt").write_text("x", encoding="utf-8")
    del room.watcher.source_root  # the watcher's own way
    monkeypatch.setattr(manifest, "RUNNING_FROM", None)
    monkeypatch.setattr(manifest, "is_dirty", lambda root: False)
    seen = view(room, "review_source", str(tree))["review"]
    assert seen["source"] == "checkout" and str(room.tmp) not in json.dumps(seen)
    assert [path for path, _ in manifest.allowed(tree)] == ["core/build.py", "pyproject.toml"]
    assert view(room, "review_source", "")["review"]["source"] == ""


async def test_the_plugin_knows_what_comes_before_a_review(jarvis, monkeypatch):  # noqa: F811
    """The real plugin: the voice engine's state, a phone's live line and what a restart would cut off hold
    every review back; the quiet hours and the PC only the ones Jarvis starts itself."""
    plugin = jarvis.manager.plugins["growth"].plugin
    bus = jarvis.manager.bus
    assert plugin.busy_with() == ""
    for value, words in (("speaking", "Jarvis is speaking"), ("listening", "you are talking"), ("thinking", "Jarvis is answering")):
        await bus.publish("engine", {"type": "status", "value": value})
        assert plugin.busy_with() == plugin.busy_with(manual=True) == words
    await bus.publish("engine", {"type": "user", "text": "what the user said is not looked at"})
    await bus.publish("engine", {"type": "status", "value": "idle"})
    await bus.publish("live_call", {"device": 1})
    assert plugin.busy_with(manual=True) == "a call"
    await bus.publish("live_call_end", {})
    assert plugin.busy_with() == ""

    async def a_job(event):
        event["busy"].append("a job on your screen")

    stop = bus.subscribe("may_close", a_job)
    await plugin.look_around()
    assert plugin.busy_with(manual=True) == "a job on your screen"
    stop()
    monkeypatch.setattr("psutil.cpu_percent", lambda interval=None: 97.0)
    monkeypatch.setattr("psutil.sensors_battery", lambda: None, raising=False)
    await plugin.look_around()
    assert plugin.busy_with() == "heavy work" and plugin.busy_with(manual=True) == ""
    monkeypatch.setattr("psutil.sensors_battery", lambda: SimpleNamespace(power_plugged=False, percent=9), raising=False)
    await plugin.look_around()
    assert plugin.busy_with() == "a low battery"
    monkeypatch.setattr("psutil.sensors_battery", lambda: SimpleNamespace(power_plugged=True, percent=9), raising=False)
    monkeypatch.setattr("psutil.cpu_percent", lambda interval=None: 3.0)
    await plugin.look_around()
    hour = datetime.now().hour
    plugin.ctx.settings.set("review_quiet_from", hour)
    plugin.ctx.settings.set("review_quiet_until", (hour + 1) % 24)
    assert plugin.busy_with() == "quiet hours" and plugin.busy_with(manual=True) == ""
    plugin.ctx.settings.set("review_quiet_until", hour)
    assert plugin.busy_with() == ""
    before = jarvis.manager.db.execute("SELECT COUNT(*) FROM history").fetchone()[0]
    await plugin.tick()  # reviews are off: the minute timer does nothing more than before
    assert plugin.watcher.page("view")["review"]["status"] == "Reviews are off"
    assert jarvis.manager.db.execute("SELECT COUNT(*) FROM history").fetchone()[0] == before


def test_cancel_waiting_request_clears_reason_and_queue_clock(room):
    room.watcher.busy = lambda manual=False: "you are talking"
    view(room, "review_now")
    room.watcher.review()
    assert view(room)["review"]["progress"]["queued"]
    cancelled = view(room, "review_stop")["review"]
    assert cancelled["status"] == "Reviews are off"
    assert not cancelled["progress"]["why"] and not cancelled["progress"]["queued"]
    assert reviews.state(room.store)["wanted_at"] is None


def test_disabled_growth_does_not_save_a_late_review_click(room):
    view(room, "toggle", False)
    view(room, "review_now")
    view(room, "toggle", True)
    room.watcher.review()
    assert runs(room) == []
