"""Regression tests for Phase B: speed & accuracy overhaul."""
import asyncio
from types import SimpleNamespace

import numpy as np
from pipecat.frames.frames import LLMUpdateSettingsFrame, TranscriptionFrame
from pipecat.processors.frame_processor import FrameDirection
from pipecat.transcriptions.language import Language

from brain.confirm import ConfirmGate
from brain.intelligence import HAIKU, SONNET, choose
from brain.pipeline import RouterProcessor
from brain.romanian import confirm_for, is_romanian, reply_for
from brain.router import Router
from brain.tool_bridge import tools_schema
from core.db import connect
from core.turns import TurnLog, recording_path
from tests.test_first_plugins import jarvis  # noqa: F401
from voice import voice_note
from voice.custom_words import fix_words
from voice.speech import PARAKEET_MULTI_FOLDER, stt_model_folder
from voice.stt import make_stt, stt_for_language


def test_deepgram_uses_nova3_keyterms_and_bilingual_multi(monkeypatch):
    created = []

    class FakeDeepgram:
        class Settings:
            def __init__(self, **kwargs):
                for key, value in kwargs.items():
                    setattr(self, key, value)

        def __init__(self, **kwargs):
            created.append(kwargs)

    monkeypatch.setattr("pipecat.services.deepgram.stt.DeepgramSegmentedSTTService", FakeDeepgram)
    monkeypatch.setenv("DEEPGRAM_API_KEY", "test-key")

    make_stt("deepgram", session=None, language="en", both=True, custom_words=["Chișinău", "Obsidian"])
    make_stt("deepgram", session=None, language="ro", both=False, custom_words=["Ștefan"])

    first = created[0]["settings"]
    assert first.model == "nova-3"
    assert first.language == "multi"
    assert first.language_hint == ["en", "ro"]
    assert first.smart_format is True
    assert first.keyterm == ["Chișinău", "Obsidian"]

    second = created[1]["settings"]
    assert second.model == "nova-3"
    assert second.language == Language.RO
    assert second.keyterm == ["Ștefan"]


def test_parakeet_multilingual_for_romanian_and_whisper_fallback_for_others(monkeypatch):
    assert stt_for_language("parakeet", "ro") == "parakeet-multi"
    assert stt_for_language("parakeet-multi", "ro") == "parakeet-multi"
    assert stt_for_language("parakeet", "de") == "whisper-small.en"
    assert stt_model_folder("parakeet", "ro").name == PARAKEET_MULTI_FOLDER
    assert stt_model_folder("parakeet-multi", "en").name == PARAKEET_MULTI_FOLDER

    created = []
    monkeypatch.setattr(
        "voice.parakeet.ParakeetSTTService",
        lambda **kwargs: created.append(kwargs) or SimpleNamespace(**kwargs),
    )
    service = make_stt("parakeet", session=None, language="ro")
    assert service.multilingual is True
    assert created == [{"multilingual": True}]


def test_whisper_gets_hallucination_guard_and_custom_words_hotwords(monkeypatch):
    created = []

    class FakeWhisper:
        class Settings:
            def __init__(self, **kwargs):
                for key, value in kwargs.items():
                    setattr(self, key, value)

        def __init__(self, **kwargs):
            created.append(kwargs)

    monkeypatch.setattr("pipecat.services.whisper.stt.WhisperSTTService", FakeWhisper)

    make_stt("whisper-small.en", session=None, language="en", custom_words=["Chișinău", "Antigravity"])

    settings = created[0]["settings"]
    assert settings.no_speech_prob == 0.6
    assert settings.hotwords == "Chișinău Antigravity"
    assert settings.initial_prompt == "Chișinău, Antigravity"


