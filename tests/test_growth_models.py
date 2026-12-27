"""Round 3, brief 10: the owner decides which model a Growth job may use, and no paid job starts without
its highest cost held first. Fake services and invented dollars only: nothing here asks a provider."""
import threading
import time
from datetime import datetime
from types import SimpleNamespace

import pytest

from core import usage
from core.db import connect, open_shared
from core.settings import Settings
from plugins.growth import models, purse
from plugins.growth.watcher import Watcher
from ui.growth import growth

NOW = datetime(2026, 5, 20, 10).timestamp()
PAID = {"id": "paid0001", "name": "Made up", "base_url": "https://ai.example/v1", "model": "big-1",
        "price_in": 10.0, "price_out": 25.0}  # the job's most: 2 x (6000 x 10 + 800 x 25) millionths = $0.16
HOME = {"id": "home0001", "name": "Ollama", "base_url": "http://localhost:11434/v1", "model": "llama3",
        "price_in": None, "price_out": None}
UNPRICED = {"id": "nopr0001", "name": "No price", "base_url": "https://other.example/v1", "model": "m",
            "price_in": None, "price_out": None}
AUTO = {**PAID, "id": "auto0001", "name": "Picks itself", "model": "auto"}
FREE = {**PAID, "id": "free0001", "name": "Says free", "price_in": 0.0, "price_out": 0.0}


@pytest.fixture
def room(tmp_path, monkeypatch):
    db = connect(tmp_path / "test.db")
    store = open_shared(tmp_path / "growth.db")
    app = SimpleNamespace(manager=SimpleNamespace(private=False))
    ctx = SimpleNamespace(main_db=db, store=store, is_private=lambda: app.manager.private)
    settings = Settings(db)
    settings.set("providers", [PAID, HOME, UNPRICED, AUTO, FREE])
    monkeypatch.setattr(models, "has_key", lambda provider: provider != UNPRICED["id"])
    watcher = Watcher(ctx)
    app.plugin = lambda name: SimpleNamespace(watcher=watcher)
    yield SimpleNamespace(db=db, store=store, watcher=watcher, app=app, settings=settings, tmp=tmp_path, ctx=ctx)
    store.close()
    db.close()


def mark(room, provider):
    return next(one["mark"] for one in models.routes(room.settings.all()) if one["provider"] == provider["id"])


def choose_paid(room, most=0.20, provider=PAID):
    return growth(room.app, "model", {"job": "group", "kind": "paid", "mark": mark(room, provider), "most": most})


def spent(room):
    return [round(row[0], 6) for row in room.db.execute("SELECT dollars FROM usage WHERE source='growth' ORDER BY ts")]


def hold(room, amount, now=NOW, per_job=10.0, name="job"):
    return purse.reserve(room.db, room.store, now, f"{name}-{time.perf_counter_ns()}", "group",
                         purse.micro(amount), purse.micro(per_job), "Made up", "big-1")


def test_the_room_shows_every_choice_with_where_it_runs_what_it_sends_and_its_most(room):
    job = growth(room.app, "view")["models"][0]
    assert job["kind"] == "rules" and job["chosen"] == "Local rules only" and not job["blocked"]
    options = {one["model"]: one for one in job["options"]}
    assert options["No model"]["sends"] == "Nothing leaves this PC." and options["No model"]["worst"] == 0
    assert options["Ollama · llama3"]["kind"] == "local" and options["Ollama · llama3"]["worst"] == 0
    assert options["Made up · big-1"]["kind"] == "paid" and options["Made up · big-1"]["worst"] == 0.16
    assert "talk log" in options["Made up · big-1"]["sends"] and "you typed" in options["Made up · big-1"]["price_source"]
    assert options["Claude · claude-haiku-5-5"]["worst"] == 0.002  # 2 x (6000 x 0.10 + 800 x 0.50) millionths
    assert options["None verified"]["blocked"] == models.WHY["no_free"]
    assert options["No price · m"]["worst"] is None and options["No price · m"]["blocked"] == models.WHY["no_price"]
    assert options["Picks itself · auto"]["blocked"] == models.WHY["auto"]
    assert "key" not in str(job).lower().replace("no api key", ""), "a key is never part of what the room gets"


