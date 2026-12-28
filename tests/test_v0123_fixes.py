"""Verification tests for the 5-phase v0.12.3 fixes:
- Phase 1: Self-echo guard, post-speak drain window, faster TTS chunking & pipeline pre-warm
- Phase 2: UI Hero Dot pointer-events & Mic Health pill markup
- Phase 3: Growth 2.0 Observe -> Learn (Pulse metrics + 1-click Apply/Undo rules)
- Phase 4: Dynamic tool selector, automatic vector recall, Hub remote approver
- Phase 5: Expanded node_agent capabilities & path safety
"""
from pathlib import Path
from types import SimpleNamespace

from pipecat.audio.vad.vad_analyzer import VADState

from brain.tool_bridge import select_tools_for_turn
from core.db import connect
from core.knowledge import Document, init_db, relevant_context, upsert_documents
from core.node_agent import execute_action
from core.plugin import Tool
from core.settings import DEFAULTS, Settings
from plugins.growth import learn
from tests.test_wake_word import FakeTurnModel, FakeVad, frame, make_gate
from voice.engine import is_noise_filler, is_self_echo
from voice.speech import EDGE_CHUNK_MIN_WORDS

# --- Phase 1: Voice Echo & Speed ---

def test_is_self_echo_blocks_residual_playback_but_allows_real_user_replies():
    spoken = "Sure, I have set a reminder for your dentist appointment at three tomorrow."
    # Residual echo right after speaking
    assert is_self_echo("appointment at three tomorrow", spoken, elapsed_secs=0.4) is True
    assert is_self_echo("your dentist appointment", spoken, elapsed_secs=0.0, speaking=True) is True
    # Single-word replies ("yes", "no", "stop") are NEVER dropped as echo
    assert is_self_echo("tomorrow", spoken, elapsed_secs=0.2) is False
    assert is_self_echo("yes", spoken, elapsed_secs=0.2) is False
    # Different user sentence right after speaking passes through
    assert is_self_echo("actually make it four o'clock instead", spoken, elapsed_secs=0.3) is False
    # After the echo window expires, even similar words pass through
    assert is_self_echo("dentist appointment at three", spoken, elapsed_secs=3.0) is False


def test_is_noise_filler_drops_single_hesitation_sounds_only():
    assert is_noise_filler("Uh") is True
    assert is_noise_filler("Um.") is True
    assert is_noise_filler("Mm.") is True
    assert is_noise_filler("Hmm...") is True
    assert is_noise_filler("Yes") is False
    assert is_noise_filler("Um open Spotify") is False


async def test_wake_word_gate_post_speak_drain_guard_blocks_echo_trigger():
    events = []
    gate = make_gate(events, FakeTurnModel(), heard="Jarvis")
    gate.vad = FakeVad([VADState.SPEAKING, VADState.SPEAKING])
    gate.guard_after_speaking(10.0)
    await gate.listen_for_name(frame(2000))
    assert events == [] and not gate.held
    assert await gate.user_started_talking(frame(2000)) is False


def test_tts_speed_and_chunking_defaults():
    assert DEFAULTS["edge_rate"] == "+10%"
    assert EDGE_CHUNK_MIN_WORDS <= 16


# --- Phase 2: UI Fixes ---

def test_ui_fixes_present_in_assets():
    root = Path(__file__).resolve().parent.parent
    scenes = (root / "ui/web/scenes.css").read_text(encoding="utf-8")
    html = (root / "ui/web/index.html").read_text(encoding="utf-8")
    focus_js = (root / "ui/web/focus.js").read_text(encoding="utf-8")
    companion_js = (root / "plugins/companion/web/app.js").read_text(encoding="utf-8")

    assert "pointer-events: none;" in scenes
    assert "position: relative;" in scenes
    assert "body.focus.ink .mic-health-pill" in scenes
    assert ".message.jarvis > .answer-bar" in scenes
    assert "mic-health-pill" in html
    assert "growth-pulse" in html
    assert 'heroTalk.addEventListener("pointerdown", pokeHeroDot)' in focus_js
    assert "echoCancellation: true" in companion_js


# --- Phase 3: Growth 2.0 Observe -> Learn ---

