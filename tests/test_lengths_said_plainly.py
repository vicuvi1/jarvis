"""\"Set a timer for 1 hour 30 minutes\", without "and", is how most people say it: it went to Claude."""
import pytest

from plugins.timers.plugin import TimersPlugin, say_duration
from tests.test_first_plugins import jarvis  # noqa: F401


async def length_of(jarvis, said: str) -> str | None:  # noqa: F811
    found = jarvis.router.find(said)
    if not found:
        return None
    seconds = TimersPlugin.length(None, found[2].groups)
    return seconds and say_duration(seconds)


@pytest.mark.parametrize("said, length", [
    ("Set a timer for 1 hour 30 minutes", "1 hour 30 minutes"),
    ("set a timer for 5 minutes 30 seconds", "5 minutes 30 seconds"),
    ("Timer one hour thirty minutes", "1 hour 30 minutes"),
    ("Set a timer for one hour twenty five minutes called pasta", "1 hour 25 minutes"),
    ("Set a timer for an hour and 15 minutes", "1 hour 15 minutes"),
    ("Set a timer for an hour and a half", "1 hour 30 minutes"),
    ("Set a timer for 90 minutes", "1 hour 30 minutes"),
    ("Wake me up in 1 hour 45 minutes", "1 hour 45 minutes"),
    ("Remind me in 1 hour 30 minutes to call Ana", "1 hour 30 minutes"),
    ("Remind me to call Ana in an hour and a half", "1 hour 30 minutes"),
])
async def test_the_whole_length_is_understood(jarvis, said, length):  # noqa: F811
    assert await length_of(jarvis, said) == length


@pytest.mark.parametrize("said", [
    "Set a timer for 5 minutes and 30 minutes", "Set a timer for 30 seconds 5 minutes",
    "Set a timer for an hour in thirty minutes", "Set a timer for 5 minutes or 10 minutes",
])
async def test_what_isnt_one_length_goes_to_claude(jarvis, said):  # noqa: F811
    assert not await length_of(jarvis, said)