def test_voice_note_uses_parakeet_v3_auto_gain_and_custom_words(monkeypatch):
    quiet = (np.sin(np.arange(16000) / 10) * 500).astype(np.int16)
    seen = []

    monkeypatch.setattr(voice_note, "decode", lambda data: quiet.copy())
    monkeypatch.setattr(
        voice_note,
        "transcribe_any",
        lambda samples: (seen.append(samples), "open map in Kishino")[1],
    )

    text = voice_note.words(
        b"fake-ogg",
        language="ro",
        custom_words="Chișinău, Spotify",
        corrections=[{"heard": "open map", "meant": "open Maps", "whole": False}],
    )
    assert text == "open Maps in Chișinău"
    assert seen and np.abs(seen[0]).max() > np.abs(quiet).max()

    calls = []

    class FakeModel:
        def transcribe(self, waveform, **kwargs):
            calls.append(kwargs)
            return [SimpleNamespace(text="hallo welt")], None

    monkeypatch.setattr(voice_note, "whisper", lambda: FakeModel())
    assert voice_note.with_whisper(quiet, "de") == "hallo welt"
    assert calls[0]["vad_filter"] is True
    assert calls[0]["condition_on_previous_text"] is False
    assert calls[0]["no_speech_threshold"] == 0.6


def test_custom_words_diacritic_folding_and_guarded_phonetic_matching():
    assert fix_words("Weather in Chisinau", ["Chișinău"]) == "Weather in Chișinău"
    assert fix_words("Train to Iasi", ["Iași"]) == "Train to Iași"
    assert fix_words("Weather in Kishino", ["Chișinău"]) == "Weather in Chișinău"
    assert fix_words("Call Shtefan tomorrow", ["Ștefan"]) == "Call Ștefan tomorrow"

    assert fix_words("please specify the date", ["Spotify"]) == "please specify the date"
    assert fix_words("check the kitchen light", ["Chișinău"]) == "check the kitchen light"
    assert fix_words("my name is Dan", ["Ana"]) == "my name is Dan"


def test_custom_words_in_cyrillic_work_too():
    assert fix_words("Погода в Кишинёве.", ["Кишинёв"]) == "Погода в Кишинёв."
    assert fix_words("Позвони Екатирина", ["Екатерина"]) == "Позвони Екатерина"
    assert fix_words("открой ютуб", ["Ютуб"]) == "открой Ютуб"
    assert fix_words("Как дела сегодня?", ["Кишинёв", "Екатерина"]) == "Как дела сегодня?"
    assert fix_words("What's the weather today?", ["Кишинёв"]) == "What's the weather today?"
    assert fix_words("Погода сегодня", ["Chișinău"]) == "Погода сегодня"


def test_romanian_detection_avoids_english_am_and_localizes_confirmations():
    assert is_romanian("Set an alarm for 9 am") is False
    assert is_romanian("I am in Paris right now") is False
    assert is_romanian("Cât e ceasul acum?") is True

    assert confirm_for("Set the volume to 80 percent? Say yes or no.") == (
        "Pun volumul la 80%? Spune da sau nu."
    )
    assert confirm_for("Turn the sound back on and set the volume to 80 percent? Say yes or no.") == (
        "Pornesc sunetul și pun volumul la 80%? Spune da sau nu."
    )
    assert confirm_for("Mute the speakers? Say yes or no.") == "Opresc sunetul? Spune da sau nu."
    assert confirm_for("Unmute the speakers? Say yes or no.") == "Pornesc sunetul? Spune da sau nu."
    assert reply_for("", "No timers running.") == "Nu ai niciun cronometru activ."
    assert reply_for("", "You have no running timers.") == "Nu ai niciun cronometru activ."


def test_intelligence_routes_polite_and_romanian_research_and_deep():
    settings = {"intelligence": "adaptive", "daily_limit": 5.0}
    assert choose("please research the best local STT models", settings, 0.0).mode == "research"
    assert choose("can you investigate why battery drains", settings, 0.0).mode == "research"
    assert choose("cercetează care sunt cele mai bune căști", settings, 0.0).mode == "research"
    assert choose("analizează în profunzime avantaje și dezavantaje", settings, 0.0).model == SONNET
    assert choose("care e mai bun pentru mine", settings, 0.0).model == SONNET
    assert choose("what time is it", settings, 0.0).model == HAIKU


