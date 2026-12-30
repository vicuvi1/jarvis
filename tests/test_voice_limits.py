"""Offline tests for the shared voice budget and phone failover."""
import asyncio
import json
from datetime import date
from types import SimpleNamespace

import httpx
import pytest

from voice import cartesia, phone_tts


@pytest.fixture
def counter(tmp_path, monkeypatch):
    path = tmp_path / "count.json"
    monkeypatch.setattr(cartesia, "FILE", path)
    monkeypatch.setattr(cartesia, "today", lambda: date(2026, 5, 2))
    return path


@pytest.mark.parametrize("bad", [{}, {"day": -1}, {"day": 32}, {"used": "7"}, {"used": -1}, {"used": True},
                                 {"free_only": None}, {"refused": 3}, {"again": []}, {"used": 1e99}])
def test_invalid_counter_blocks_requests(counter, bad):
    counter.write_text(json.dumps(cartesia.NEW | bad if bad else {}))
    assert cartesia.credits()["left"] == 0
    assert not cartesia.take("Hello")


async def test_empty_phone_response_cannot_renew_exhausted_balance(counter, monkeypatch):
    counter.write_text(json.dumps(cartesia.NEW | {"refused": "2026-05-01", "used": cartesia.FREE_CREDITS,
                                                 "problem": "used_up"}))
    assert not cartesia.fits("x" * cartesia.FREE_CREDITS)

    async def empty(*args, **kwargs):
        return httpx.Response(200, content=b"")

    monkeypatch.setattr(httpx.AsyncClient, "post", empty)
    assert not await cartesia.speak_mp3("Hello", "key", "", "en", 1)
    assert cartesia.credits()["problem"] == "used_up"
    assert not cartesia.take("Again")


async def test_slow_phone_provider_yields_to_next_allowed_voice(monkeypatch):
    calls = []

    async def speak(place, *args):
        calls.append(place)
        if place == "cartesia":
            await asyncio.sleep(1)
            return b"late"
        return b"next"

    monkeypatch.setattr(phone_tts, "TTS_TIMEOUT_SECS", 0.05)
    monkeypatch.setattr(phone_tts, "_place_mp3", speak)
    monkeypatch.setattr(phone_tts, "plan_speech", lambda settings: SimpleNamespace(online=["cartesia", "edge"]))
    assert await phone_tts.speak_mp3("Hello there.", {}) == b"next"
    assert calls == ["cartesia", "edge"]


async def test_earlier_audio_cannot_undo_a_newer_quota_refusal(counter, monkeypatch):
    async def overlap(*args, **kwargs):
        cartesia.used_up()  # a second request was refused while the first was in flight
        return httpx.Response(200, content=b"audio")

    monkeypatch.setattr(httpx.AsyncClient, "post", overlap)
    assert await cartesia.speak_mp3("First", "key", "", "en", 1) == b"audio"
    assert not cartesia.take("Third")


async def test_daily_retry_with_audio_starts_new_budget(counter, monkeypatch):
    counter.write_text(json.dumps(cartesia.NEW | {"used": cartesia.FREE_CREDITS, "refused": "2026-05-01"}))

    async def success(*args, **kwargs):
        return httpx.Response(200, content=b"audio")

    monkeypatch.setattr(httpx.AsyncClient, "post", success)
    assert await cartesia.speak_mp3("Hello", "key", "", "en", 1) == b"audio"
    assert cartesia.credits()["used"] == 5
    assert cartesia.take("Again")


def test_romanian_interruptions_are_whole_requests_only():
    from brain.confirm import is_stop

    for phrase in ("Așteaptă o secundă.", "Nu mai vorbi!", "Stai un moment", "Lasă-mă să vorbesc"):
        assert is_stop(phrase)
    for phrase in ("Nu mai vorbi despre vreme", "Așteaptă trenul", "Stai să caut", "Da", "Nu"):
        assert not is_stop(phrase)


async def test_phone_fallback_respects_one_total_deadline(monkeypatch):
    attempted = []

    async def slow(place, *args):
        attempted.append(place)
        await asyncio.sleep(1)

    monkeypatch.setattr(phone_tts, "TTS_TIMEOUT_SECS", 0.15)
    monkeypatch.setattr(phone_tts, "_place_mp3", slow)
    monkeypatch.setattr(phone_tts, "plan_speech", lambda settings: SimpleNamespace(online=["edge", "openai", "cartesia"]))
    assert await asyncio.wait_for(phone_tts.speak_mp3("Hello there.", {}), 0.4) == b""
    assert attempted == ["edge", "openai", "cartesia"]
