"""Assignment 03: one meaning of "spent today" for the daily limit, kept apart from Growth's own
limits; and a chosen AI service that isn't there any more never hands its questions to another."""
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from brain import intelligence
from brain.intelligence import choose
from core import providers
from core.db import connect
from core.plugin_manager import open_shared
from core.settings import Settings
from core.usage import budget_reached, spend_report, spend_since, spent_today
from plugins.growth import purse
from plugins.growth.watcher import Watcher
from plugins.tasks.plugin import Worker
from tests.test_desktop_app import make_app
from tests.test_engine import engine  # noqa: F401

THINK = "Think harder about this."


@pytest.fixture
def db(tmp_path):
    opened = connect(tmp_path / "jarvis.db")
    yield opened
    opened.close()


def spend(db, source, dollars, ts=None):
    db.execute("INSERT INTO usage (ts, source, provider, model, dollars, tokens_in, tokens_out, "
               "cache_read, cache_write) VALUES (?, ?, 'Made up', 'm', ?, 10, 10, 0, 0)",
               (ts or time.time(), source, dollars))


def limits(db, limit=6, pause=True):
    settings = Settings(db)
    settings.set("daily_limit", limit)
    settings.set("pause_paid_jobs", pause)
    settings.set("intelligence", "adaptive")
    return settings


def test_growth_alone_never_reaches_the_ordinary_limit(db):
    """R04. Before: budget_reached said no (right), but spent_today said 6.1, so "think harder"
    and automatic upgrades were refused because of Growth's own spending."""
    settings = limits(db)
    spend(db, "growth", 6.10)
    assert spent_today(db) == 0 and intelligence.spent_today(db) == 0
    assert not budget_reached(db, settings)
    assert choose(THINK, settings, spent_today(db)) == choose(THINK, settings, 0)
    assert choose(THINK, settings, 0).model == intelligence.OPUS
    assert spend_since(db, 0)["growth"] == 6.10
    assert spend_report(db, 0)["total"]["dollars"] == 6.10
    assert spend_report(db, 0, include_growth=False)["total"] is None


def test_ordinary_spending_reaches_it_and_both_are_shown_together(db):
    settings = limits(db)
    spend(db, "voice", 4.00)
    spend(db, "tasks", 2.10)
    spend(db, "growth", 6.10)
    assert spent_today(db) == 6.10 and budget_reached(db, settings)
    assert "limit is reached" in choose(THINK, settings, spent_today(db)).reason
    assert round(spend_report(db, 0)["total"]["dollars"], 2) == 12.20
    assert round(spend_report(db, 0, include_growth=False)["total"]["dollars"], 2) == 6.10


def test_ordinary_spending_never_uses_up_growths_own_limits(db, tmp_path):
    store = open_shared(tmp_path / "growth.db")
    Watcher(SimpleNamespace(main_db=db, store=store, is_private=lambda: False))
    spend(db, "voice", 6.10)
    spend(db, "tasks", 50)
    amounts = purse.balance(db, store, time.time())
    assert (amounts["today"], amounts["month"], amounts["unknown"]) == (0, 0, False)
    spend(db, "growth", 0.25)
    assert purse.balance(db, store, time.time())["today"] == 0.25
    store.close()


def test_a_call_without_a_price_counts_as_nothing_and_no_limit_means_no_limit(db):
    settings = limits(db)
    spend(db, "voice", None)
    spend(db, "voice", 5.99)
    assert spent_today(db) == 5.99 and not budget_reached(db, settings)
    spend(db, "voice", 0.01)
    assert budget_reached(db, settings)
    assert not budget_reached(db, limits(db, limit=0))
    assert not budget_reached(db, limits(db, pause=False))
    assert choose(THINK, limits(db, limit=0), spent_today(db)).model == intelligence.OPUS


def test_small_amounts_reach_the_limit_they_add_up_to(db):
    settings = limits(db, limit=0.8)
    added = 0.0
    for _ in range(8):
        spend(db, "voice", 0.1)
        added += 0.1
    assert added < 0.8 and spent_today(db) == 0.8 and budget_reached(db, settings)


def test_today_begins_at_local_midnight(db):
    now = datetime(2026, 12, 26, 0, 0, 30)
    midnight = now.replace(second=0)
    spend(db, "voice", 3, (midnight - timedelta(seconds=1)).timestamp())
    spend(db, "voice", 2, (midnight + timedelta(seconds=1)).timestamp())
    assert spent_today(db, now) == 2
    assert spent_today(db, now - timedelta(minutes=1)) == 5


# A chosen service that is gone

GONE_SETTINGS = {"providers": [{"id": "p1", "name": "Mine", "model": "m"}]}


def test_claude_and_a_listed_service_are_there_an_unknown_one_is_missing():
    assert not providers.missing(GONE_SETTINGS | {"brain": "claude"})
    assert not providers.missing(GONE_SETTINGS) and providers.chosen(GONE_SETTINGS) is None
    assert not providers.missing(GONE_SETTINGS | {"brain": "p1"})
    assert providers.missing(GONE_SETTINGS | {"brain": "p2"})
    assert providers.missing(GONE_SETTINGS | {"jobs_brain": "p2"}, "jobs_brain")
    assert not providers.missing(GONE_SETTINGS | {"jobs_brain": "p2"})


def test_removing_a_service_in_the_window_still_says_who_answers_now(db):
    """The user's own click, and (round 4/01) their word that Claude answers instead: the list they
    get back names Claude."""
    settings = Settings(db)
    settings.set("providers", GONE_SETTINGS["providers"])
    settings.set("brain", "p1")
    providers.remove(settings, "p1", {"brain": "claude"})
    assert settings.get("brain") == "claude" and not providers.missing(settings.all())


def test_the_app_says_what_to_do_and_claudes_key_does_not_take_over(tmp_path, monkeypatch):
    """R03. Before: with a Claude key the question went to Claude without a word."""
    app = make_app(tmp_path, monkeypatch)
    app.api_key = "sk-made-up"
    assert app.someone_can_answer() and app.cannot_answer() is None
    app.settings.set("brain", "service-from-another-pc")
    assert not app.someone_can_answer() and app.cannot_answer() == providers.GONE
    app.start_engine()
    assert app.engine is None
    app.settings.set("brain", "claude")
    app.api_key = ""
    assert "Claude API key" in app.cannot_answer()


def test_the_engine_refuses_to_start_for_a_missing_service(engine):  # noqa: F811
    engine.run(engine._restart({"brain": "gone", "providers": []}, "sk-made-up"))
    assert engine.brain is None
    assert engine.events[-1] == {"type": "broken", "error": f"ValueError: {providers.GONE}"}


async def test_a_background_task_fails_with_the_reason_instead_of_asking_claude():
    said, ended = [], []

    async def publish(topic, what):
        said.append((topic, str(getattr(what, "text", what))))

    async def finish(number, status, result):
        ended.append((number, status, result))

    job = SimpleNamespace(task_id=7, finish=finish, work=None, resume=None,
                          ctx=SimpleNamespace(jobs_provider_missing=lambda: True,
                                              bus=SimpleNamespace(publish=publish)))
    await Worker.execute(job, "Find a hotel", "queued", None, None, None)
    assert ended == [(7, "failed", providers.GONE_FOR_JOBS)]
    assert said == [("announce", providers.GONE_FOR_JOBS)]
