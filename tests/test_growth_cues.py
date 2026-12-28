"""Growth's opt-in sounds (plugins/growth/cues.py): which milestone gets which cue, when it stays silent,
and the wiring in the plugin with a stand-in player. No audio device is used anywhere here."""
import json
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.db import open_shared
from plugins.growth import cues, ledger
from plugins.growth.plugin import GrowthPlugin

SCHEMA = json.loads((Path(cues.__file__).parent / "plugin.json").read_text(encoding="utf-8"))["settings"]
DEFAULTS = {name: SCHEMA[name]["default"] for name in cues.SETTINGS}
ON = DEFAULTS | {"cues": True}
FREE = {"engine": "idle", "call": False, "private": False, "locked": False, "route": "default"}
NOON, NOW = 12, 1_000_000.0


def event(kind, utc=NOW, **payload):
    return {"kind": kind, "utc": utc, "payload": payload}


def values(pcm):
    return struct.unpack(f"<{len(pcm) // 2}h", pcm)


# The sounds

def test_a_cue_is_short_16_bit_sound_and_the_request_tick_lasts_70_ms():
    for name in cues.CUES:
        pcm = cues.tone(name, 40)
        assert len(pcm) % 2 == 0 and 0 < len(pcm) / 2 / cues.RATE <= 0.3
    assert len(cues.tone("request", 40)) // 2 == int(0.070 * cues.RATE)


@pytest.mark.parametrize("name", list(cues.CUES))
def test_the_loudest_point_follows_the_volume_and_never_clips(name):
    peaks = {volume: max(abs(value) for value in values(cues.tone(name, volume))) for volume in (0, 20, 40, 100, 500)}
    assert peaks[0] == 0
    assert peaks[40] == pytest.approx(0.4 * cues.TOP * 32767, abs=2) and peaks[20] == pytest.approx(peaks[40] / 2, abs=2)
    assert peaks[100] == pytest.approx(cues.TOP * 32767, abs=2) and peaks[500] == peaks[100] < 32767


def test_a_cue_begins_and_ends_without_a_click_and_each_one_sounds_different():
    made = {name: cues.tone(name, 100) for name in cues.CUES}
    assert len(set(made.values())) == len(cues.CUES)
    for pcm in made.values():
        assert abs(values(pcm)[0]) < 1000 and abs(values(pcm)[-1]) < 1000


def test_the_sound_becomes_a_wav_file_in_memory():
    wav = cues.as_wav(cues.tone("rollback", 40), cues.RATE)
    assert wav[:4] == b"RIFF" and wav[8:12] == b"WAVE" and len(wav) > len(cues.tone("rollback", 40))


# Which milestone

def test_only_milestones_get_a_cue():
    assert cues.which(event("claimed", why="now")) == "request"
    assert cues.which(event("verified")) == "verified"
    assert cues.which(event("reverted")) == "rollback"
    assert cues.which(event("awaiting_approval")) == "needs_you"


@pytest.mark.parametrize("kind", ["queued", "inspecting", "done", "no_change", "incomplete", "failed", "cancelled", "deferred",
                                  "attempt_sent", "attempt_settled", "source_started", "source_finished", "read", "write",
                                  "check_finished", "note", "proposed", "staged", "active_pending_health"])
def test_work_in_between_and_a_models_answer_are_silent(kind):
    assert cues.which(event(kind, why="now")) is None


@pytest.mark.parametrize("why", ["weekly", "first", "build", "area", ""])
def test_a_review_jarvis_started_by_itself_is_silent(why):
    assert cues.which(event("claimed", why=why)) is None
    assert cues.which({"kind": "claimed"}) is None


# When it stays silent

def test_with_the_settings_as_they_come_nothing_ever_sounds():
    assert DEFAULTS["cues"] is False
    heard = cues.Cues()
    for at, kind in enumerate(("verified", "reverted", "awaiting_approval")):
        assert cues.silent(cues.which(event(kind)), FREE, DEFAULTS, NOON) == "cues are off"
        assert heard.due([event(kind, NOW + at * 60)], NOW + at * 60, FREE, DEFAULTS, NOON) is None
    assert heard.last is None


def test_switched_on_and_nothing_in_the_way_it_sounds():
    for name in cues.CUES:
        assert cues.silent(name, FREE, ON, NOON) == ""


