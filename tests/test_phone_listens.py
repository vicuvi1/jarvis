"""A phone that lies nearby and waits for "Jarvis, ...": over a real WebRTC line and the whole engine, and
the page in Chromium. Stand-ins as in tests/test_live_call.py."""
import asyncio
import json
import wave

import numpy as np
from aiortc import RTCSessionDescription
from playwright.sync_api import expect

from tests.test_companion import companion, paired  # noqa: F401
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_live_call import (  # noqa: F401
    RATE,
    TONE,
    DoneAtOnce,
    Hears,
    LoudnessVad,
    Phone,
    all_hung_up,
    desk,
    keep_trace,
    until,
)
from tests.test_phone_app import app  # noqa: F401
from tests.test_phone_page import FAKE_MICROPHONE, SMALLEST, USUAL, use, wait_until
from tests.test_whole_engine import whole_engine  # noqa: F401
from voice.engine import HEARD_AT_THE_PC
from voice.live_call import LiveCall


class Nearby(Phone):
    """The phone in its listening mode. first_words: what the check for the name hears now."""

    first_words = ""

    async def call(self) -> bool:
        self.engine.hear = lambda samples: self.first_words

        async def ask(words, request_id):
            self.asked.append(words)
            await self.engine.manager.bus.publish("ask", {"text": words, "request_id": request_id,
                                                          "channel": "phone", "call": 7})

        await self.pc.setLocalDescription(await self.pc.createOffer())
        event = {"device": 7, "offer": {"sdp": self.pc.localDescription.sdp, "type": "offer"}, "address": "",
                 "ask": ask, "by_name": True}
        await self.on_pc(self.engine.manager.bus.publish("live_call", event))
        await self.pc.setRemoteDescription(RTCSessionDescription(**event["answer"]))
        await until(lambda: self.pc.connectionState == "connected" and self.states()[-1:] == ["waiting"])
        await asyncio.sleep(0.3)
        return True


async def test_only_a_sentence_with_the_name_is_asked_and_a_follow_up_needs_none(desk, monkeypatch):  # noqa: F811
    monkeypatch.setattr("voice.wake_word.FOLLOW_UP_SECS", 1.5)
    monkeypatch.setattr("voice.live_call.FOLLOW_UP_SECS", 1.5)
    Hears.lines = ["Jarvis, what time is it?", "What day is it?"]
    phone = Nearby(desk.engine)
    try:
        await phone.call()
        phone.first_words = "what a long day"
        await phone.say(0.5)  # somebody else talks
        await asyncio.sleep(0.6)
        assert phone.asked == [] and phone.states() == ["waiting"] and Hears.lines[0].startswith("Jarvis")
        phone.first_words = "Jarvis, what time"
        await phone.say(0.7)
        await until(phone.hears_jarvis)
        await until(lambda: phone.states()[-1] == "listening", 12)
        await phone.say(0.7)
        await until(lambda: len(phone.asked) == 2)
        assert phone.asked == ["What time is it?", "What day is it?"]
        await until(lambda: phone.states()[-1] == "waiting", 12)
        assert desk.card.played == 0
    finally:
        await phone.pc.close()


async def test_one_sentence_heard_by_the_pc_and_the_phone_runs_once(desk):  # noqa: F811
    engine = desk.engine
    phone = Nearby(engine)
    question = {"text": "Set a timer for ten minutes", "channel": "phone", "call": 7}

    async def on_loop(do):
        return do()

    try:
        await phone.call()
        # The PC first, then the phone
        assert not engine.run(on_loop(lambda: engine._done_by_phone("Set a timer for ten minutes.")))
        engine.run(engine._on_ask(question | {"request_id": "a"}))
        assert [one["text"] for one in desk.replies] == [HEARD_AT_THE_PC]
        # The phone waits in line while the PC still listens: the PC takes it over
        engine.heard_by_name["pc"] = ("", 0.0)
        engine.gate.held = True
        engine.run(engine._on_ask(question | {"request_id": "b"}))
        assert not engine.run(on_loop(lambda: engine._done_by_phone("set a timer for 10 minutes")))
        await until(lambda: desk.replies[-1]["request_id"] == "b")
        assert not engine.remote_queue
        # It already runs from the phone: not again at the PC. Something else is always done
        assert engine.run(on_loop(lambda: engine._done_by_phone("Set a timer for ten minutes")))
        assert not engine.run(on_loop(lambda: engine._done_by_phone("What's the weather tomorrow?")))
        engine.gate.held = False
    finally:
        await phone.pc.close()


