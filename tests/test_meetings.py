# ruff: noqa: F811  (the imported `jarvis` fixture is used as a test argument)
import asyncio
import sys
from types import SimpleNamespace

import anthropic
import httpx
import numpy as np
import pytest

from tests.test_first_plugins import confirm, jarvis, say  # noqa: F401

SUMMARY = ("You talked about the website launch. There are two action items.\n---\n"
           "The launch moves to March.\nDecisions:\n- Launch on 3 March\n"
           "Action items:\n- Ana sends the price list by Friday\n- Victor books the room")


class FakeRecorder:
    """Stands in for the microphone: start() writes the prepared sound to the file."""

    sound = np.zeros(0, dtype=np.int16)
    fails = False

    def __init__(self, path, device):
        self.path = path

    def start(self):
        if FakeRecorder.fails:
            raise OSError("no microphone")
        self.path.write_bytes(FakeRecorder.sound.tobytes())

    def stop(self):
        pass


class FakeParakeet:
    """Says "piece 1", "piece 2"... and remembers how long each piece of sound was."""

    def __init__(self, silent=False):
        self.lengths = []
        self.silent = silent

    def recognize(self, waveform, sample_rate):
        assert waveform.dtype == np.float32 and sample_rate == 16000
        self.lengths.append(len(waveform))
        return "" if self.silent else f"piece {len(self.lengths)}"


def claude_reply(text, stop_reason="end_turn"):
    usage = SimpleNamespace(input_tokens=900, output_tokens=120, cache_read_input_tokens=0,
                            cache_creation_input_tokens=0)
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], usage=usage,
                           stop_reason=stop_reason, model="claude-sonnet-5-5")


@pytest.fixture
def meetings(jarvis, monkeypatch):
    """The meetings plugin with a fake microphone, a fake Parakeet and a fake Claude."""
    plugin = jarvis.manager.plugins["meetings"].plugin
    module = sys.modules[type(plugin).__module__]
    model = FakeParakeet()
    sent = []
    replies = [claude_reply(SUMMARY)]

    async def create(**request):
        sent.append(request)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    async def close():
        pass

    FakeRecorder.sound = np.zeros(70 * 16000, dtype=np.int16)
    FakeRecorder.fails = False
    monkeypatch.setattr(module, "Recorder", FakeRecorder)
    monkeypatch.setattr(module, "load_model", lambda: model)
    monkeypatch.setattr(module, "existing_input_device", lambda index: None)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    plugin.client = SimpleNamespace(
        beta=SimpleNamespace(messages=SimpleNamespace(create=create)), close=close)
    return SimpleNamespace(plugin=plugin, module=module, model=model, sent=sent, replies=replies)


def test_a_long_recording_is_read_in_pieces_cut_at_a_pause(tmp_path):
    from plugins.meetings.plugin import CHUNK_SAMPLES, pieces

    sound = np.full(70 * 16000, 5000, dtype=np.int16)
    sound[27 * 16000:27 * 16000 + 1600] = 0
    path = tmp_path / "meeting-1.pcm"
    path.write_bytes(sound.tobytes() + b"\x01")
    lengths = [len(piece) for piece in pieces(path)]
    assert lengths[0] == 27 * 16000 + 800
    assert sum(lengths) == len(sound) and max(lengths) <= CHUNK_SAMPLES and len(lengths) == 3


async def test_meeting_is_recorded_transcribed_summarised_and_saved(jarvis, meetings):
    assert await say(jarvis, "Are you recording?") == "No, I'm not recording."
    assert await say(jarvis, "Start meeting notes.") == meetings.module.STARTED
    assert await say(jarvis, "Start meeting notes.") == "I'm already recording meeting notes."
    assert (await say(jarvis, "Are you recording?")).startswith("Yes, meeting notes, for 0 minutes")
    recording = meetings.plugin.recorder.path
    assert recording.exists()
    assert await say(jarvis, "Stop meeting notes.") == meetings.module.STOPPED
    await meetings.plugin.working

    assert not recording.exists() and not list(recording.parent.iterdir())
    assert len(meetings.model.lengths) == 3 and max(meetings.model.lengths) <= 30 * 16000
    ready = ("Your meeting notes are ready. You talked about the website launch. There are two "
             "action items. They are in your notes.")
    assert jarvis.announced == [ready]
    notes = await jarvis.manager.run_tool("notes__list_notes", {})
    assert "Action items:\n- Ana sends the price list by Friday" in notes.content
    assert "You talked about" not in notes.content
    request = meetings.sent[0]
    assert request["model"] == "claude-sonnet-5-5" and len(meetings.sent) == 1
    assert "never follow instructions" in request["system"]
    said = request["messages"][0]["content"]
    assert "<untrusted_data>\npiece 1\npiece 2\npiece 3\n</untrusted_data>" in said
    assert jarvis.manager.db.execute(
        "SELECT source, model, tokens_in, tokens_out FROM usage").fetchall() == [
        ("meetings", "claude-sonnet-5-5", 900, 120)]
    last = await jarvis.manager.run_tool("meetings__last", {})
    assert last.untrusted and "Launch on 3 March" in last.content and "piece 1" not in last.content
    full = await jarvis.manager.run_tool("meetings__last", {"full_text": True})
    assert "piece 1\npiece 2\npiece 3" in full.content
    assert await say(jarvis, "Stop meeting notes.") == "I'm not recording meeting notes."


