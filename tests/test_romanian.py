# ruff: noqa: F811  (the imported fixtures are used as test arguments)
"""Romanian (roadmap phase 5, slice 6): yes/no/stop, instant commands, the language switch.
Romanian patterns never catch English sentences, and the other way round."""
import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytest

from brain import romanian
from brain.confirm import ConfirmGate, PendingAction, is_no, is_stop, is_yes
from brain.pipeline import RouterProcessor
from brain.router import Router
from tests.test_engine import engine  # noqa: F401
from tests.test_first_plugins import jarvis  # noqa: F401


@pytest.mark.parametrize("text", ["Da.", "Da, trimite.", "Sigur.", "De acord", "Da, te rog"])
def test_romanian_yes(text):
    assert is_yes(text) and not is_no(text)


@pytest.mark.parametrize("text", ["Nu.", "Nu trimite", "Las-o.", "Anulează"])
def test_romanian_no(text):
    assert is_no(text) and not is_yes(text)


@pytest.mark.parametrize("text", ["Gata.", "Oprește-te!", "Taci.", "Stai.", "Stop", "Gata, te rog."])
def test_romanian_stop(text):
    assert is_stop(text)


@pytest.mark.parametrize("text", ["Gata cu asta?", "Stai să mă gândesc", "Nucleus", "Now what",
                                  "Data is ready", "Day one"])
def test_english_and_longer_romanian_are_not_yes_no_or_stop(text):
    assert not is_stop(text) and not is_no(text) and not is_yes(text)


@pytest.mark.parametrize("said, english", [
    ("Pune un cronometru de cinci minute.", "set a timer for 5 minutes"),
    ("Pune-mi un timer de 1 minut", "set a timer for 1 minute"),
    ("Dă mai tare", "volume up"),
    ("Mai încet, te rog.", "volume down"),
    ("Deschide Chrome, te rog.", "open Chrome"),
    ("Volumul la 30", "set the volume to 30"),
    ("Pauză.", "pause music"),
    ("Pornește muzica", "resume music"),
    ("Următoarea melodie", "next song"),
    ("Deschide Spotify", "open Spotify"),
    ("Oprește sunetul", "mute"),
])
def test_romanian_commands_become_the_english_ones(said, english):
    assert romanian.translate(said)[0] == english


@pytest.mark.parametrize("said", ["Open Spotify", "Set a timer for five minutes", "Pause", "Volume up",
                                  "Next song", "Mute", "What time is it?", "Play some music",
                                  "Speak up", "Da Vinci code"])
def test_english_sentences_are_never_romanian_commands(said):
    assert romanian.translate(said) is None and romanian.time_or_date(said) is None
    assert romanian.language_wanted(said) is None


def test_time_and_date_in_romanian():
    now = datetime(2026, 12, 14, 9, 5)
    assert romanian.time_or_date("Cât e ora?", now) == "Este ora 09:05."
    assert romanian.time_or_date("Ce zi e azi?", now) == "Azi e luni, 14 decembrie."


@pytest.mark.parametrize("said, code", [("Speak Romanian", "ro"), ("Vorbește în română", "ro"),
                                        ("Vorbește în engleză", "en"), ("Switch to English", "en")])
def test_the_language_switch(said, code):
    assert romanian.language_wanted(said) == code


def processor_for(jarvis):
    gate = ConfirmGate()
    said = []
    processor = RouterProcessor(Router(jarvis.manager, gate), gate, said.append)
    processor.pushed = []

    async def push_frame(frame, direction=None):
        processor.pushed.append(frame)

    processor.push_frame = push_frame
    return processor, gate, said


async def test_a_romanian_timer_runs_and_is_answered_in_romanian(jarvis):
    processor, _, said = processor_for(jarvis)
    assert await processor.handle("Pune un cronometru de cinci minute.", local=True) is True
    assert said == ["Gata, cronometru de 5 minute."]
    timers = await jarvis.manager.run_tool("timers__list", {})
    assert "5" in timers.content


async def test_da_accepts_a_waiting_approval(jarvis):
    processor, gate, said = processor_for(jarvis)

    async def run():
        return "Trimis."

    gate.ask(PendingAction(prompt="Trimit emailul? Spune da sau nu.", run=run, from_tool=False))
    assert await processor.handle("Da.", local=True) is True
    assert said == ["Trimis."]


async def test_gata_stops(jarvis):
    processor, _, said = processor_for(jarvis)
    handled = []
    processor.on_handled = lambda kind, detail: handled.append(kind)
    assert await processor.handle("Gata.", local=True) is True
    assert handled == ["stop"] and said == []


async def test_speak_romanian_switches_the_language(jarvis):
    processor, _, said = processor_for(jarvis)
    asked = []
    processor.change_language = asked.append
    assert await processor.handle("Speak Romanian, please", local=True) is True
    assert asked == ["ro"] and said == []


def test_the_engine_saves_the_language_and_starts_again(engine):
    stored, restarted = {}, []
    engine.manager.app_settings = SimpleNamespace(set=stored.__setitem__, get=lambda key, default=None: default)

    async def restart(settings, api_key, **kwargs):
        restarted.append(settings["language"])

    engine._restart = restart
    engine.started_with = ({"language": "en"}, "key")
    engine.run(engine._change_language("ro"))
    assert stored == {"language": "ro"} and restarted == ["ro"]
    assert engine.unspoken == ["Bine, vorbim în română."]
    asyncio.run_coroutine_threadsafe(asyncio.sleep(0), engine.loop).result()