@pytest.mark.parametrize("name, setting", list(cues.CATEGORY.items()))
def test_each_kind_can_be_switched_off(name, setting):
    assert cues.silent(name, FREE, ON | {setting: False}, NOON) == "that kind is off"
    others = [one for one in cues.CUES if cues.CATEGORY[one] != setting]
    assert all(cues.silent(one, FREE, ON | {setting: False}, NOON) == "" for one in others)


@pytest.mark.parametrize("hour, quiet", [(21, False), (22, True), (23, True), (0, True), (7, True), (8, False), (12, False)])
def test_the_quiet_hours_go_past_midnight(hour, quiet):
    assert (cues.silent("verified", FREE, ON, hour) == "quiet hours") is quiet


def test_quiet_hours_within_a_day_and_none_at_all():
    assert cues.quiet(13, 12, 14) and not cues.quiet(14, 12, 14) and not cues.quiet(11, 12, 14)
    assert not any(cues.quiet(hour, 5, 5) for hour in range(24))


@pytest.mark.parametrize("fact, why", [
    ({"engine": "listening"}, "you are talking"), ({"engine": "thinking"}, "Jarvis is answering"),
    ({"engine": "speaking"}, "Jarvis is speaking"), ({"engine": "loading"}, "the voice is starting"),
    ({"engine": "something new"}, "Jarvis is busy"), ({"dictation": True}, "you are dictating"),
    ({"call": True}, "a call"), ({"private": True}, "private chat"), ({"replay": True}, "Jarvis is speaking"),
    ({"locked": True}, "the PC is locked"), ({"route": None}, "no known speakers")])
def test_every_reason_to_stay_silent(fact, why):
    assert cues.silent("verified", FREE | fact, ON, NOON) == why
    assert cues.Cues().due([event("verified")], NOW, FREE | fact, ON, NOON) is None


def test_speakers_nobody_told_about_mean_silence():
    assert cues.silent("verified", {"engine": "idle"}, ON, NOON) == "no known speakers"


# One cue at a time

def test_milestones_that_come_together_are_one_cue_the_most_important_one():
    burst = [event("claimed", NOW - 1.5, why="now"), event("verified", NOW - 1), event("awaiting_approval", NOW - 0.5),
             event("reverted", NOW)]
    assert cues.Cues().due(burst, NOW, FREE, ON, NOON) == "rollback"
    assert cues.Cues().due(burst[:3], NOW, FREE, ON, NOON) == "needs_you"
    assert cues.Cues().due(burst[:2], NOW, FREE, ON, NOON) == "verified"
    assert cues.Cues().due(burst[:1], NOW, FREE, ON, NOON) == "request"


def test_a_milestone_from_before_the_burst_is_not_played_after_it():
    assert cues.Cues().due([event("reverted", NOW - 30), event("verified", NOW)], NOW, FREE, ON, NOON) == "verified"


def test_never_two_cues_within_ten_seconds():
    heard = cues.Cues()
    assert heard.due([event("verified")], NOW, FREE, ON, NOON) == "verified"
    assert heard.due([event("reverted", NOW + 9)], NOW + 9, FREE, ON, NOON) is None
    assert heard.due([event("reverted", NOW + 10)], NOW + 10, FREE, ON, NOON) == "rollback"


def test_a_cue_that_stayed_silent_does_not_count_as_played():
    heard = cues.Cues()
    assert heard.due([event("verified")], NOW, FREE | {"engine": "speaking"}, ON, NOON) is None
    assert heard.due([event("reverted", NOW + 1)], NOW + 1, FREE, ON, NOON) == "rollback"


def test_what_is_over_is_never_played_later():
    heard = cues.Cues()
    assert heard.due([event("verified", NOW - cues.FRESH_SECS - 1)], NOW, FREE, ON, NOON) is None
    assert heard.due([event("claimed", NOW - cues.REQUEST_FRESH_SECS - 1, why="now")], NOW, FREE, ON, NOON) is None
    assert heard.due([event("claimed", NOW - 2, why="now")], NOW, FREE, ON, NOON) == "request"
    assert cues.Cues().due([], NOW, FREE, ON, NOON) is None


# Preview

