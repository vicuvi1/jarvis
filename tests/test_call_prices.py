"""An offer on a phone call is told as fitting only when it surely is (brain/prices.py,
brain/calls.py judge): the price reader, the plan's limit, and a whole fake call down to the
sentence Jarvis says afterwards. No real call is made."""
import asyncio
from decimal import Decimal

import pytest

from brain.calls import (
    CANT_COMMIT,
    PlanError,
    fits,
    judge,
    make_plan,
    plain_summary,
    plan_preview,
    status_of,
    summarize,
)
from brain.prices import amount, judge_price, read_price
from tests.test_calls import (  # noqa: F401
    USER,
    ScriptedClaude,
    calls,
    dentist_plan,
    planned,
    pretend_line,
    session_with,
    text,
    tool,
)
from tests.test_first_plugins import jarvis  # noqa: F401

PRICED = {"from": "2026-12-21", "to": "2026-12-25", "after": "15:00", "not": ["Wednesday"], "max_price": 110}


def limits(**price) -> dict:
    return make_plan({"to": {"number": "+40211234567"}, "objective": "Ask the price", "limits": price},
                     user=USER, max_minutes=10, may_commit_allowed=True)["limits"]


# The four reported defects, and the range that was right before

@pytest.mark.parametrize("price, cap, status, why", [
    ("€100 + €25 fee", 110, "outside", "125"),
    ("2 people at 65 each", 100, "outside", "130"),
    ("unknown", 100, "unverified", "isn't definite"),
    ("50", 0, "outside", "limit of 0"),
    ("€90–110", 100, "outside", "110"),
])
def test_the_reported_offers(price, cap, status, why):
    found = judge({"price": price}, limits(max_price=cap))
    assert found[0] == status and why in found[1]
    assert fits({"price": price}, limits(max_price=cap)) is False


@pytest.mark.parametrize("written, value", [
    ("1.234,56", "1234.56"), ("1,234.56", "1234.56"), ("40,50", "40.50"), ("40.5", "40.5"), ("1.200", "1200"),
    ("1,200", "1200"), ("1.234.567", "1234567"), ("12 500", "12500"), ("0", "0"), ("99", "99"),
])
def test_written_numbers(written, value):
    assert amount(written) == Decimal(value)


@pytest.mark.parametrize("written", ["1.23.4", "1,234.56,7", "0.500", "1234.567", "12,3456", "", "abc", "1.234,567"])
def test_numbers_that_cannot_be_read_for_sure(written):
    assert amount(written) is None


@pytest.mark.parametrize("price, cap, status", [
    ("1.234,56 lei", 1300, "fits"), ("1,234.56 USD", 1300, "fits"), ("1.234,56", 1234, "outside"),
    ("100", 100, "fits"), ("100.01", 100, "outside"), ("free", 0, "fits"), ("no charge", 50, "fits"),
    ("0", 0, "fits"),
    # ranges: the upper end counts
    ("150 - 200 RON", 250, "fits"), ("150 - 200 RON", 180, "outside"), ("between 90 and 110", 120, "fits"),
    ("from 90 to 110 euros", 100, "outside"), ("110 - 90", 200, "unverified"),
    # quotes that aren't a price yet
    ("about 80", 100, "unverified"), ("around 150", 100, "unverified"), ("from 60", 100, "unverified"),
    ("starting at 60", 100, "unverified"), ("~90", 100, "unverified"), ("80 or 95", 100, "unverified"),
    ("probably 70", 100, "unverified"), ("depends on the day", 100, "unverified"), ("they'll call back", 100, "unverified"),
    ("", 100, "unverified"), ("   ", 100, "unverified"), ("80?", 100, "unverified"),
    # fees and tax are part of the price; what is included isn't added twice
    ("100 + 25 booking fee", 125, "fits"), ("100 plus 10% VAT", 105, "outside"), ("100 plus 10% VAT", 110, "fits"),
    ("100 including 19% VAT", 100, "fits"), ("100 incl. tax", 100, "fits"), ("100 + fee", 200, "unverified"),
    ("100 and a 30 cleaning fee", 120, "outside"), ("100 plus taxes", 200, "unverified"), ("100, 10% off", 100, "unverified"),
    ("50 deposit, 100 on the day", 200, "unverified"),
    # optional extras are left out, and said
    ("80, breakfast 15 optional", 90, "fits"), ("80 + 15 parking if you want", 90, "fits"),
    # people and units
    ("2 x 65", 100, "outside"), ("2 x 65", 130, "fits"), ("130 in total for 2 people", 130, "fits"),
    ("2 people 130", 200, "unverified"), ("65 per person", 100, "unverified"), ("65 each + 10 booking fee", 100, "unverified"),
    ("80 per night", 100, "unverified"), ("40 an hour", 100, "unverified"),
    ("100, 120", 200, "unverified"), ("room 12 costs 80", 100, "unverified"),
    # more than one currency
    ("100 EUR or 500 RON", 600, "unverified"), ("€100 + 20 lei fee", 600, "unverified"),
])
def test_prices_against_a_total_limit(price, cap, status):
    assert judge_price(price, limits(max_price=cap))[0] == status


