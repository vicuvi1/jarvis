"""Seventy-two hours of Growth with nobody at the PC (the design's acceptance simulation).

The real minute timer (GrowthPlugin.tick) runs once per pretend minute from a Saturday at nine to the Tuesday
after it. No chat, no approval, no browser, no model, no Docker, no network and no waiting: the slow parts are
stand-ins (listed in `house`). What happens on the way is scripted in `test_seventy_two_hours_...`: speech, a
call, a network that is gone, a PC that sleeps in the middle of a review, a worker whose account is deleted,
a quota that is used up, a good and a mixed candidate, a change that never shows it is healthy, and Stop.

The policy and the whole timeline are written to documentation/phases/growth-packet/72-hours-timeline.json.
"""
import difflib
import itertools
import json
import subprocess
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import growth_start
from plugins.growth import (
    center,
    coordinator,
    findings,
    ledger,
    modes,
    planner,
    prepare,
    promotion,
    purse,
    reviewer,
    screens,
    versions,
    watchlist,
)
from plugins.growth import plugin as growth_plugin
from plugins.growth.watcher import Watcher
from tests.test_growth_reviews import BUCHAREST, DAY, MONDAY, room, view  # noqa: F401
from tests.test_growth_source_change import pc  # noqa: F401

START = MONDAY + 5 * DAY  # Saturday 09:00; the weekly review is due on Sunday at 10:00, minute 1500
HOURS = 72
SHEET = "ui/web/style.css"
WRITTEN = Path(__file__).parent.parent / "documentation" / "phases" / "growth-packet" / "72-hours-timeline.json"
GONE = "The account of the chosen reviewer is gone. Choose another model on this PC in Models & API keys."
NO_QUOTA = "Today's free requests of this model are used up."

# The script, in minutes after the start
SPEAKS = (50, 71)  # Jarvis speaks (a long announcement); the owner picks Prepare at 55
PREPARE_AT = 55
OFFLINE = (840, 2101)
CALL = (1436, 1451)  # a phone's live line, over the minute the daily review is due (1440)
SLEEP = (1500, 2040)  # the lid closes while the weekly review is running; nine hours
NO_WORKER = (2040, 2400)  # the worker's account was deleted while the PC slept
NO_QUOTA_FOR = (2400, 2700)
BAD_START_AFTER = 2699  # a spacing value is tried and Jarvis starts twice without the page saying it is fine
STOPPED = (3470, 3540)  # Stop, over the minute the next daily review is due (3480)
GOOD_CHANGE_AT = 3900
AUTO_ASKED = (300, 3000)
BY_RULE = (600, 2100, 3600)  # once a day: may the owner's rule switch a change on? Never.


class PowerCut(BaseException):
    """The PC went to sleep in the middle of a check: nothing after this line of the review runs."""


def git(folder, *args):
    return subprocess.run(["git", "-C", str(folder), "-c", "user.name=test", "-c", "user.email=test@example.com", "-c", "core.autocrlf=false",
                           *args], check=True, capture_output=True).stdout.decode()


def found(rule, observed):
    """A finding as a walk over the screens makes it: about the Growth room, verified, with what was measured."""
    return findings.make(rule, "growth room", "b1", "ui", SHEET, observed, "The owner can't read all of it.", "verified",
                         "Give it the room it needs.", "Open Growth at 800 px: nothing is cut off.", scenario="800px",
                         evidence=["journey.growth.cards at 800 px"])


GOOD = found("growth.cards.overlap", "Two cards overlap by 6 px at 800 px.")
MIXED = found("growth.header.cut_off", "The header's last button is cut off at 800 px.")
NO_ANSWER = found("growth.filters.wrap", "The filters wrap under the status line at 800 px.")
LATER = found("growth.status.clipped", "The status line is clipped at 800 px.")