def test_the_preview_also_sounds_while_cues_are_off_and_in_the_quiet_hours():
    heard = cues.Cues()
    assert heard.preview("verified", DEFAULTS, FREE) == cues.tone("verified", 40)
    assert heard.preview("rollback", ON | {"cue_volume": 80, "cue_quiet_from": 0, "cue_quiet_until": 23}) == cues.tone("rollback", 80)
    assert heard.last is None


def test_the_preview_never_sounds_over_speech_a_call_or_for_a_cue_that_is_not_there():
    heard = cues.Cues()
    for fact in ({"engine": "speaking"}, {"engine": "listening"}, {"call": True}, {"private": True}, {"route": None}):
        assert heard.preview("verified", ON, FREE | fact) == b""
    assert heard.preview("fanfare", ON, FREE) == b""


# In the plugin

@pytest.fixture
def growth(tmp_path, monkeypatch):
    store = open_shared(tmp_path / "growth.db")
    ledger.create(store)
    chosen, played, warned = dict(ON), [], []
    plugin = GrowthPlugin.__new__(GrowthPlugin)
    plugin.ctx = SimpleNamespace(store=store, settings=SimpleNamespace(get=lambda name: chosen[name]), is_private=lambda: False,
                                 log=SimpleNamespace(warning=lambda *said: warned.append(said)))
    plugin.engine, plugin.call_until, plugin.cut_off = "idle", 0.0, ""
    plugin.cues, plugin.cue_seen = cues.Cues(), None
    plugin.play_cue = lambda pcm, rate: played.append((pcm, rate))
    monkeypatch.setattr(cues, "route", lambda: "default")
    monkeypatch.setattr(cues, "locked", lambda: False)
    monkeypatch.setattr("plugins.growth.plugin.time.time", lambda: NOW)
    monkeypatch.setattr("plugins.growth.plugin.datetime", SimpleNamespace(now=lambda: SimpleNamespace(hour=NOON)))
    yield SimpleNamespace(plugin=plugin, store=store, chosen=chosen, played=played, warned=warned)
    store.close()


def run(store, *kinds, why="now", at=NOW):
    run_id = ledger.open_run(store, at, "review")
    ledger.append(store, run_id, "claimed", at, {"why": why})
    for kind in kinds:
        ledger.append(store, run_id, kind, at)
    return run_id


async def test_the_plugin_plays_one_cue_for_a_new_milestone_and_writes_nothing(growth):
    run(growth.store, "inspecting", "no_change")
    await growth.plugin.cue()
    assert growth.played == []  # what was there before the first look is the past
    run(growth.store, "inspecting")
    before = growth.store.execute("SELECT COUNT(*) FROM run_events").fetchone()[0], ledger.since_seen(growth.store)
    await growth.plugin.cue()
    assert growth.played == [(cues.tone("request", 40), cues.RATE)]
    await growth.plugin.cue()
    assert len(growth.played) == 1 and not growth.warned
    assert before == (growth.store.execute("SELECT COUNT(*) FROM run_events").fetchone()[0], ledger.since_seen(growth.store))


async def test_the_plugin_stays_silent_for_its_own_reviews_and_while_jarvis_speaks(growth):
    await growth.plugin.cue()
    run(growth.store, "inspecting", "no_change", why="weekly")
    await growth.plugin.cue()
    growth.plugin.engine = "speaking"
    run(growth.store, "inspecting")
    await growth.plugin.cue()
    growth.plugin.engine = "idle"
    await growth.plugin.cue()  # the moment is over: nothing is played afterwards
    assert growth.played == []


async def test_switched_off_the_plugin_reads_nothing_and_forgets_its_place(growth, monkeypatch):
    growth.chosen["cues"] = False
    monkeypatch.setattr(cues, "new_events", lambda *args: pytest.fail("the ledger was read"))
    run(growth.store, "inspecting")
    await growth.plugin.cue()
    monkeypatch.undo()
    growth.chosen["cues"] = True
    await growth.plugin.cue()
    assert growth.played == [] and growth.plugin.cue_seen is not None


async def test_a_broken_player_never_breaks_the_minute_timer(growth):
    def broken(pcm, rate):
        raise OSError("no device")

    growth.plugin.play_cue = broken
    await growth.plugin.cue()
    run(growth.store, "inspecting")
    await growth.plugin.cue()
    assert len(growth.warned) == 1 and "OSError" in growth.warned[0]