def test_growth_pulse_and_observe_learn_apply_undo(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    settings = Settings(db)
    settings.set("edge_rate", "+0%")
    settings.set("custom_words", "")

    import time
    now = time.time()
    db.execute("INSERT INTO turns (text, answered_by, rating, audio_ms, interrupt_ms, ts) VALUES (?,?,?,?,?,?)",
               ("Open Chisinau notes", "model", 1, 820, 210, now - 60))
    db.execute("INSERT INTO turns (text, answered_by, rating, audio_ms, interrupt_ms, ts) VALUES (?,?,?,?,?,?)",
               ("Check Chisinau weather", "model", 1, 900, None, now - 30))
    db.execute("INSERT INTO turns (text, answered_by, rating, audio_ms, interrupt_ms, ts) VALUES (?,?,?,?,?,?)",
               ("appointment at three", "echo", None, None, None, now - 10))
    db.commit()

    pulse = learn.pulse_metrics(db, days=7, now=now)
    assert pulse["total_turns"] == 3
    assert pulse["echo_caught"] == 1
    assert pulse["understood_pct"] == 100
    assert pulse["median_answer_ms"] == 860
    assert pulse["clean_interrupts_pct"] == 100

    proposals = learn.propose_rules(db, settings)
    kinds = {p["kind"] for p in proposals}
    assert "voice_speed" in kinds
    assert "vocabulary" in kinds

    # Apply voice speed rule and verify 1-click Undo restores "+0%"
    speed_rule = next(p for p in proposals if p["kind"] == "voice_speed")
    applied = learn.apply_rule(settings, speed_rule, now=now)
    assert applied["applied"] is True
    assert settings.get("edge_rate") == "+10%"

    undone = learn.undo_rule(settings, speed_rule["id"])
    assert undone["undone"] is True
    assert settings.get("edge_rate") == "+0%"

    # Apply vocabulary rule and verify Undo restores ""
    vocab_rule = next(p for p in proposals if p["kind"] == "vocabulary")
    applied_v = learn.apply_rule(settings, vocab_rule, now=now)
    assert applied_v["applied"] is True
    assert "Chisinau" in settings.get("custom_words")
    learn.undo_rule(settings, vocab_rule["id"])
    assert settings.get("custom_words") == ""


# --- Phase 4: Dynamic Tool Selector & Automatic Vector Recall ---

def test_select_tools_for_turn_keeps_core_and_filters_unrelated_domain_tools():
    async def noop(**kwargs):
        return "ok"

    owner = SimpleNamespace(ready=lambda: True)
    fake_tools = {
        "knowledge__search": (owner, Tool("search", "Search notes", {"properties": {}}, noop)),
        "tasks__add": (owner, Tool("add", "Add a task", {"properties": {}}, noop)),
        "spotify__play": (owner, Tool("play", "Play music on Spotify", {"properties": {}}, noop)),
        "finance__budget": (owner, Tool("budget", "Check monthly budget", {"properties": {}}, noop)),
        "weather__forecast": (owner, Tool("forecast", "Check rain forecast", {"properties": {}}, noop)),
    }
    manager = SimpleNamespace(tools=lambda: fake_tools)
    schema = select_tools_for_turn(manager, "play jazz on spotify", max_extra=2)
    names = {t.name for t in schema.standard_tools}
    assert "knowledge__search" in names
    assert "tasks__add" in names
    assert "spotify__play" in names
    assert "finance__budget" not in names


def test_relevant_context_accepts_query_embedding(tmp_path):
    db = connect(tmp_path / "k.db")
    init_db(db)
    upsert_documents(
        db,
        [Document(
            doc_id="note:1", source="note", title="Project Alpha",
            body="Secret launch plan for Chisinau office.", uri="jarvis://note/1",
        )],
    )
    out = relevant_context(db, "launch plan", query_embedding=[1.0, 0.0, 0.0])
    assert "Project Alpha" in out


# --- Phase 5: Device Node Agent Capabilities ---

def test_node_agent_safe_read_excerpt_and_allowlists(tmp_path, monkeypatch):
    # Outside safe folders must be rejected
    secret = tmp_path / "outside.txt"
    secret.write_text("top secret", encoding="utf-8")
    res = execute_action("read_excerpt", {"path": str(secret)})
    assert res["ok"] is False

    # Inside ~/Documents succeeds
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    docs = tmp_path / "Documents"
    docs.mkdir()
    note = docs / "plan.txt"
    note.write_text("hello from documents", encoding="utf-8")
    ok = execute_action("read_excerpt", {"path": str(note)})
    assert ok["ok"] is True
    assert "hello from documents" in ok["result"]

    # Arbitrary shell/app names are rejected
    bad_app = execute_action("open_app", {"name": "cmd.exe /c del *"})
    assert bad_app["ok"] is False
    bad_media = execute_action("media_control", {"command": "rm -rf"})
    assert bad_media["ok"] is False


def test_v0136_stop_listening_simple_confirm_and_compact_mini():
    from brain.confirm import is_stop
    from brain.tool_bridge import routine_simple_action
    from ui.mini import HEIGHT, WIDTH

    assert is_stop("Stop listening.") is True
    assert is_stop("Okay, stop reading") is True
    assert routine_simple_action("lights__switch", SimpleNamespace()) is True
    assert routine_simple_action("system__set_volume", SimpleNamespace()) is True
    assert routine_simple_action("system__set_mute", SimpleNamespace()) is True
    assert routine_simple_action("google__gmail_send", SimpleNamespace()) is False
    strict = SimpleNamespace(app_settings=SimpleNamespace(get=lambda k: k == "confirm_simple"))
    assert routine_simple_action("lights__switch", strict) is False
    assert (WIDTH, HEIGHT) == (304, 112)
    answer_js = (Path(__file__).resolve().parent.parent / "ui/web/answer.js").read_text(encoding="utf-8")
    assert "function copyButton(" in answer_js


async def test_v0136_my_voice_blocks_bystander_on_wake_word():
    events = []
    strangers = []
    gate = make_gate(events, FakeTurnModel(), heard="Jarvis open Spotify")
    gate.is_me = lambda _samples: False
    gate.on_stranger = lambda: strangers.append(True)
    gate.talking_secs = 0.8
    gate.vad = FakeVad([VADState.SPEAKING])
    await gate.check_name(paused=False)
    assert events == [] and not gate.held and strangers == [True]