@pytest.mark.parametrize("value, why", [
    ({"kind": "free", "mark": ""}, "no_free"),
    ({"kind": "paid", "mark": "FREE", "most": 1}, "remote_off"),  # a typed price of 0 is still a paid route
    ({"kind": "paid", "mark": "UNPRICED", "most": 1}, "no_price"),
    ({"kind": "paid", "mark": "AUTO", "most": 1}, "auto"),
    ({"kind": "paid", "mark": "PAID", "most": 0}, "no_max"),
    ({"kind": "paid", "mark": "HOME", "most": 1}, "no_price"),
    ({"kind": "local", "mark": "PAID"}, "not_local"),
    ({"kind": "paid", "mark": "nobody|x|False", "most": 1}, "gone"),
])
def test_nothing_unknown_free_or_automatic_becomes_paid(room, value, why):
    named = {"FREE": FREE, "UNPRICED": UNPRICED, "AUTO": AUTO, "PAID": PAID, "HOME": HOME}
    value = {"job": "group", **value, "mark": mark(room, named[value["mark"]]) if value["mark"] in named else value["mark"]}
    answer = growth(room.app, "model", value)
    if why == "remote_off":  # saved as the owner's decision, and refused when it would run
        with pytest.raises(models.Blocked, match="switched off"):
            room.watcher.permit("group")
    else:
        assert answer == {"error": models.WHY[why]}
        assert models.choice(room.store, "group")["kind"] == "rules"
    assert spent(room) == [] and room.store.execute("SELECT count(*) FROM holds").fetchone()[0] == 0


@pytest.mark.parametrize("bad", [-1, float("inf"), float("nan"), "1", None, True, 10 ** 9])
def test_amounts_that_are_no_money_are_refused(room, bad):
    assert "error" in choose_paid(room, most=bad)
    with pytest.raises(purse.Refused):
        purse.micro(bad)
    hold_id = hold(room, 0.01)
    with pytest.raises(purse.Refused):
        purse.settle(room.db, room.store, NOW, hold_id, bad)
    for counts in ((bad, 5, 1), (5, bad, 1), (5, 5, bad), (0, 5, 1), (5, 5, 0)):
        with pytest.raises(purse.Refused):
            purse.worst_case(1.0, 1.0, *counts)
    with pytest.raises(purse.Refused):
        purse.worst_case(bad, 1.0, 5, 5)