async def test_the_page_listens_until_it_is_switched_off(companion, app, tmp_path, monkeypatch):  # noqa: F811
    quiet = np.zeros(RATE * 2, np.int16)
    with wave.open(str(tmp_path / "mic.wav"), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        file.writeframes(np.concatenate([quiet, quiet, np.frombuffer(TONE, np.int16).repeat(2), quiet, quiet]).tobytes())
    monkeypatch.setattr("voice.wake_word.SileroVADAnalyzer", LoudnessVad)
    Hears.lines = ["Jarvis, what time is it?"] * 9
    calls, offers, running = [], [], []

    async def take(event):
        async def cut():
            pass

        offers.append(event["by_name"])
        if len(offers) == 2:
            return  # Jarvis is starting again: the phone keeps trying, it never takes turns
        call = LiveCall(event["ask"], cut, lambda samples: "Jarvis, what time")
        event["answer"] = await call.start(event["offer"], Hears(), DoneAtOnce())
        calls.append(call)
        running.append(asyncio.create_task(call.run()))

    async def on_ask(question):
        calls[-1].answered(question["request_id"])
        await companion.manager.bus.publish("reply", {"text": "Ten past six.\n---\n| a | b |", "request_id": question["request_id"]})

    companion.manager.bus.subscribe("live_call", take)
    companion.manager.bus.subscribe("ask", on_ask)
    waits = "Say “Jarvis” and what you want"

    def go(phone):
        page = phone.page
        page.evaluate("localStorage.setItem('jarvis-trace', '1')")
        page.click("#listen")
        expect(page.locator("#call-words")).to_contain_text("Put the phone near you")
        expect(page.locator("#chat .msg.you")).to_have_text("What time is it?", timeout=20000)
        expect(page.locator("#call-words")).to_have_text("Ten past six.")
        keep_trace(page, "by-name")
        assert page.evaluate("getComputedStyle($('call-screen')).backgroundColor") == "rgb(12, 11, 10)", "hardly any light"
        page.keyboard.press("Escape")  # it goes on, and the chat says so
        expect(page.locator("#call-screen")).to_be_hidden()
        expect(page.locator("#call-bar")).to_be_visible()
        assert page.evaluate("call.on") and phone.sticks_out() == []
        page.click("#call-back")
        calls[0].hang_up()
        expect(page.locator("#call-state")).to_have_text("Jarvis can't take a live call now.", timeout=20000)
        expect(page.locator("#call-state")).to_have_text(waits, timeout=20000)
        page.reload()  # the page was closed and opened again
        expect(page.locator("#call-state")).to_have_text(waits, timeout=20000)
        assert page.is_visible("#call-screen") and page.inner_text("#hang-up") == "Stop listening"
        page.click("#hang-up")
        expect(page.locator("#call-screen")).to_be_hidden()
        assert not page.evaluate("call.on") and page.evaluate("localStorage.getItem('jarvis-listen')") is None
        wait_until(page, "!history.state?.over")  # the closed screen's step back in the history is done
        page.reload()
        expect(page.locator("#connection")).to_have_text("Connected")
        assert not page.evaluate("call.on")

    try:
        await use(companion, USUAL, go, args=(*FAKE_MICROPHONE, f"--use-file-for-fake-audio-capture={tmp_path / 'mic.wav'}"))
    finally:
        await all_hung_up(calls, running)
    assert all(offers) and len(offers) == 4


async def test_the_listening_page_fits_the_smallest_phone_and_says_what_is_wrong(companion, app):  # noqa: F811
    def go(phone):
        page = phone.page
        page.click("#menu-button")
        page.click("#drawer-listen")  # nobody takes the call: no engine in this test
        expect(page.locator("#call-state")).to_contain_text("can't take a live call now")
        expect(page.locator("#drawer")).to_be_hidden()
        page.evaluate("callWords('A long answer about the weather. '.repeat(30))")
        assert phone.sticks_out() == []
        assert page.locator("#hang-up").bounding_box()["y"] + 56 < SMALLEST[1]
        assert page.evaluate("call.on && !call.timer"), "it doesn't take turns: that would answer everybody"
        page.evaluate("micGone()")  # a real phone call
        assert not page.evaluate("call.on")
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        expect(page.locator("#call-state")).to_contain_text("can't take a live call now")
        page.goto("about:blank")
        page.goto(f"{phone.url}/?listen=1")  # the home screen's shortcut
        expect(page.locator("#call-state")).to_contain_text("can't take a live call now")
        assert "listen" not in page.url

    await use(companion, SMALLEST, go, args=FAKE_MICROPHONE)


async def test_the_server_passes_on_that_only_the_name_counts(companion):  # noqa: F811
    headers, seen = await paired(companion), []

    async def take(event):
        seen.append(event["by_name"])
        event["answer"] = {"type": "answer", "sdp": "v=0"}

    companion.manager.bus.subscribe("live_call", take)
    for extra in ({"by_name": True}, {}, {"by_name": "yes"}):
        answer = await companion.client.post("/api/call/offer", headers=headers,
                                             data=json.dumps({"type": "offer", "sdp": "v=0", **extra}))
        assert answer.status == 200
    assert seen == [True, False, False]