def test_optional_extras_are_noted_not_added():
    price = read_price("80, breakfast 15 optional")
    assert price["high"] == 80 and price["extras"] is True


@pytest.mark.parametrize("price, limit, status", [
    ("65 EUR per person", {"max_price": 70, "price_for": "person"}, "fits"),
    ("65 per person", {"max_price": 60, "price_for": "person"}, "outside"),
    ("130 in total", {"max_price": 70, "price_for": "person"}, "unverified"),
    ("130 in total", {"max_price": 70, "price_for": "person", "people": 2}, "fits"),
    ("150 in total", {"max_price": 70, "price_for": "person", "people": 2}, "outside"),
    ("2 people at 65 each", {"max_price": 70, "price_for": "person"}, "fits"),
    ("65 each + 20 booking fee", {"max_price": 70, "price_for": "person", "people": 2}, "outside"),
    ("65 per person", {"max_price": 140, "people": 2}, "fits"),
    ("65 per person", {"max_price": 120, "people": 2}, "outside"),
    # currencies are never assumed to be the same
    ("100 EUR", {"max_price": 100, "currency": "EUR"}, "fits"),
    ("€100", {"max_price": 100, "currency": "euro"}, "fits"),
    ("100 RON", {"max_price": 100, "currency": "EUR"}, "unverified"),
    ("100", {"max_price": 100, "currency": "EUR"}, "unverified"),
    ("100 lei", {"max_price": 100}, "fits"),  # the user named no currency: the number is the limit
])
def test_the_limit_has_a_unit_and_a_currency(price, limit, status):
    assert judge_price(price, limits(**limit))[0] == status


def test_no_price_limit_means_the_price_is_not_judged():
    assert judge({"price": "unknown"}, limits()) == ("fits", "")
    assert limits()["max_price"] is None and limits(max_price="")["max_price"] is None


@pytest.mark.parametrize("limit", [
    {"max_price": -1}, {"max_price": "cheap"}, {"max_price": float("nan")}, {"max_price": float("inf")},
    {"max_price": True}, {"max_price": 100, "currency": "doubloons"}, {"max_price": 100, "currency": "EUR or RON"},
    {"max_price": 100, "price_for": "table"}, {"max_price": 100, "people": 0}, {"max_price": 100, "people": "two"},
    {"max_price": "1.23.4"},
])
def test_a_limit_that_makes_no_sense_stops_the_plan(limit):
    with pytest.raises(PlanError):
        limits(**limit)


def test_the_limit_as_the_yes_card_shows_it():
    assert limits(max_price=0)["max_price"] == 0
    assert limits(max_price="1.234,50")["max_price"] == 1234.5
    plan = dentist_plan(limits={"max_price": 0})
    assert "Max price: 0 in total" in plan_preview(plan)
    plan = dentist_plan(limits={"max_price": 65, "currency": "eur", "price_for": "person", "people": 2})
    assert "Max price: 65 EUR per person, for 2 people" in plan_preview(plan)
    assert "Max price" not in plan_preview(dentist_plan())


def test_days_and_hours_still_count_before_the_price():
    plan = dentist_plan(limits=PRICED)["limits"]
    assert judge({"day": "2026-12-23", "time": "16:00", "price": "50"}, plan) == ("outside", "Wednesday is excluded")
    assert judge({"day": "2026-12-22", "time": "14:00", "price": "50"}, plan)[0] == "outside"
    assert judge({"day": "2026-12-29", "time": "16:00", "price": "50"}, plan)[0] == "outside"
    assert judge({"day": "2026-12-22", "time": "15:30", "price": "50"}, plan) == ("fits", "")
    assert judge({"day": "2026-12-22", "time": "15:30", "price": "about 50"}, plan)[0] == "unverified"
    assert judge({"day": "2026-12-22", "time": "15:30"}, dentist_plan()["limits"]) == ("fits", "")


# The whole decision path, on a fake call


async def test_a_fake_call_tells_fits_outside_and_unverified_apart():
    claude = ScriptedClaude(
        [tool("note_option", day="2026-12-22", time="15:30", price="€100 + €25 fee"),
         tool("note_option", day="2026-12-24", time="17:00", price="about 90"),
         tool("note_option", day="2026-12-25", time="16:00", price="95 euros")],
        [text("Thank you, goodbye."), tool("end", reason="options collected")],
        [text("Tuesday 15:30, Thursday 17:00 and Friday 16:00 all fit your budget.")],  # a summary that is wrong
    )
    call = session_with(claude, limits=PRICED)
    await call.heard("Dental clinic, hello.")
    await call.heard("Tuesday 15:30 is 100 plus a 25 fee, Thursday 17:00 about 90, Friday 16:00 is 95 euros.")
    assert [(o["status"], o["fits"]) for o in call.options] == [
        ("outside", False), ("unverified", False), ("fits", True)]
    told = [part["content"] for message in claude.asked[-1]["messages"] if isinstance(message["content"], list)
            for part in message["content"] if isinstance(part, dict) and part.get("type") == "tool_result"]
    assert "Outside the limits: 125" in told[0]
    assert "can't be checked" in told[1] and "Ask them" in told[1]
    assert told[2] == "Recorded."

    summary = await summarize(call, client=claude)
    assert summary.startswith("Options that fit: 2026-12-25 16:00.")
    assert "I couldn't check 2026-12-24 17:00" in summary and "isn't definite" in summary
    assert "1 other didn't fit." in summary and "Nothing was booked." in summary
    assert "all fit" not in summary
    assert status_of(call, answered=True) == "done"