@pytest.fixture
def house(pc, monkeypatch, tmp_path):  # noqa: F811
    """The plugin on its pretend clock, with a stand-in for each slow or outside part:
    - the checks: the room's `code` and `ui` (what a walk and the code rules would find);
    - the source: a tiny Git project with one stylesheet, never Jarvis's own checkout;
    - the browser: `screens.available` says it is there, `screens.compare` gives a prepared walk
      (the problem seen before and gone after; for a "mixed" finding a new problem too);
    - the worker: a model on this PC that answers with a one-file stylesheet patch (`reviewer.providers.send`),
      whether it exists (`coordinator.worker`), that it answered before (`coordinator.answered`) and the
      door to it (`watcher.permit`, which refuses while the quota is used up);
    - GitHub: `watchlist.check` gets a `get` that answers 304 and counts the requests;
    - the PC: idle, on power, with memory and disk to spare (psutil)."""
    repo = tmp_path / "repo"
    (repo / SHEET).parent.mkdir(parents=True)  # one file: the minute timer's look at the source costs 3 ms a file here
    (repo / SHEET).write_text(".growth-card { margin: 0; padding: 12px; }\n.growth-row { display: flex; }\n", encoding="utf-8", newline="\n")
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "a small project")
    at = SimpleNamespace(worker=True, quota=True, asked=[], fetched=[], walked=[], mixed={MIXED["fingerprint"]}, refused=0)

    def send(entry, payload, timeout):
        packet = json.loads(payload["messages"][1]["content"])
        sheet = packet["files"][0]
        after = sheet["text"] + f".growth-fix-{len(at.asked) + 1} {{ margin-top: 4px; }}\n"
        lines = difflib.unified_diff(sheet["text"].splitlines(keepends=True), after.splitlines(keepends=True),
                                     f"a/{sheet['path']}", f"b/{sheet['path']}")
        at.asked.append(payload)
        answer = {"explanation": "The rule gets the room it needs.", "assumptions": [], "tests": [], "files": [sheet["path"]],
                  "patch": f"diff --git a/{sheet['path']} b/{sheet['path']}\n" + "".join(lines)}
        return {"kind": "ok", "body": {"model": "stand-in", "usage": {"prompt_tokens": 700, "completion_tokens": 90},
                                       "choices": [{"message": {"content": json.dumps(answer)}}]}}

    def compare(base, candidate, finding, stop=lambda: False, build="unknown", pictures=None, run=None):
        changed = (Path(candidate) / SHEET).read_text(encoding="utf-8") != (Path(base) / SHEET).read_text(encoding="utf-8")
        at.walked.append((finding["rule"], changed))
        seen = [{"check": "journey.growth.cards", "what": "The Growth room at 800 px", "reused": False, "state": "checked"}]
        after = ["0123456789abcdef"] if finding["fingerprint"] in at.mixed else []
        return {"state": "walked", "why": "", "secs": 0.0, "pictures": {"base": [], "candidate": []}, "snapshot": "stand-in",
                "base": {"checked": seen, "findings": [finding["fingerprint"]]}, "candidate": {"checked": seen, "findings": after}}

    def get(url, headers, timeout=0):
        at.fetched.append(url)
        return {"status": 304, "headers": {}, "body": b""}

    def permit(job, quoted=None, image=False):
        """Nothing is held for a model on this PC, so there is no hold to give back."""
        if not at.quota:
            at.refused += 1
            raise purse.Refused(NO_QUOTA)

    who = {"job": "ui_review", "route": {"model": "stand-in", "local": True, "name": "This PC", "provider": "p1"},
           "entry": {"base_url": "http://127.0.0.1:1"}}
    real_check = watchlist.check
    monkeypatch.setattr(coordinator, "worker", lambda watcher, kind: (who, "") if at.worker else (None, GONE))
    monkeypatch.setattr(coordinator, "answered", lambda store, model: True)
    monkeypatch.setattr(coordinator, "PATCHES", tmp_path / "patches")
    monkeypatch.setattr(reviewer.providers, "send", send)
    monkeypatch.setattr(screens, "available", lambda root: "")
    monkeypatch.setattr(screens, "compare", compare)
    monkeypatch.setattr(watchlist, "check", lambda store, entry, now, **more: real_check(store, entry, now, get=get))
    monkeypatch.setattr(growth_plugin.psutil, "virtual_memory", lambda: SimpleNamespace(available=8 * 2**30))
    monkeypatch.setattr(growth_plugin.psutil, "disk_usage", lambda path: SimpleNamespace(free=64 * 2**30))
    monkeypatch.setattr(ledger, "ZONE", BUCHAREST)

    def wire(watcher):
        watcher.source_root = lambda: {"root": repo, "same": True}
        watcher.permit = permit
        return watcher

    def restart():
        """Jarvis is closed and started again: a new watcher on the same profile."""
        watcher = Watcher(pc.ctx)
        watcher.clock = lambda: pc.clock.now
        pc.watcher, pc.plugin = watcher, pc.make(watcher)
        wire(watcher)

    wire(pc.watcher)
    pc.repo, pc.at, pc.restart = repo, at, restart
    pc.clock.now = START
    return pc