def test_of_two_jobs_racing_for_the_last_twelve_cents_one_starts(room):
    """$0.12 left today, two jobs of at most $0.08 at the same moment."""
    growth(room.app, "limits", {"daily": 0.12, "monthly": 10})
    started, refused = [], []
    go = threading.Barrier(2)

    def start(name):
        go.wait()
        try:
            started.append(hold(room, 0.08, name=name))
        except purse.Refused as error:
            refused.append(str(error))

    threads = [threading.Thread(target=start, args=(name,)) for name in ("a", "b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(started) == 1 and refused == ["That would exceed the daily Growth limit."]
    assert purse.balance(room.db, room.store, NOW)["today"] == 0.08  # held in full while it runs

    purse.mark_sent(room.store, started[0])
    assert purse.settle(room.db, room.store, NOW, started[0], 0.05)
    assert purse.balance(room.db, room.store, NOW)["today"] == 0.05, "the unused three cents are free again"
    assert not purse.settle(room.db, room.store, NOW, started[0], 0.05), "a second end changes nothing"
    assert not purse.release(room.store, started[0])
    assert spent(room) == [0.05] and purse.balance(room.db, room.store, NOW)["today"] == 0.05
    hold(room, 0.07)  # exactly what is left
    with pytest.raises(purse.Refused, match="daily"):
        hold(room, 0.000001)


def test_a_crash_keeps_what_may_have_been_charged(room):
    growth(room.app, "limits", {"daily": 1, "monthly": 10})
    not_sent, sent, settled = hold(room, 0.08), hold(room, 0.10), hold(room, 0.20)
    purse.mark_sent(room.store, sent)
    purse.mark_sent(room.store, settled)
    room.store.execute("UPDATE holds SET status='settled', charged=150000, done=? WHERE id=?", (NOW, settled))
    # Jarvis closed here: the third job was settled but never reached the usage table
    assert Watcher(room.ctx) and spent(room) == [0.15]
    assert purse.after_restart(room.db, room.store) == {"released": 0, "unknown": 0, "written": 0}, "once"
    assert spent(room) == [0.15]
    amounts = purse.balance(room.db, room.store, NOW)
    assert amounts["today"] == 0.25 and amounts["unknown"], "0.15 charged and 0.10 that nobody knows about"
    with pytest.raises(purse.Refused, match="may have been charged"):
        hold(room, 0.01)
    view = growth(room.app, "view")
    assert [one["held"] for one in view["unsettled"]] == [0.10]
    assert "error" in growth(room.app, "resolve", {"id": not_sent, "dollars": 0})
    growth(room.app, "resolve", {"id": sent, "dollars": 0.04})
    assert "error" in growth(room.app, "resolve", {"id": sent, "dollars": 0.04})
    assert spent(room) == [0.15, 0.04] and not purse.balance(room.db, room.store, NOW)["unknown"]


def test_a_cancel_that_came_too_late_is_not_a_bill_of_zero(room):
    in_time, too_late = hold(room, 0.05), hold(room, 0.06)
    assert purse.release(room.store, in_time) and not purse.release(room.store, in_time)
    purse.mark_sent(room.store, too_late)
    assert not purse.release(room.store, too_late)
    amounts = purse.balance(room.db, room.store, NOW)
    assert amounts["today"] == 0.06 and amounts["unknown"] and spent(room) == []


def test_midnight_and_the_first_of_the_month(room):
    growth(room.app, "limits", {"daily": 0.10, "monthly": 0.25})
    last_month, yesterday, today = (datetime(2026, 4, 30, 23, 59).timestamp(), datetime(2026, 5, 19, 23, 59).timestamp(), NOW)
    for when, cost in ((last_month, 0.10), (yesterday, 0.10)):
        done = hold(room, 0.10, now=when)
        purse.mark_sent(room.store, done)
        purse.settle(room.db, room.store, when, done, cost)
    amounts = purse.balance(room.db, room.store, today)
    assert amounts["today"] == 0 and amounts["month"] == 0.10
    running = hold(room, 0.10, now=today)
    with pytest.raises(purse.Refused, match="daily"):
        hold(room, 0.01, now=today)
    purse.mark_sent(room.store, running)
    purse.settle(room.db, room.store, today, running, 0.10)
    tomorrow = datetime(2026, 5, 21, 0, 1).timestamp()
    hold(room, 0.05, now=tomorrow)
    with pytest.raises(purse.Refused, match="monthly"):
        hold(room, 0.01, now=tomorrow)
    assert purse.balance(room.db, room.store, datetime(2026, 6, 1, 0, 1).timestamp())["month"] == 0.05, "still running"


def test_a_paid_job_passes_every_door_or_starts_nothing(room, monkeypatch):
    settings = room.settings
    choose_paid(room)
    with pytest.raises(models.Blocked, match="switched off"):  # as shipped
        room.watcher.permit("group")
    monkeypatch.setattr(models, "REMOTE_ENABLED", True)  # from here on a pretend build that may send
    quoted = models.quote(room.store, settings.all(), time.time(), "group")
    assert quoted["worst"] == 160000

    def refused(match, **changes):
        with pytest.raises(purse.Refused, match=match):
            models.permit(room.db, room.store, settings.all(), time.time(), "group",
                          **changes)

    refused("Growth is off", enabled=False)
    refused("Private chat", paused="Private chat is on.")
    refused("offline", online=False)
    refused("no API key", key=lambda provider: False)
    refused("a while ago", quoted={**quoted, "at": quoted["at"] - purse.QUOTE_SECS - 1})
    growth(room.app, "limits", {"daily": 0, "monthly": 0})
    refused("daily Growth limit")
    growth(room.app, "limits", {"daily": 1, "monthly": 10})
    settings.set("daily_limit", 1)
    usage.log_usage(room.db, "voice", "claude-opus-5-6", 300_000, 0)  # the ordinary limit is reached
    refused("daily spending limit")
    settings.set("daily_limit", 0)

    settings.set("providers", [{**PAID, "price_in": 20.0}, HOME])  # the price went up after the preview
    refused("changed since you looked", quoted=quoted)
    refused("more than you allowed")  # $0.28 now, and the owner said $0.20
    settings.set("providers", [{**PAID, "model": "big-2"}, HOME])
    refused("address or model changed")
    settings.set("providers", [HOME, {**PAID, "id": "other001", "name": "Another"}])
    refused("no longer in Settings")  # the service is gone: never Ollama, never the other one
    assert room.store.execute("SELECT count(*) FROM holds").fetchone()[0] == 0 and spent(room) == []

    settings.set("providers", [PAID, HOME])
    hold_id = room.watcher.permit("group", models.quote(room.store, settings.all(), time.time(), "group"))
    row = room.store.execute("SELECT held, status, provider, model FROM holds WHERE id=?", (hold_id,)).fetchone()
    assert tuple(row) == (160000, "held", "Made up", "big-1")
    room.app.manager.private = True
    with pytest.raises(purse.Refused, match="Private"):
        room.watcher.permit("group")


def test_on_this_pc_and_the_rules_need_no_money_and_a_moved_address_is_refused(room):
    assert room.watcher.permit("group") is None  # the rules
    growth(room.app, "model", {"job": "group", "kind": "local", "mark": mark(room, HOME)})
    assert room.watcher.permit("group") is None
    room.settings.set("providers", [{**HOME, "base_url": "https://relay.example/v1"}])
    with pytest.raises(models.Blocked, match="changed"):
        room.watcher.permit("group")
    assert room.store.execute("SELECT count(*) FROM holds").fetchone()[0] == 0


def test_growth_off_stops_new_work_and_keeps_the_decisions(room, monkeypatch):
    monkeypatch.setattr(models, "REMOTE_ENABLED", True)
    choose_paid(room)
    growth(room.app, "limits", {"daily": 2, "monthly": 20})
    assert growth(room.app, "toggle", False) == {"enabled": False}
    with pytest.raises(models.Blocked, match="Growth is off"):
        room.watcher.permit("group")
    assert growth(room.app, "model", {"job": "group", "kind": "rules"}) == {"enabled": False}
    view = growth(room.app, "toggle", True)
    assert view["models"][0]["kind"] == "paid" and view["models"][0]["most"] == 0.20
    assert view["budget"]["daily"] == 2 and view["budget"]["monthly"] == 20


def test_growths_choice_never_changes_who_answers_or_speaks(room):
    room.settings.set("brain", HOME["id"])
    room.settings.set("jobs_brain", "claude")
    before = room.settings.all()
    choose_paid(room)
    growth(room.app, "model", {"job": "group", "kind": "local", "mark": mark(room, HOME)})
    growth(room.app, "try", "group")
    assert room.settings.all() == before
    assert room.db.execute("SELECT count(*) FROM usage").fetchone()[0] == 0


def test_trying_a_choice_sends_nothing(room, monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("a preview asked the network")

    monkeypatch.setattr("socket.socket.connect", no_network)
    monkeypatch.setattr("core.providers.test", no_network)
    choose_paid(room)
    tried = growth(room.app, "try", "group")["tried"]
    assert tried["sent"] is False and tried["to"] == "Made up · big-1" and tried["worst"] == 0.16
    assert tried["blocked"] == models.WHY["remote_off"] and "Slow" in str(tried["example"])
    assert growth(room.app, "try", "nothing") == {"error": "Unknown Growth job."}
    assert spent(room) == [] and room.store.execute("SELECT count(*) FROM holds").fetchone()[0] == 0


def test_the_room_asks_before_saving_a_choice_that_is_not_the_rules(room, tmp_path):
    from pathlib import Path

    from playwright.sync_api import sync_playwright

    from tests.desktop_page import chromium, open_page, press

    data = growth(room.app, "view")
    with sync_playwright() as pw:
        browser = chromium(pw)
        page, errors = open_page(browser, width=1024, height=768, answers={"growth": data})
        page.set_default_timeout(4000)
        press(page, "#growth-button")
        page.wait_for_selector("#growth-models select")
        assert "Now: Local rules only." in page.inner_text("#growth-models")
        assert "Nothing leaves this PC." in page.inner_text(".growth-facts")
        page.select_option("#growth-models select", label="Paid online · Made up · big-1 (not available)")
        facts = page.inner_text(".growth-facts")
        assert "Most for one job: $0.16." in facts and "switched off in this build" in facts and "talk log" in facts
        page.fill("#growth-models input[type=number]", "0.20")
        page.click("text=Save choice")
        asked = page.inner_text(".growth-ask")
        assert "could cost up to $0.16" in asked and "never more than the $0.20 you allow" in asked
        folder = Path(__file__).parent.parent / "documentation" / "phases" / "round3-10"
        folder.mkdir(exist_ok=True)
        page.locator("#growth-models").screenshot(path=folder / "models-confirmation.png")
        page.click("text=Cancel")
        assert page.inner_text(".growth-ask") == ""
        page.select_option("#growth-models select", label="Free online · None verified (not available)")
        assert "is not proof" in page.inner_text(".growth-facts")
        assert errors == []
        browser.close()
