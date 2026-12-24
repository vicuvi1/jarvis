# ruff: noqa: F811  (the imported `jarvis` fixture is used as a test argument)
"""Sums, conversions, currency and chance without Claude, and what must still go to Claude."""
import time

import aiohttp
import pytest

from plugins.quick.sums import BadSum, calculate, read_number, spoken
from tests.test_first_plugins import jarvis, say  # noqa: F401

RATES = {"result": "success", "rates": {"USD": 1, "EUR": 0.8, "GBP": 0.5, "RON": 4, "MDL": 16}}


def quick_with(jarvis, monkeypatch, answer):
    """The plugin with the rate service replaced: answer is its JSON, or an error to raise."""
    plugin, asked = jarvis.manager.plugins["quick"].plugin, []

    async def fetch():
        asked.append(1)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(plugin, "fetch_rates", fetch)
    return plugin, asked


@pytest.mark.parametrize(("text", "number"), [
    ("1,500", 1500), ("3,5", 3.5), ("two hundred and fifty", 250), ("a hundred", 100), ("sixteen", 16),
    ("twenty-five", 25), ("three point one four", 3.14), ("2.5 million", 2_500_000),
    ("one thousand two hundred", 1200), ("minus ten", -10), ("five six", None), ("five and six", None),
    ("twenty eleven", None), ("1,50,0", None)])
def test_numbers_as_people_say_them(text, number):
    assert read_number(text) == number


@pytest.mark.parametrize("expression", [
    "9**9**9", "2**100000", "round(5, -1000000000)", "1/0", "(-8)**0.5", "10.0**400", "'a'*9", "x + 1",
    "__import__('os').getcwd()", "(1).real", "[1][0]", "sqrt()", "1 +", "1" * 400, "True + 1"])
def test_the_calculator_refuses_what_is_not_a_reasonable_sum(expression):
    started = time.perf_counter()
    with pytest.raises(BadSum):
        calculate(expression)
    assert time.perf_counter() - started < 1


def test_results_are_said_without_float_noise():
    assert calculate("2 * (3 + 4) ^ 2") == 98
    assert spoken(calculate("0.1 + 0.2")) == ("0.3", False)
    assert spoken(10 / 3) == ("3.33", True)
    assert spoken(1 / 3) == ("0.3333", True)
    assert spoken(1234567) == ("1,234,567", False)


@pytest.mark.parametrize(("said", "answer"), [
    ("What's 15 percent of 240?", "15 percent of 240 is 36."),
    ("What is fifteen percent of two hundred and forty?", "15 percent of 240 is 36."),
    ("What's 20 percent off 85?", "85 with 20 percent off is 68."),
    ("100 plus 19%", "100 plus 19 percent is 119."),
    ("10 percent tip on 85", "A 10 percent tip on 85 is 8.5. That makes 93.5."),
    ("What's 2 plus 3 times 4?", "2 plus 3 times 4 is 14."),
    ("sixteen minus twenty", "Sixteen minus twenty is -4."),
    ("7 divided by 0", "You can't divide by zero."),
    ("What's the square root of 2?", "The square root of 2 is about 1.41."),
    ("Split 100 between 3 people", "About 33.33 each."),
    ("Convert 5 miles to kilometers", "5 miles is about 8.05 kilometers."),
    ("How many ounces in a cup?", "1 cup is 8 fluid ounces."),
    ("100 pounds in kilos", "100 pounds is about 45.36 kilograms."),
    ("20 degrees celsius in fahrenheit", "20 degrees Celsius is 68 degrees Fahrenheit."),
])
async def test_answered_at_once(jarvis, said, answer):
    assert await say(jarvis, said) == answer


@pytest.mark.parametrize("said", [
    "What's 9/11?", "24/7", "What's one thing I should do today?", "One more time", "Two",
    "How much is a coffee?", "How much is a pound of beef?", "What's 5 miles in kilos?",
    "What's 5 in the morning like?", "Split 100 between 0 people"])
async def test_left_to_claude(jarvis, said):
    assert await say(jarvis, said) is None


async def test_currency_uses_one_table_a_day(jarvis, monkeypatch):
    _, asked = quick_with(jarvis, monkeypatch, RATES)
    assert await say(jarvis, "100 dollars in lei") == "100 dollars is about 400 lei."
    assert await say(jarvis, "$100 to euros") == "100 dollars is about 80 euros."
    assert await say(jarvis, "How much is 50 pounds?") == "50 pounds is about 400 lei."
    assert len(asked) == 1
    await jarvis.manager.update_setting("quick", "currency", "MDL")
    assert await say(jarvis, "10 dollars in lei") == "10 dollars is about 160 Moldovan lei."
    assert await say(jarvis, "10 dollars in yen") == "I have no exchange rate for yen today."


async def test_old_rates_are_named_as_old_and_very_old_ones_not_used(jarvis, monkeypatch):
    plugin, _ = quick_with(jarvis, monkeypatch, RATES)
    await say(jarvis, "1 dollar in euros")
    quick_with(jarvis, monkeypatch, aiohttp.ClientConnectionError("no network"))
    plugin.ctx.store.execute("UPDATE rates SET ts = ?", (time.time() - 4 * 86400,))
    assert await say(jarvis, "10 dollars in euros") == (
        "10 dollars is about 8 euros. That rate is 4 days old.")
    plugin.ctx.store.execute("UPDATE rates SET ts = ?", (time.time() - 30 * 86400,))
    assert (await say(jarvis, "10 dollars in euros")).startswith("I can't reach the exchange rate service.")


@pytest.mark.parametrize("answer", [{}, {"result": "error"}, {"result": "success", "rates": {"USD": "x"}},
                                    [], {"result": "success", "rates": None}])
async def test_a_strange_answer_from_the_rate_service_is_said_plainly(jarvis, monkeypatch, answer):
    quick_with(jarvis, monkeypatch, answer)
    result = await jarvis.manager.run_tool("quick__convert", {"amount": 5, "from": "USD", "to": "EUR"})
    assert result.is_error and result.reason == "bad_answer"
    assert jarvis.manager.plugins["quick"].failures == 0


async def test_claude_gets_the_same_calculator_and_converter(jarvis):
    run = jarvis.manager.run_tool
    assert (await run("quick__calculate", {"expression": "1250 * 1.19 ** 2"})).content == "1770.125"
    assert (await run("quick__calculate", {"expression": "import os"})).is_error
    result = await run("quick__convert", {"amount": 2, "from": "kg", "to": "pounds"})
    assert result.content == "2 kilograms is about 4.41 pounds."
    assert (await run("quick__convert", {"amount": 2, "from": "kg", "to": "hours"})).is_error


async def test_chance_stays_in_its_range(jarvis):
    assert await say(jarvis, "Flip a coin") in ("Heads.", "Tails.")
    for _ in range(20):
        assert (await say(jarvis, "Roll a die")).rstrip(".") in "123456"
        assert (await say(jarvis, "Pick a number between 3 and 5")).rstrip(".") in "345"
    assert await say(jarvis, "Pick a number between 5 and 3") is None