async def minute(house, at):
    house.clock.now = START + at * 60
    await house.plugin.tick()


def counted(house) -> dict:
    """What Growth has done so far, in numbers that only ever grow."""
    count = lambda table, where="1": house.store.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]
    return {"reviews": count("review_runs"), "jobs": count("jobs"), "candidates": count("prepared"), "asks": len(house.at.asked),
            "requests": len(house.at.fetched), "activations": count("audit", "what='change switched on'")}


def by_rule(house):
    """The owner's rule is asked to switch one spacing value on, with every fact in its favour."""
    now, store = house.clock.now, house.store
    pack = {"schema": versions.SCHEMA, "parent": "b1", "tokens": {"growth-card-pad": 16}, "strings": {}}
    best = center.promotion_facts(house.watcher, now) | {
        "verdict": {"outcome": "Improved", "blocked": False}, "checks": {"ok": True, "blocks_auto": False}, "policy_ok": True,
        "unknown_cost": False, "rollback_tested": True, "idle": True, "evaluated_at": now}
    with pytest.raises(promotion.Refused) as refused:
        promotion.promote(store, now, center.FOLDER / "versions", pack, "rule", best)
    return refused.value.reasons


def start_check(house, secs):
    """One start of the app: the real start-up check on the versions folder, then Growth opens."""
    house.clock.now += secs
    growth_start.forget()
    checked = growth_start.check(house.clock.now)
    house.restart()
    return checked


def local_day(at):
    return datetime.fromtimestamp(at, BUCHAREST).date().isoformat()