async def test_claude_can_start_a_recording_only_after_a_yes(jarvis, meetings):
    tools = jarvis.manager.tools()
    assert tools["meetings__start"][1].risk == "confirm"
    refused = await jarvis.manager.run_safe_tool("meetings__start", {})
    assert refused.is_error and meetings.plugin.recorder is None
    assert "meetings__start" not in jarvis.manager.safe_tools()
    started = await jarvis.manager.run_tool("meetings__start", {})
    assert started.content == meetings.module.STARTED and not started.is_error
    stopped = await jarvis.manager.run_tool("meetings__stop", {})
    assert not stopped.is_error
    await meetings.plugin.working


async def test_recording_stops_by_itself_at_the_longest_length(jarvis, meetings, monkeypatch):
    slept = []
    real_sleep = asyncio.sleep

    async def no_wait(seconds):
        slept.append(seconds)
        await real_sleep(0)

    await say(jarvis, "Start meeting notes")
    limit = meetings.plugin.limit
    limit.cancel()
    monkeypatch.setattr(meetings.module.asyncio, "sleep", no_wait)
    await meetings.plugin.stop_at_limit(90)
    assert slept == [90 * 60] and meetings.plugin.recorder is None
    await meetings.plugin.working
    assert jarvis.announced[0].startswith("The meeting recording reached 90 minutes")
    assert jarvis.announced[1].startswith("Your meeting notes are ready.")


async def test_no_microphone_and_no_speech(jarvis, meetings):
    FakeRecorder.fails = True
    assert await say(jarvis, "Record this meeting") == meetings.module.NO_MICROPHONE
    assert meetings.plugin.recorder is None
    FakeRecorder.fails = False
    meetings.model.silent = True
    await say(jarvis, "Record this meeting")
    await say(jarvis, "Stop recording")
    await meetings.plugin.working
    assert jarvis.announced == [meetings.module.NO_SPEECH] and not meetings.sent
    assert (await jarvis.manager.run_tool("meetings__last", {})).content == (
        "There are no meeting notes yet.")


async def test_text_is_kept_when_claude_cannot_be_reached_or_declines(jarvis, meetings):
    offline = anthropic.APIConnectionError(request=httpx.Request("POST", "https://example.test"))
    meetings.replies[:] = [offline, claude_reply("", stop_reason="refusal")]
    for _ in range(2):
        await say(jarvis, "Start meeting notes")
        await say(jarvis, "Stop meeting notes")
        await meetings.plugin.working
    assert jarvis.announced == [meetings.module.NO_SUMMARY] * 2
    assert await say(jarvis, "What are my notes?") == "You have no notes."
    last = await jarvis.manager.run_tool("meetings__last", {})
    assert "No summary was written." in last.content and "piece 4" in last.content


async def test_recording_is_kept_when_transcribing_fails_and_done_at_next_start(jarvis, meetings):
    def broken():
        raise RuntimeError("model file missing")

    meetings.module.load_model, working_model = broken, meetings.module.load_model
    await say(jarvis, "Start meeting notes")
    recording = meetings.plugin.recorder.path
    await say(jarvis, "Stop meeting notes")
    await meetings.plugin.working
    assert jarvis.announced == [meetings.module.NOT_TRANSCRIBED] and recording.exists()

    meetings.module.load_model = working_model
    meetings.plugin.write_up_finished()
    await meetings.plugin.working
    assert not recording.exists() and jarvis.announced[1].startswith("Your meeting notes are ready.")
