"""No live models, network, audio devices or desktop actions."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from pipecat.frames.frames import LLMUpdateSettingsFrame

from brain.confirm import ConfirmGate, PendingAction, interruption_stop
from brain.conversation import Conversation
from brain.intelligence import COMPARE, DEEP, FAST, choose, classify
from brain.pipeline import usage_logger
from core.plugin import ToolResult
from core.usage import calls_since, log_usage
from tests.test_brain import manager, router_processor  # noqa: F401
from tests.test_first_plugins import jarvis  # noqa: F401
from voice import profiles
from voice.delivery import delivery, dictionary, rate_for, speak_names


@pytest.mark.parametrize(("heard", "wanted"), [
    ("Open Spotify... actually, no, YouTube.", "open youtube"),
    ("Open Chrome, I mean Firefox", "open firefox"),
    ("Open Spotify, actually no", ""),
    ("Let me think.", ""),
    ("Just thinking aloud, delete my notes.", ""),
    ("Put something energetic.", "play energetic music on youtube"),
    ("A little quieter.", "quieter"),
    ("Mai tare", "louder"),
    ("Deschide Spotify", "open spotify"),
    ("Abre Chrome", "open chrome"),
    ("Delete my notes", "Delete my notes"),
    ("Open Spotify actually send money", ""),
])
def test_speech_repair(heard, wanted):
    assert Conversation().repair(heard) == wanted


def test_continuations_expire_and_never_make_an_approval():
    talk = Conversation()
    assert talk.repair("open the...") == ""
    assert talk.repair("Spotify") == "open spotify"
    assert talk.repair("weather in") == ""
    assert talk.repair("London") == "weather in london"
    talk.repair("open")
    talk.until = 0
    assert talk.repair("Chrome") == "Chrome"
    talk.repair("open")
    assert talk.repair("yes") == "yes"
    assert interruption_stop("Let me finish")
    assert not interruption_stop("Let me finish the report")


async def test_correction_opens_only_the_final_site(jarvis, monkeypatch):  # noqa: F811
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    monkeypatch.setattr("os.startfile", opened.append)
    proc = router_processor(jarvis.manager, jarvis.gate, [])
    assert await proc.handle("Open Spotify... actually, no, YouTube.", local=True)
    assert opened == ["https://www.youtube.com"]


async def test_pending_action_is_never_approved_by_a_correction(manager):  # noqa: F811
    gate = ConfirmGate()
    proc = router_processor(manager, gate, [])
    run = AsyncMock()
    gate.ask(PendingAction("Send?", run, False))
    await proc.handle("actually yes", local=True)
    run.assert_not_awaited()
    assert not gate.pending


def test_local_voice_pacing():
    assert rate_for("Ready.", "minimal") > rate_for("Ready.", "friendly")
    assert rate_for("Ready.", "cinematic") < rate_for("Ready.", "friendly")
    assert rate_for("Room 12.", "minimal") < 1
    assert delivery("All done \u2014 ready", "cinematic") == "All done, ready"


async def test_literal_names():
    transform = speak_names("Ana=Ah nah, [.*]=Bad, New York=New Yawk, 123=fake")
    assert await transform("Ana in New York, banana", "sentence") == "Ah nah in New Yawk, banana"
    assert await transform("ana@example.net", "sentence") == "ana@example.net"
    assert not dictionary(".*=foo, Ana=<speak>, 123=one")


@pytest.mark.parametrize(("words", "kind"), [
    ("Compare three monitors", "compare"),
    ("Analyze this business opportunity", "deep"),
    ("Use maximum intelligence: choose a strategy", "maximum"),
    ("Research weather patterns in Europe", "research"),
    ("Build an application for my notes", "coding"),
    ("Summarize this email", "fast"),
])
def test_decision(words, kind):
    assert classify(words) == kind


async def test_opt_in_budget_and_reset(manager):  # noqa: F811
    proc = router_processor(manager, ConfirmGate(), [])
    proc.claude = True
    settings = manager.app_settings
    assert choose(manager, "deep") == FAST
    settings.set("intelligence", "adaptive")
    assert choose(manager, "deep") == FAST
    settings.set("daily_limit", .01)
    assert await proc.handle("lights on", local=True)
    assert not await proc.handle("Compare three cars", local=True)
    assert proc.selection == COMPARE
    assert not await proc.handle("Analyze the business idea", typed=True)
    assert proc.selection == DEEP
    assert not await proc.handle("What is a pear?", local=True)
    assert proc.selection == FAST
    changes = [f.delta for f in proc.pushed if isinstance(f, LLMUpdateSettingsFrame)]
    assert [(d.model, d.effort) for d in changes] == [COMPARE, DEEP, FAST]
    assert not await proc.handle("Compare three cars")
    assert proc.selection == FAST
    log_usage(manager.db, "voice", DEEP[0], 100000, 0)
    assert choose(manager, "deep") == FAST
    assert await proc.handle("Maximum intelligence: explain entropy", typed=True)


async def test_worker_dispatch_and_accounting(manager, monkeypatch):  # noqa: F811
    proc = router_processor(manager, ConfirmGate(), [])
    proc.claude = True
    manager.app_settings.set("intelligence", "adaptive")
    manager.app_settings.set("daily_limit", 1)
    monkeypatch.setattr(manager, "tools", lambda: {"tasks__start": (None, SimpleNamespace(risk="safe"))})
    run = AsyncMock(return_value=ToolResult("Started."))
    monkeypatch.setattr(manager, "run_tool", run)
    assert await proc.handle("Research local weather patterns", local=True)
    assert run.await_args.args[0] == "tasks__start"
    assert "independent sources" in run.await_args.args[1]["goal"]
    usage_logger(manager.db, None, lambda: DEEP[0])(SimpleNamespace(
        cache_read_input_tokens=None, cache_creation_input_tokens=None, prompt_tokens=120, completion_tokens=40))
    assert calls_since(manager.db, 0)[0]["model"] == DEEP[0]


async def test_cloud_preview_is_fixed_and_private_mode_blocks_it(manager, monkeypatch):  # noqa: F811
    monkeypatch.setattr(profiles, "env_var", lambda key: "fake")
    session = MagicMock()
    response = session.post.return_value.__aenter__.return_value
    response.status = 200
    response.read = AsyncMock(return_value=bytes(100))
    factory = MagicMock()
    factory.return_value.__aenter__.return_value = session
    monkeypatch.setattr(profiles.aiohttp, "ClientSession", factory)
    engine = SimpleNamespace(manager=manager, private=True)
    with pytest.raises(ValueError):
        await profiles.cloud_sample(engine)
    factory.assert_not_called()
    engine.private = False
    assert await profiles.cloud_sample(engine) == (bytes(100), 24000)
    assert session.post.call_args.kwargs["json"] == {"text": profiles.SAMPLE}
    assert not session.post.call_args.kwargs["allow_redirects"]