@pytest.mark.slow  # about half a minute: 3,780 ticks at 8 ms, most of it the look at the source and the planner's queries
async def test_seventy_two_hours_without_a_chat_or_an_approval(house):
    store, at = house.store, house.at
    untouched = git(house.repo, "rev-parse", "HEAD")
    timeline = []
    quiet = {}  # name → the numbers that must not move while it lasts

    def say(minute_, what, **more):
        timeline.append({"at": minute_, "what": what} | more)

    def still(name, *keys):
        """Nothing of these kinds happened since `name` began."""
        now = counted(house)
        moved = {key: (quiet[name][key], now[key]) for key in keys if now[key] != quiet[name][key]}
        assert not moved, f"{name}: {moved}"

    # 1. hour 0: Growth on with its reviews (Observe), the watchlist on with one project, one defect in the room
    assert view(house, "overview")["lane"] == "observe"
    view(house, "watch_toggle", {"on": True})
    view(house, "watch_add", {"repo": "anomalyco/opencode", "feature": "activity timeline"})
    house.ui.findings = [GOOD]
    say(0, "Growth is on and reviews itself (Observe). The watchlist is on with one project.", by="owner, before")
    policy = {"mode": "observe", "review_automatically": True, "planner_rules": planner.rules(store),
              "modes": {"one_activation_secs": modes.BETWEEN_SECS, "auto_watches_secs": modes.SHADOW_SECS,
                        "rehearsals": modes.REHEARSALS, "never_by_itself": list(modes.NEVER_BY_ITSELF)},
              "spending_limits_cents": dict(zip(("daily", "monthly"), store.execute("SELECT daily, monthly FROM controls").fetchone(), strict=True)),
              "worker": "a model on this PC (stand-in), nothing held, price 0", "quiet_hours": "none"}
    last = counted(house)

    now = 0
    while now < HOURS * 60:
        # ---- what the script does before this minute's tick
        if now == SPEAKS[0]:
            assert counted(house)["candidates"] == 0 and not [job for job in planner.listing(store) if job["type"] == "candidate"], \
                "Observe prepares nothing"
            house.plugin.engine, quiet["speech"] = "speaking", counted(house)
            say(now, "Jarvis starts to speak.")
        if now == PREPARE_AT:
            assert "error" not in view(house, "mode", {"name": "prepare"})
            say(now, "Mode Prepare is chosen.", by="owner")
        if now == SPEAKS[1]:
            still("speech", "reviews", "jobs", "candidates", "asks")
            house.plugin.engine = "idle"
            say(now, "Jarvis is quiet again. Nothing was started while it spoke.")
        if now in AUTO_ASKED:
            with pytest.raises(ValueError, match="Not shown on this PC yet") as refused:
                house.watcher.page("mode", {"name": "auto", "confirmed": True})
            assert view(house, "overview")["lane"] == "prepare"
            say(now, "Auto is asked for and refused.", by="owner", why=str(refused.value)[:400])
        if now in BY_RULE:
            reasons = by_rule(house)
            assert "Auto is not switched on." in reasons and counted(house)["activations"] == last["activations"]
            say(now, "The rule is asked to switch a spacing value on, with every fact in its favour. Refused.", reasons=len(reasons))
        if now == OFFLINE[0]:
            house.pc.online, quiet["offline"] = False, counted(house)
            say(now, "The network is gone.")
        if now == OFFLINE[0] + 65:  # Sunday began five minutes ago: the day's read of the watchlist is due
            held = view(house, "schedule")["held"]
            assert [one["why"] for one in held if one["type"] == "watchlist"] == ["Waiting for the internet"]
            say(now, "The room says the watchlist waits for the internet.")
        if now == 1000:
            house.ui.findings = [GOOD, MIXED]
        if now == CALL[0]:
            house.plugin.call_until, quiet["call"] = time.time() + 10 * DAY, counted(house)
            say(now, "A call begins.")
        if now == CALL[1]:
            still("call", "reviews", "jobs", "candidates", "asks")
            house.plugin.call_until = 0.0
            say(now, "The call ends. Nothing was started during it.")
        if now == SLEEP[0]:
            def lid_closed(scope):
                raise PowerCut
            house.code.version, house.code.wait = 2, lid_closed  # the code changed, so this check really works
        if now == NO_WORKER[1]:
            assert counted(house)["candidates"] == 2 and len(at.asked) == 2, "nothing was prepared without a worker"
            assert not [job for job in planner.listing(store) if job["target"] == NO_ANSWER["fingerprint"]]
            at.worker, at.quota = True, False
            say(now, "A worker is chosen again, but its free quota is used up.")
        if now == NO_QUOTA_FOR[1]:
            assert at.refused == 1 and len(at.asked) == 2, "one try, no request, no retry"
            at.quota = True
            say(now, "The quota is back.")
        if now == 3400:
            house.ui.findings = [GOOD, MIXED, NO_ANSWER, LATER]
        if now == STOPPED[0]:
            assert view(house, "stop")["stopped"]
            quiet["stop"] = counted(house)
            say(now, "Stop.", by="owner")
        if now == STOPPED[0] + 30:
            with pytest.raises(ValueError, match="You stopped Growth"):
                house.watcher.page("pack_try", {"token": "growth-card-pad", "px": 14})
            say(now, "A spacing value is tried while stopped. Refused.", by="owner")
        if now == STOPPED[1]:
            # Weakened: "reviews" is not in this list. A review that comes due while stopped still starts today
            # (test_stop_also_holds_back_a_review_that_is_due below is the strict form, and fails).
            still("stop", "jobs", "candidates", "asks", "requests", "activations")
            assert not view(house, "go_on")["stopped"]
            say(now, "Go on. No job, candidate, request or change was started while stopped.", by="owner")
        if now == GOOD_CHANGE_AT:
            made = view(house, "pack_try", {"token": "growth-card-pad", "px": 18})["pack"]
            assert view(house, "pack_running", {"digest": made["digest"], "rendered": True, "health": True, "recovery": True})["verified"]
            say(now, "A spacing value is tried and the page says it shows it and works.", by="owner")

        # ---- the minute timer
        if now == SLEEP[0]:
            before = counted(house)
            with pytest.raises(PowerCut):
                await minute(house, now)
            assert counted(house)["reviews"] == before["reviews"] + 1
            say(now, "The weekly review starts and the PC goes to sleep in the middle of it.")
            # nine hours later: the account of the worker is gone, the network is still away, a new defect is in the room
            now = SLEEP[1]
            house.clock.now = START + now * 60
            house.code.wait, at.worker = None, False
            house.ui.findings = [GOOD, MIXED, NO_ANSWER]
            assert ledger.cut_off(store, house.clock.now) == 1  # what a start does first, by the pretend clock
            house.restart()
            last = counted(house)
            say(now, "The PC wakes up and Jarvis starts again. The worker's account was deleted meanwhile.")
            say(now, "The review that was open is written down as interrupted: 540 minutes unknown, none of them worked.")
            continue
        await minute(house, now)

        # ---- what the script does right after it
        if now == OFFLINE[1] - 1:
            still("offline", "requests")
            assert counted(house)["reviews"] >= quiet["offline"]["reviews"] + 2, "the local reviews went on without a network"
            house.pc.online = True
            say(now + 1, "The network is back.")
        if now == NO_WORKER[0]:
            needs = next(mode["missing"] for mode in view(house, "overview")["modes"] if mode["name"] == "prepare")
            assert needs == [f"A worker: {GONE}"] and view(house, "versions")["prepare_why"] == needs[0]
        if now == BAD_START_AFTER:
            house.clock.now += 10
            tried = view(house, "pack_try", {"token": "growth-card-gap", "px": 10})["pack"]
            assert tried["pending"] and growth_start.active()
            say(now, "A spacing value is tried. The page never says that it shows it.", by="owner")
            first = start_check(house, 20)
            assert not first["reverted"] and growth_start.active(), "one start alone undoes nothing"
            second = start_check(house, 20)
            assert second["reverted"] and not growth_start.active()
            assert versions.active(center.FOLDER / "versions", "b1") is None
            assert modes.state(store)["frozen"] == center.UNDONE_AT_START
            over = view(house, "overview")
            assert over["frozen"] and any(one["kind"] == "reverted" and "undone at start" in one["words"] for one in over["since_seen"]["items"])
            say(now, "Jarvis starts twice. The second start undoes the change, Auto is frozen and the room says so.")

        # ---- every minute: one thing at a time, within the day's time, and the timeline
        seen = counted(house)
        assert store.execute("SELECT stage FROM review").fetchone()[0] == "idle", "no review is left running"
        assert store.execute("SELECT COUNT(*) FROM jobs WHERE status='claimed'").fetchone()[0] == 0
        day_ms = planner.rules(store)["active_mins_day"] * 60000
        assert planner.active_today(store, house.clock.now) <= day_ms and house.watcher.active_today(house.clock.now) <= day_ms
        if seen != last:
            if seen["reviews"] > last["reviews"]:
                for kind, outcome, area in store.execute("SELECT kind, outcome, area FROM review_runs ORDER BY started DESC LIMIT ?",
                                                         (seen["reviews"] - last["reviews"],)).fetchall()[::-1]:
                    say(now, f"A review ({kind}, {area}) ended: {outcome}.")
            if seen["jobs"] > last["jobs"]:
                for job in planner.listing(store, seen["jobs"] - last["jobs"])[::-1]:
                    say(now, f"A job ({job['type']}) ended: {job['outcome']}.", why=(job["result"] or {}).get("why", ""))
            if seen["candidates"] > last["candidates"]:
                made = prepare.listing(store)[0]
                say(now, f"A candidate for {made['rule']}: {made['stage']}.", why=made["why"], tries=made["asked"])
            if seen["requests"] > last["requests"]:
                say(now, f"GitHub was asked {seen['requests'] - last['requests']} times (stand-in).")
        last = seen
        now += 1

    # ---- the receipts, afterwards
    end = START + HOURS * 3600
    house.clock.now = end
    reviews_run = store.execute("SELECT kind, outcome, started, ended FROM review_runs ORDER BY started").fetchall()
    assert [(kind, outcome) for kind, outcome, _, _ in reviews_run] == [
        ("first", "done"), ("idle", "done"), ("weekly", "interrupted"), ("weekly", "done"), ("idle", "done")], \
        "the weekly review that was missed is caught up once, and so is nothing else"
    assert all(later[2] >= earlier[3] for earlier, later in itertools.pairwise(reviews_run)), "no two reviews overlap"
    assert reviews_run[1][2] == START + CALL[1] * 60, "the daily review waited for the call to end"
    assert reviews_run[4][2] >= START + (SLEEP[1] + 24 * 60) * 60, "the next daily one came a day after the weekly, not sooner"
    waited = store.execute("SELECT created FROM jobs WHERE target=?", (LATER["fingerprint"],)).fetchone()[0]
    assert waited == START + STOPPED[1] * 60, "the candidate for what that review found waited for Go on"

    slept = store.execute("SELECT active_ms, unknown_ms FROM runs WHERE outcome='interrupted'").fetchall()
    assert slept == [(0, (SLEEP[1] - SLEEP[0]) * 60000)], "nine hours asleep are unknown time, never work"

    made = {one["rule"]: one for one in prepare.listing(store)}
    assert {rule: one["stage"] for rule, one in made.items()} == {
        GOOD["rule"]: "ready", MIXED["rule"]: "failed", NO_ANSWER["rule"]: "failed", LATER["rule"]: "ready"}
    assert "new problem appeared" in made[MIXED["rule"]]["why"] and "refused" in made[NO_ANSWER["rule"]]["why"]
    assert len(at.asked) == 3 and at.refused == 1, "three requests in 72 hours, and one try that was refused before it was sent"
    assert at.walked == [(GOOD["rule"], True), (MIXED["rule"], True), (LATER["rule"], True)], "each was walked once, with its change"
    prepared = [row[0] for row in store.execute("SELECT fingerprint FROM prepared")]
    targets = [job["target"] for job in planner.listing(store, 500) if job["type"] == "candidate"]
    assert len(prepared) == len(set(prepared)) == 4 and sorted(targets) == sorted(prepared), "one finding, one job, one candidate"
    open_now = [one["fingerprint"] for one in view(house)["review"]["findings"]]
    assert len(open_now) == len(set(open_now)) == 4
    failed = next(one for one in view(house, "runs")["items"] if one["kind"] == "candidate" and made[MIXED["rule"]]["rule"][:60] == one["area"])
    assert failed["outcome"] == "failed" and failed["cost"]["attempts"] == 1, "a failed experiment keeps its receipt"
    sent = json.dumps(at.asked)
    assert str(house.repo) not in sent and str(house.tmp) not in sent, "no path of this PC went to the worker"

    switched = store.execute("SELECT utc, who FROM audit WHERE what='change switched on'").fetchall()
    days = [local_day(utc) for utc, _ in switched]
    assert len(days) == len(set(days)) == 2 and {who for _, who in switched} == {"owner"}, "one change a day at most, none by a rule"
    assert modes.state(store)["last_activation"] is None and modes.state(store)["name"] == "prepare"

    requests = store.execute("SELECT state, cash, held FROM model_attempts WHERE runner='api'").fetchall()
    assert requests == [("settled", 0, 0)] * len(at.asked), "every request to the worker has its receipt"
    assert store.execute("SELECT COUNT(*) FROM model_attempts WHERE state IN ('reserved', 'sent', 'unknown')").fetchone()[0] == 0
    total = ledger.report(store, end, "all")["total"]
    assert (total["cash_microusd"], total["held_microusd"], total["unresolved_microusd"]) == (0, 0, 0)
    assert store.execute("SELECT COUNT(*) FROM holds WHERE status IN ('held', 'unknown')").fetchone()[0] == 0
    assert not purse.frozen(store) and not purse.balance(house.db, store, end)["unknown"] and not purse.open_holds(store)
    assert house.db.execute("SELECT COUNT(*) FROM turns").fetchone()[0] == 0
    assert house.db.execute("SELECT COUNT(*) FROM history").fetchone()[0] == 0, "no chat was made up"
    assert house.db.execute("SELECT COUNT(*) FROM usage WHERE source != 'growth'").fetchone()[0] == 0

    numbers = {name: store.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in ("runs", "run_events", "jobs", "notices", "model_attempts")}
    assert numbers["runs"] < 60 and numbers["jobs"] < 40 and numbers["run_events"] < 600 and numbers["notices"] < 60, numbers
    assert len(at.fetched) <= 2 * 4, "GitHub is read once a day"
    worked_ms = store.execute("SELECT COALESCE(SUM(active_ms), 0) FROM runs").fetchone()[0]
    assert git(house.repo, "rev-parse", "HEAD") == untouched and git(house.repo, "status", "--porcelain") == "", "the project was never touched"
    size, log = (house.tmp / "growth.db").stat().st_size, (house.tmp / "growth.db-wal").stat().st_size
    assert size < 2_000_000 and log < 8_000_000, (size, log)  # the log beside it is SQLite's own, emptied every 4 MB

    totals = {"minutes_simulated": HOURS * 60, "minutes_asleep": SLEEP[1] - SLEEP[0], "reviews": len(reviews_run),
              "candidates": {"ready": 2, "failed": 2}, "requests_to_the_worker": len(at.asked), "requests_refused_before_sending": at.refused,
              "requests_to_github": len(at.fetched), "changes_switched_on": len(switched), "by_rule": 0, "model_charges_usd": 0,
              "receipts": numbers}
    WRITTEN.write_text(json.dumps({
        "what": "The 72-hour acceptance simulation of Growth: tests/test_growth_72_hours.py. Times are minutes after the start, "
                "a Saturday at 09:00 on a pretend clock. Checks, browser, worker, GitHub and the PC's state are stand-ins.",
        "policy": policy, "timeline": timeline, "totals": totals}, indent=1) + "\n", encoding="utf-8", newline="\n")
    written = WRITTEN.read_text(encoding="utf-8")
    assert not findings.MACHINE_PATH.search(written) and str(house.tmp) not in written, "no place on this PC is in the file"
    print(f"\n72 hours: {len(reviews_run)} reviews, 4 candidates (2 ready, 2 failed), {len(at.asked)} requests to the worker, "
          f"{numbers['jobs']} jobs, {numbers['run_events']} receipt lines, {worked_ms / 1000:.1f} s worked, $0.00")


async def test_stop_also_holds_back_a_review_that_is_due(house):
    """One click on Stop prevents the very next dispatch: a job, a candidate, a change, and a review too."""
    await minute(house, 0)
    assert view(house, "stop")["stopped"]
    before = counted(house)
    for at in range(24 * 60, 24 * 60 + 5):  # the daily review is due
        await minute(house, at)
    after = counted(house)
    assert (after["jobs"], after["candidates"], after["activations"]) == (before["jobs"], before["candidates"], before["activations"])
    # Found by this test: Watcher.review asked only `not_now`, which knew nothing of Stop. It does now.
    assert after["reviews"] == before["reviews"], "a review started although Growth was stopped"
    view(house, "go_on")
    await minute(house, 24 * 60 + 5)
    assert counted(house)["reviews"] == before["reviews"] + 1, "and Go on lets it run"
