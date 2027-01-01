"""Questions from the phone (Telegram, the companion app) in the voice engine: one at a time,
never over the PC's own conversation, answered only to the device that asked, not spoken."""
import asyncio
import time
from types import SimpleNamespace

from pipecat.frames.frames import LLMTextFrame, TranscriptionFrame

from tests.test_engine import engine  # noqa: F401
from voice.engine import PRIVATE_ON_PC


class Tap:
    def __init__(self):
        self.frames = []

    async def broadcast_interruption(self):
        pass

    async def push_frame(self, frame):
        if isinstance(frame, TranscriptionFrame):
            self.frames.append(frame)


def ready(voice):
    voice.transcript_tap = Tap()
    voice.gate = SimpleNamespace(held=False, open_while_thinking=lambda: None, raw_peak=None, secs=0.0)
    voice.output = SimpleNamespace()
    voice.replies = []

    async def on_reply(event):
        voice.replies.append(event)

    voice.manager.bus.subscribe("reply", on_reply)
    voice.on_event({"type": "status", "value": "idle"})
    return voice


def wait(voice, seconds=0.05):
    voice.run(asyncio.sleep(seconds))
    time.sleep(0.01)


def ask(voice, text, request_id, channel="telegram"):
    voice.run(voice.manager.bus.publish("ask", {"text": text, "request_id": request_id,
                                                "channel": channel}))
    wait(voice)


def answer(voice, text):
    """Claude's reply to the current turn is complete, and Jarvis goes quiet."""
    voice.reply_text = text
    voice.run(asyncio.to_thread(lambda: None))
    voice.loop.call_soon_threadsafe(voice._tell_reply, text)
    wait(voice)
    voice.on_event({"type": "status", "value": "idle"})
    wait(voice)


def test_a_phone_question_is_asked_silently_with_its_id(engine):  # noqa: F811
    voice = ready(engine)
    ask(voice, "What's the weather?", "phone0000001")
    frame = voice.transcript_tap.frames[-1]
    assert frame.text == "What's the weather?"
    assert frame.metadata["request_id"] == "phone0000001" and frame.metadata["channel"] == "telegram"
    assert {"type": "user", "text": "What's the weather?", "channel": "telegram"} in voice.events
    assert voice._phone_is_quiet()
    answer(voice, "Sunny.")
    assert voice.replies == [{"text": "Sunny.", "request_id": "phone0000001", "channel": "telegram"}]
    assert not voice._phone_is_quiet() and voice.remote_turn is None


def listen_to_parts(voice):
    parts = []

    async def on_part(event):
        parts.append(event)

    voice.manager.bus.subscribe("reply_part", on_part)
    return parts


def words(voice, *pieces):
    for piece in pieces:
        voice.loop.call_soon_threadsafe(voice._on_llm, LLMTextFrame(piece))


def test_the_phone_sees_the_answer_grow_and_what_jarvis_does(engine):  # noqa: F811
    voice = ready(engine)
    parts = listen_to_parts(voice)
    ask(voice, "What's on today?", "phone0000001", "phone")
    assert parts == [], "nothing to show yet"
    voice.work.add_step("call1", "google__calendar_today", {})
    voice.loop.call_soon_threadsafe(voice._show_work)
    wait(voice, 0.3)
    who = {"request_id": "phone0000001", "channel": "phone"}
    calendar = {"title": "Check today's calendar", "tool": "google__calendar_today", "detail": "", "status": "running", "sources": None}
    assert parts == [{"text": "", "step": "Check today's calendar", "steps": [calendar], **who}]
    voice.work.end_step("call1", "ok")
    words(voice, "Two ", "meet", "ings ")
    wait(voice, 0.3)
    assert parts[1:] == [{"text": "Two meetings", "step": "", "steps": [calendar | {"status": "ok"}], **who}], "quick pieces go together"
    words(voice, "today.")
    answer(voice, "Two meetings today.")
    wait(voice, 0.3)
    assert len(parts) == 2 and voice.replies[-1]["text"] == "Two meetings today.", "no part after the answer"


def test_what_is_said_at_the_pc_or_in_private_is_never_a_part(engine):  # noqa: F811
    voice = ready(engine)
    parts = listen_to_parts(voice)
    voice.run(voice._send_text("Desktop question"))
    words(voice, "Desktop answer")
    wait(voice, 0.3)
    answer(voice, "Desktop answer")
    ask(voice, "Phone question", "phone0000001", "phone")
    words(voice, "Something ")
    wait(voice)
    voice.private = True
    wait(voice, 0.3)
    assert parts == []


def test_the_phone_is_spoken_aloud_only_when_asked_for(engine):  # noqa: F811
    voice = ready(engine)
    voice.manager.app_settings["speak_phone_questions"] = True
    ask(voice, "Hi", "phone0000001")
    assert not voice._phone_is_quiet()


def test_a_phone_question_waits_while_jarvis_is_busy(engine):  # noqa: F811
    voice = ready(engine)
    voice.on_event({"type": "status", "value": "speaking"})
    ask(voice, "Second question", "phone0000002")
    assert voice.transcript_tap.frames == [] and len(voice.remote_queue) == 1
    voice.on_event({"type": "status", "value": "idle"})
    wait(voice)
    assert voice.transcript_tap.frames[-1].metadata["request_id"] == "phone0000002"


def test_a_desktop_question_during_a_phone_turn_goes_first(engine):  # noqa: F811
    voice = ready(engine)
    ask(voice, "Phone question", "phone0000001")
    voice.run(voice._send_text("Desktop question"))
    desktop = voice.transcript_tap.frames[-1]
    assert desktop.text == "Desktop question" and desktop.metadata["channel"] == "typed"
    assert not voice._phone_is_quiet() and voice.remote_turn is None
    answer(voice, "Desktop answer")
    assert voice.replies[0]["request_id"] == desktop.metadata["request_id"]
    assert voice.replies[0]["request_id"] != "phone0000001"
    again = voice.transcript_tap.frames[-1]
    assert again.text == "Phone question" and again.metadata["request_id"] == "phone0000001"
    answer(voice, "Phone answer")
    assert voice.replies[-1] == {"text": "Phone answer", "request_id": "phone0000001",
                                 "channel": "telegram"}


def test_the_same_text_twice_from_the_phone_is_asked_twice(engine):  # noqa: F811
    voice = ready(engine)
    ask(voice, "Flip a coin", "phone0000001")
    answer(voice, "Heads.")
    ask(voice, "Flip a coin", "phone0000002")
    assert [f.metadata["request_id"] for f in voice.transcript_tap.frames] == [
        "phone0000001", "phone0000002"]


def test_private_mode_answers_the_phone_at_once(engine):  # noqa: F811
    voice = ready(engine)
    voice.private = True
    ask(voice, "Read my email", "phone0000001")
    assert voice.transcript_tap.frames == []
    assert voice.replies == [{"text": PRIVATE_ON_PC, "request_id": "phone0000001",
                              "channel": "telegram"}]


def test_a_phone_turn_without_words_back_still_ends(engine):  # noqa: F811
    voice = ready(engine)
    ask(voice, "stop", "phone0000001")
    voice.on_event({"type": "status", "value": "idle"})
    wait(voice)
    assert voice.replies and voice.replies[0]["request_id"] == "phone0000001"
    assert voice.remote_turn is None