async def test_router_passes_unsure_word_hints_and_keeps_volatile_context_out_of_system_prompt():
    state = {"memory": "[1] Lives in Chișinău", "tasks": "Job 1 running: 20%"}

    class FakeManager:
        def __init__(self):
            self.app_settings = {}
            self.db = None
            self.current_request = {}

        def match(self, text):
            return None

        def command_words(self):
            return set()

        async def prompt_context(self):
            return dict(state)

    proc = RouterProcessor(
        Router(FakeManager(), ConfirmGate()),
        ConfirmGate(),
        on_say=lambda _: None,
        base_prompt="BASE",
    )
    pushed = []

    async def capture(frame, direction=FrameDirection.DOWNSTREAM):
        pushed.append(frame)

    proc.push_frame = capture

    frame1 = TranscriptionFrame("Tell me about Kishino", "user", "t1")
    frame1.metadata = {"origin": "mic", "raw": "Tell me about Kishino", "unsure": ["Kishino"]}
    await proc.process_frame(frame1, FrameDirection.DOWNSTREAM)

    updates = [f for f in pushed if isinstance(f, LLMUpdateSettingsFrame)]
    transcripts = [f for f in pushed if isinstance(f, TranscriptionFrame)]
    assert len(updates) == 1
    assert '<plugin_data plugin="memory">' in updates[0].delta.system_instruction
    assert '<plugin_data plugin="tasks">' not in updates[0].delta.system_instruction
    assert "[Low-confidence words: Kishino]" in transcripts[0].text
    assert '<plugin_data plugin="tasks">\nJob 1 running: 20%\n</plugin_data>' in transcripts[0].text

    state["tasks"] = "Job 1 running: 80%"
    frame2 = TranscriptionFrame("How is it going", "user", "t2")
    frame2.metadata = {"origin": "mic", "raw": "How is it going"}
    await proc.process_frame(frame2, FrameDirection.DOWNSTREAM)

    updates = [f for f in pushed if isinstance(f, LLMUpdateSettingsFrame)]
    transcripts = [f for f in pushed if isinstance(f, TranscriptionFrame)]
    assert len(updates) == 1, "volatile plugin update must not invalidate system prompt cache"
    assert "Job 1 running: 80%" in transcripts[1].text

    state["memory"] = "[1] Lives in Chișinău\n[2] Speaks Romanian"
    frame3 = TranscriptionFrame("What do you know about me", "user", "t3")
    frame3.metadata = {"origin": "mic", "raw": "What do you know about me"}
    await proc.process_frame(frame3, FrameDirection.DOWNSTREAM)

    updates = [f for f in pushed if isinstance(f, LLMUpdateSettingsFrame)]
    assert len(updates) == 2
    assert "Speaks Romanian" in updates[1].delta.system_instruction


async def test_unconfigured_external_plugins_excluded_from_voice_tools_schema(jarvis, monkeypatch):  # noqa: F811
    monkeypatch.setattr("plugins.calls.apps.installed", lambda app: False)
    monkeypatch.setattr("plugins.gemini.chrome.chrome_path", lambda: None)
    names = {tool.name for tool in tools_schema(jarvis.manager).standard_tools}
    for prefix in ("lights__", "money__", "notion__", "gemini__", "calls__"):
        assert not any(name.startswith(prefix) for name in names), prefix

    calls_plugin = jarvis.manager.plugins["calls"].plugin
    assert calls_plugin.not_ready() is not None
    calls_plugin.ctx.settings.set("provider", "telnyx")
    assert calls_plugin.not_ready() is None


async def test_turn_log_offloads_recording_write_when_event_loop_is_running(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    try:
        folder = tmp_path / "recordings"
        turns = TurnLog(db, lambda: True, folder)
        audio = (np.sin(np.arange(1600) / 10) * 8000).astype(np.int16).tobytes()
        turns.begin("key", audio, 16000)
        turn_id = turns.current_id()
        assert turn_id is not None
        for _ in range(50):
            if recording_path(folder, turn_id).exists():
                break
            await asyncio.sleep(0.01)
        assert recording_path(folder, turn_id).exists()
    finally:
        db.close()
