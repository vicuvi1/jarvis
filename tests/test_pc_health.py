# ruff: noqa: F811  (the imported `jarvis` fixture is used as a test argument)
"""What Jarvis says about the PC, from made-up measurements, and one real look."""
import sys
from dataclasses import replace

import pytest

from plugins.pc_health.plugin import Look, app_name, look, on_for
from tests.test_first_plugins import jarvis, say  # noqa: F401

FINE = Look(cpu=12, memory_percent=48, memory_used_gb=7.7, memory_total_gb=16, disk_free_gb=120,
            disk_percent_free=25, on_secs=5 * 3600, cpu_apps=[("Chrome", 6), ("Jarvis", 2)],
            memory_apps=[("Chrome", 3.2), ("Jarvis", 1.4)])


@pytest.fixture
def pc(jarvis, monkeypatch):
    def set_to(**changes):
        monkeypatch.setattr(sys.modules["jarvis_plugin_pc_health"], "look", lambda: replace(FINE, **changes))
    return set_to


async def test_a_healthy_pc(jarvis, pc):
    pc()
    assert await say(jarvis, "Why is my PC so slow?") == (
        "Nothing stands out: the processor is at 12 percent and the memory at 48, with 120 gigabytes "
        "free on the disk.")
    pc(on_secs=12 * 86400)
    assert (await say(jarvis, "How's my computer doing?")).endswith(
        "It has been on for 12 days, so a restart may help too.")


async def test_what_makes_it_slow_is_named_with_the_app(jarvis, pc):
    pc(memory_percent=93, cpu=97, cpu_apps=[("Windows Update", 61)],
       memory_apps=[("Windows", 6), ("Chrome", 5.25)], disk_free_gb=3.4)
    reply = await say(jarvis, "Why is my laptop slow?")
    assert reply == ("The memory is 93 percent full; Windows uses the most, about 6 gigabytes. "
                     "The processor is 97 percent busy, mostly with Windows Update at 61 percent. "
                     "The disk is almost full: 3.4 gigabytes free. Closing Chrome would help most.")


async def test_which_apps_use_the_most(jarvis, pc):
    pc()
    assert await say(jarvis, "What's using my memory?") == (
        "7.7 of 16 gigabytes are in use. The most: Chrome with about 3.2, Jarvis with about 1.4.")
    assert await say(jarvis, "What's eating my CPU?") == (
        "The processor is 12 percent busy: Chrome at 6 percent, Jarvis at 2 percent.")
    pc(battery=15, plugged_in=False)
    assert "The battery is at 15 percent" in await say(jarvis, "Why is my PC slow?")
    assert "Battery: 15%" in (await jarvis.manager.run_tool("pc_health__look", {})).content


def test_names_and_times_people_understand():
    assert app_name("chrome.exe") == "Chrome" and app_name("svchost.exe") == "Windows services"
    assert app_name("obs64.exe") == "Obs64" and app_name("") == "Windows"
    assert on_for(86400 * 1.5) == "1 day" and on_for(7300) == "2 hours" and on_for(5) == "less than a minute"


def test_a_real_look_at_this_computer():
    found = look(secs=0.05)
    assert 0 <= found.cpu <= 100 and 0 < found.memory_used_gb < found.memory_total_gb
    assert found.disk_free_gb >= 0 and found.on_secs > 0 and found.memory_apps