async def test_only_unverified_options_are_never_a_done_call_or_a_fitting_one():
    claude = ScriptedClaude(
        [tool("note_option", day="2026-12-22", time="15:30", price="unknown")],
        [text("Thank you, goodbye."), tool("end", reason="options collected")],
        [text("Tuesday 15:30 fits.")],
    )
    call = session_with(claude, limits=PRICED)
    await call.heard("Dental clinic, hello.")
    await call.heard("Tuesday 15:30, I don't know the price.")
    summary = await summarize(call, client=claude)
    assert summary.startswith("No option surely fits your limits. I couldn't check 2026-12-22 15:30")
    assert "ask before you take it" in summary
    assert status_of(call, answered=True) == "partial"
    assert plain_summary(call) == summary


async def test_an_option_recorded_again_after_asking_counts_as_the_newest():
    claude = ScriptedClaude(
        [tool("note_option", day="2026-12-22", time="15:30", price="about 90")],
        [text("Is that 90 exactly, with everything?")],
        [tool("note_option", day="2026-12-22", time="15:30", price="90 euros in total")],
        [text("Thank you, goodbye."), tool("end", reason="options collected")],
    )
    call = session_with(claude, limits=PRICED)
    await call.heard("Dental clinic, hello.")
    await call.heard("Tuesday 15:30, about 90.")
    await call.heard("Yes, 90 euros in total.")
    assert [o["status"] for o in call.options] == ["unverified", "fits"]
    assert plain_summary(call) == "Options that fit: 2026-12-22 15:30. Nothing was booked."


async def test_a_plan_that_may_commit_agrees_to_nothing_it_could_not_check():
    claude = ScriptedClaude(
        [tool("note_option", day="2026-12-22", time="15:30", price="about 90")],
        [text("Yes, please book it for Tuesday.")],
        [tool("note_option", day="2026-12-24", time="17:00", price="90 euros")],
        [text("Yes, please book Thursday at 17:00.")],
    )
    call = session_with(claude, limits=PRICED, may_commit=True)
    await call.heard("Dental clinic, hello.")
    refused = await call.heard("Tuesday 15:30, about 90. Shall I book it?")
    assert refused == CANT_COMMIT.format(user=USER)
    assert call.guarded[-1]["why"] == "commitment without an option that surely fits"
    agreed = await call.heard("Or Thursday 17:00 for 90 euros.")
    assert agreed == "Yes, please book Thursday at 17:00."


async def test_the_spoken_result_of_a_whole_pretend_call(calls, jarvis):  # noqa: F811
    calls.client = ScriptedClaude(
        [tool("note_option", day="2026-12-22", time="15:30", price="2 people at 65 each"),
         tool("note_option", day="2026-12-24", time="17:00", price="65 per person")],
        [text("Thank you, goodbye."), tool("end", reason="options collected")],
        [text("Both Tuesday 15:30 and Thursday 17:00 fit.")])
    stop = pretend_line(jarvis.manager, ["Clinic, hello.", "Tuesday 15:30 is 65 each for two, Thursday 65 per person.",
                                         "Okay, bye."])
    plan_id = await planned(calls, limits=PRICED | {"max_price": 100})
    assert "Max price: 100 in total" in (await calls.plan_tool({
        "to": {"number": "+40211234567"}, "objective": "x", "limits": {"max_price": 100}})).content
    assert not (await calls.place_tool({"plan_id": plan_id})).is_error
    for _ in range(100):
        await asyncio.sleep(0.02)
        if calls.session is None:
            break
    stop()
    status, summary = calls.ctx.store.execute("SELECT status, summary FROM calls WHERE id=?", (plan_id,)).fetchone()
    assert status == "partial"
    assert summary.startswith("No option surely fits your limits. I couldn't check 2026-12-24 17:00 "
                              "(the price is per person and I don't know for how many)")
    assert "1 other didn't fit." in summary
    spoken = [str(said) for said in jarvis.announced]
    assert any("No option surely fits" in said for said in spoken) and not any("Both" in said for said in spoken)
    plan = calls.work_seen[-1]["plan"]
    assert [step["done"] for step in plan] == [False, False]
    assert plan[0]["text"].endswith("(doesn't fit)") and plan[1]["text"].endswith("(not checked: ask)")
