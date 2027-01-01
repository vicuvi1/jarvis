"""Jarvis calls the user's phone (plugins/companion/ring.py and web/ring.js): "call me", planned calls,
answering, declining and a call nobody took."""
import asyncio
import json
import sys
import time

import pytest
from playwright.sync_api import expect, sync_playwright

from plugins.companion import call_check, push, ring
from plugins.companion.ring import NO_PHONE, NO_WAY, RINGING_ALREADY, TOO_OFTEN
from tests.desktop_page import chromium
from tests.test_companion import companion, paired  # noqa: F401
from tests.test_first_plugins import jarvis, say  # noqa: F401
from tests.test_phone_app import SUBSCRIPTION, app  # noqa: F401
from tests.test_phone_page import FAKE_MICROPHONE, GALAXY, use, wait_until


@pytest.fixture
def pushed(companion, monkeypatch):  # noqa: F811
    """What goes to the browsers' push service: (note, how long it is kept)."""
    sent = []

    async def send(client, subscription, note, key, keep_secs=push.KEPT_SECS):
        sent.append((note, keep_secs))
        return "sent"

    monkeypatch.setattr(push, "send", send)
    return sent


async def until(true, seconds=5):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "it never happened"
        await asyncio.sleep(0.02)


def chat(companion) -> list[str]:  # noqa: F811
    return [text for (text,) in companion.ctx.store.execute("SELECT text FROM chat WHERE role='jarvis' ORDER BY ts")]


async def test_call_me_says_what_is_missing(companion, jarvis):  # noqa: F811
    assert await say(jarvis, "call me") == NO_PHONE
    await paired(companion)
    assert await say(jarvis, "call me") == NO_WAY, "no page open and no notifications"
    companion.manager.private = True
    assert "Private chat" in (await companion.ringer.ring())[1]


async def test_a_ring_reaches_the_open_page_and_the_notifications_and_answering_ends_it(companion, jarvis, pushed):  # noqa: F811
    headers = await paired(companion)
    device = companion.phones()[0]
    companion.subscribe(device, SUBSCRIPTION)
    page = companion.listen(device)
    assert await say(jarvis, "find my phone") == "I'm calling your phone."
    event = page.get_nowait()
    assert event["type"] == "ring" and event["secs"] == ring.RING_SECS
    await until(lambda: pushed)
    assert pushed[0][0]["ring"] == event["id"] and pushed[0][1] == ring.RING_SECS, "a late notification never rings"
    assert pushed[0][0]["body"] == "Tap to talk."
    assert (await companion.ringer.ring())[1] == RINGING_ALREADY
    late = companion.listen(device)
    assert late.get_nowait()["id"] == event["id"], "a page opened meanwhile rings too"

    wrong = await companion.client.post("/api/ring/answer", json={"id": "other"}, headers=headers)
    assert wrong.status == 410
    assert (await companion.client.post("/api/ring/answer", json={"id": event["id"]})).status == 401
    answered = await companion.client.post("/api/ring/answer", json={"id": event["id"]}, headers=headers)
    assert (await answered.json())["says"] == "Hi, it's Jarvis. What can I do for you?"
    await until(lambda: not companion.ringer.now)
    assert companion.ringer.last.state == "answered"
    kinds = [page.get_nowait()["type"] for _ in range(page.qsize())]
    assert kinds == ["note", "ring_over"], "what Jarvis says also stands in the chat"
    again = await companion.client.post("/api/ring/answer", json={"id": event["id"]}, headers=headers)
    assert "it's Jarvis" in (await again.json())["says"], "the answer got lost on the way: the same phone hears it again"
    assert len(chat(companion)) == 1
    other = await paired(companion)
    assert (await companion.client.post("/api/ring/answer", json={"id": event["id"]}, headers=other)).status == 410
    assert companion.ringer.greeting(device["id"]) and not companion.ringer.greeting(device["id"]), "said once"
    assert (await companion.client.post("/api/ring/answer", json={"id": event["id"]}, headers=headers)).status == 410


async def test_the_android_app_hears_calls_and_notes_while_it_is_closed(companion):  # noqa: F811
    headers = await paired(companion)
    device = companion.phones()[0]
    assert (await companion.client.get("/api/app/events")).status == 401
    stream = await companion.client.get("/api/app/events", headers=headers)

    async def heard() -> dict:
        while not (line := await asyncio.wait_for(stream.content.readline(), 5)).startswith(b"data: "):
            pass
        return json.loads(line[6:])

    await until(lambda: companion.app_lines)
    assert not companion.listeners, "it isn't an open page: an answer there still becomes a note"
    assert (await companion.ringer.ring("Dinner?"))[0]
    rings = await heard()
    assert rings["type"] == "ring" and rings["words"] == "Dinner?" and rings["secs"] == ring.RING_SECS
    companion.ringer.decline(rings["id"])
    assert await heard() == {"type": "ring_over", "id": rings["id"], "state": "declined"}
    page = companion.listen(device)
    assert await companion.notify("The timer is over.") == 0, "the open page shows it"
    assert await companion.notify("A test.", always=True) == 1
    assert (await heard())["body"] == "A test."
    assert page.empty() and (await companion.panel())["phones"][0]["push"]
    companion.forget_phone(device["id"])
    assert await heard() == {"type": "bye"}


async def test_declining_needs_only_the_rings_own_id_and_a_missed_one_becomes_a_note(companion, pushed, monkeypatch):  # noqa: F811
    await paired(companion)
    device = companion.phones()[0]
    companion.subscribe(device, SUBSCRIPTION)
    assert (await companion.ringer.ring("The laundry is done."))[0]
    no = await companion.client.post("/api/ring/decline", json={"id": "guess"})
    assert no.status == 200 and companion.ringer.now, "a wrong id does nothing"
    await companion.client.post("/api/ring/decline", json={"id": companion.ringer.now.id})
    await until(lambda: not companion.ringer.now)
    assert companion.ringer.last.state == "declined" and chat(companion) == []
    await until(lambda: len(pushed) == 2)
    assert pushed[1][0]["over"] == companion.ringer.last.id, "another phone's notification stops ringing"
    assert all("laundry" not in note["body"] for note, _ in pushed), "a locked phone never shows why Jarvis calls"
    pushed.clear()

    monkeypatch.setattr(ring, "RING_SECS", 0.1)
    await companion.ringer.ring("The laundry is done.")
    await until(lambda: chat(companion))
    assert chat(companion) == ["I called you. The laundry is done."]
    await until(lambda: len(pushed) == 2)
    assert pushed[-1][0]["tag"] == "ring", "it takes the place of the ringing notification"


async def test_a_planned_call_rings_when_its_time_has_come(companion, jarvis, pushed, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ring, "SETTLE_SECS", 0)
    await paired(companion)
    companion.subscribe(companion.phones()[0], SUBSCRIPTION)
    assert await say(jarvis, "call me in ten minutes") == "I'll call your phone in 10 minutes."
    assert await say(jarvis, "call me back in an hour and a half") == \
        f"I'll call your phone at {time.strftime('%H:%M', time.localtime(time.time() + 5400))}."
    await companion.ringer.run_due()
    assert not companion.ringer.now and len(companion.ringer.planned()) == 2
    monkeypatch.setattr(ring.time, "time", lambda now=time.time: now() + 601)
    companion.manager.private = True
    await companion.ringer.run_due()
    assert not companion.ringer.now and len(companion.ringer.planned()) == 2, "it waits until private chat is over"
    companion.manager.private = False
    await companion.ringer.run_due()
    assert companion.ringer.now and len(companion.ringer.planned()) == 1
    assert await say(jarvis, "don't call me") == "Okay, I won't call."
    await until(lambda: not companion.ringer.now)
    assert await say(jarvis, "don't call me") == "Okay, I won't call."
    assert companion.ringer.planned() == []
    assert await say(jarvis, "don't call me") == "I wasn't going to call you."


async def test_a_call_the_pc_slept_through_is_told_instead(companion, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ring, "SETTLE_SECS", 0)
    await paired(companion)
    companion.ringer.plan(time.time() - 3600, "Time for the pills.")
    await companion.ringer.run_due()
    assert not companion.ringer.now and "Time for the pills." in chat(companion)[0] and "asleep" in chat(companion)[0]


async def test_after_a_sleep_a_planned_call_waits_until_the_phones_are_back(companion, pushed, monkeypatch):  # noqa: F811
    await paired(companion)
    companion.subscribe(companion.phones()[0], SUBSCRIPTION)
    clock = [1_800_000_000.0]
    monkeypatch.setattr(ring.time, "time", lambda: clock[0])
    await companion.ringer.run_due()
    companion.ringer.plan(clock[0] + 300, "Pills.")
    clock[0] += 420  # the PC slept meanwhile
    await companion.ringer.run_due()
    assert not companion.ringer.now and companion.ringer.planned()
    for _ in range(ring.SETTLE_SECS // 5):
        clock[0] += 5
        await companion.ringer.run_due()
    assert companion.ringer.now and not companion.ringer.planned()
    companion.ringer.now.end("declined")
    await until(lambda: not companion.ringer.now)
    companion.ringer.plan(clock[0] + 4, "Dinner.")
    clock[0] += 5
    await companion.ringer.run_due()
    assert companion.ringer.now, "without a sleep it rings at once"


async def test_a_call_that_finds_the_user_talking_becomes_a_note(companion, pushed):  # noqa: F811
    await paired(companion)
    companion.subscribe(companion.phones()[0], SUBSCRIPTION)
    await companion.ringer.ring("The laundry is done.")
    await companion.client.post("/api/ring/decline", json={"id": companion.ringer.now.id, "busy": True})
    await until(lambda: chat(companion))
    assert companion.ringer.last.state == "missed" and chat(companion) == ["I called you. The laundry is done."]


async def test_cancel_the_call_is_only_taken_when_a_call_to_the_phone_is_meant(companion, jarvis):  # noqa: F811
    await paired(companion)
    assert await say(jarvis, "cancel the call") is None, "Claude hears it: a call to the dentist may be on"
    companion.ringer.plan(time.time() + 900, "")
    assert await say(jarvis, "cancel the call") == "Okay, I won't call."


async def test_an_app_that_was_out_of_reach_gets_the_notes_it_missed(companion):  # noqa: F811
    headers = await paired(companion)
    device = companion.phones()[0]

    async def heard(since: str) -> list[dict]:
        """What the app gets at once when it connects."""
        stream = await companion.client.get(f"/api/app/events{since}", headers=headers)
        events = []
        while True:
            try:
                line = await asyncio.wait_for(stream.content.readline(), 0.3)
            except TimeoutError:
                stream.close()
                await until(lambda: not companion.app_lines)
                return events
            if line.startswith(b"data: "):
                events.append(json.loads(line[6:]))

    [start] = await heard("?since=0")
    assert start["type"] == "seen", "an app that starts now isn't told what is long over"
    await companion.notify("The timer is over.")
    await companion.tell_phones("I called you. Pills.", tag="ring")
    *missed, seen = await heard(f"?since={start['id']}")
    assert [note["body"] for note in missed] == ["The timer is over.", "I called you. Pills."]
    assert seen["id"] >= missed[-1]["id"] > missed[0]["id"] > start["id"]
    assert [event["type"] for event in await heard(f"?since={seen['id']}")] == ["seen"], "each note once"
    assert await heard("") == [], "an app from before the numbers would show them again and again"
    companion.manager.private = True
    await companion.notify("Something private.")
    companion.manager.private = False
    assert [event["type"] for event in await heard(f"?since={seen['id']}")] == ["seen"]
    companion.forget_phone(device["id"])
    assert not companion.app_notes


async def test_claude_can_call_now_or_later_but_not_all_evening(companion, pushed):  # noqa: F811
    await paired(companion)
    companion.subscribe(companion.phones()[0], SUBSCRIPTION)
    run = companion.manager.run_tool
    later = await run("companion__call_me", {"message": "Pills.", "at": time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() + 7200))})
    assert not later.is_error and "I'll call your phone at" in later.content
    assert companion.ringer.planned()[0][2] == "Pills."
    assert (await run("companion__call_me", {"at": "tomorrow"})).is_error
    assert (await run("companion__call_me", {"in_minutes": 60 * 24 * 30})).is_error
    assert (await run("companion__call_me", {"cancel": True})).content == "Dropped 1 planned call."
    for _ in range(ring.MOST_BY_ITSELF):
        assert (await run("companion__call_me", {"message": "Hello."})).content == "I'm calling your phone."
        companion.ringer.now.end("declined")
        await until(lambda: not companion.ringer.now)
    assert (await run("companion__call_me", {"message": "Hello again."})).content == TOO_OFTEN
    assert chat(companion) == ["Hello again."]


async def test_checking_the_calls_tries_each_part(companion, monkeypatch):  # noqa: F811
    assert [one["ok"] for one in await companion.check_calls()] == [False], "the page isn't served yet"
    headers = await paired(companion)
    monkeypatch.setattr(companion, "runner", object())
    monkeypatch.setattr(companion, "answers", lambda: asyncio.sleep(0, True))
    monkeypatch.setattr(call_check, "blocked", lambda: ["Jarvis.exe"])
    pings = {"127.0.0.1": "pong from galaxy (100.2.3.4) via DERP(fra) in 30ms"}
    monkeypatch.setattr(call_check.connect, "tailscale", lambda *args, timeout: pings.get(args[-1]))
    found = await companion.check_calls()
    assert found[1]["fix"] == "unblock" and "asks you" in found[1]["text"]
    assert not found[2]["ok"] and "notifications are off" in found[2]["text"]
    companion.subscribe(companion.phones()[0], SUBSCRIPTION)
    await companion.client.get("/api/state", headers=headers)
    monkeypatch.setattr(call_check, "blocked", list)
    companion.last_way = "relay"
    found = await companion.check_calls()
    assert [one["ok"] for one in found] == [True] * 4 and "relay" in found[2]["text"] and "own connection" in found[3]["text"]
    pings.clear()
    assert (await companion.check_calls())[2]["ok"] is None


def test_the_firewall_lets_in_only_the_users_own_devices(monkeypatch):
    monkeypatch.setattr(call_check, "program", lambda: r"C:\Users\O'Neil\Jarvis.exe")
    command = call_check.unblock_command()
    assert command.count('program="' + call_check.program() + '"') == 2 and "remoteip=100.64.0.0/10" in command
    assert "O''Neil" in call_check.BLOCK_RULES.format(program=call_check.program().replace("'", "''"))
    if sys.platform != "win32":
        assert call_check.blocked() is None and call_check.unblock() is False


async def test_telegram_and_ntfy_ring_too(companion, jarvis, monkeypatch):  # noqa: F811
    await paired(companion)
    manager, buttons, urgent = companion.manager, [], []
    telegram, ntfy = (manager.plugins[name].plugin for name in ("telegram", "phone"))

    async def call(method, body):
        buttons.append(body["reply_markup"]["inline_keyboard"][0][0])

    async def push_ntfy(text, headers=None):
        urgent.append((text, headers["Priority"]))

    monkeypatch.setattr(telegram, "token", lambda: "t")
    monkeypatch.setattr(telegram, "owner", lambda: 5)
    monkeypatch.setattr(telegram, "call", call)
    monkeypatch.setattr(ntfy, "topic", lambda: "secret-topic")
    monkeypatch.setattr(ntfy, "push", push_ntfy)
    assert (await companion.ringer.ring("Your exam results are here."))[0], "no page and no notifications, but these"
    await until(lambda: buttons and urgent)
    assert buttons[0]["text"] == "Answer" and buttons[0]["url"].endswith(f"&ring={companion.ringer.now.id}")
    assert urgent[0][1] == "urgent" and "exam" not in urgent[0][0], "a topic isn't secret enough for the reason"
    companion.ringer.now.end("declined")


async def test_the_page_rings_and_its_call_begins_with_jarvis(companion, app, monkeypatch):  # noqa: F811
    """On the user's phone size, without a live line: Jarvis's first words are then read out by the page."""
    said, loop = [], asyncio.get_running_loop()

    async def speak(text, device):
        said.append(text)
        return {"audio": b"", "voice": "text", "language": "en"}

    monkeypatch.setattr(companion, "say", speak)

    def rings(words=""):
        return asyncio.run_coroutine_threadsafe(companion.ringer.ring(words), loop).result(5)

    def go(phone):
        page = phone.page
        assert rings("Your laundry is done.")[0]
        expect(page.locator("#ring-screen")).to_be_visible()
        expect(page.locator("#ring-words")).to_have_text("Your laundry is done.")
        assert phone.sticks_out() == []
        for size in ((320, 568), (780, 360), GALAXY):
            page.set_viewport_size({"width": size[0], "height": size[1]})
            assert page.evaluate("""() => ['ring-answer', 'ring-decline'].every((id) => {
                const box = document.getElementById(id).getBoundingClientRect();
                return box.top >= 0 && box.bottom <= innerHeight && box.left >= 0 && box.right <= innerWidth;
            })"""), f"both answers are on the screen at {size}"
        page.click("#ring-decline")
        expect(page.locator("#ring-screen")).to_be_hidden()
        page.wait_for_timeout(200)
        assert companion.ringer.last.state == "declined"

        assert rings("Your laundry is done.")[0]
        page.click("#ring-answer")
        expect(page.locator("#call-screen")).to_be_visible()
        expect(page.locator("#ring-screen")).to_be_hidden()
        expect(page.locator("#call-path")).to_have_text("Taking turns", timeout=10000)
        expect(page.locator("#call-words")).to_have_text("Hi, it's Jarvis. Your laundry is done.")
        expect(page.locator("#chat .msg.jarvis").last).to_contain_text("Your laundry is done.")
        wait_until(page, "call.state === 'listening'")
        assert said == ["Hi, it's Jarvis. Your laundry is done."]
        assert rings()[0], "ringing while you talk is only a line on the screen"
        expect(page.locator("#toast")).to_contain_text("Jarvis wants to talk to you")
        expect(page.locator("#ring-screen")).to_be_hidden()
        expect(page.locator("#chat .msg.jarvis").last).to_contain_text("I called you.")
        page.click("#hang-up")
        expect(page.locator("#call-screen")).to_be_hidden()

    await use(companion, GALAXY, go, args=FAKE_MICROPHONE)


async def test_answering_goes_on_when_the_network_was_away_for_a_moment(companion, app):  # noqa: F811
    loop = asyncio.get_running_loop()

    def go(phone):
        page, lost = phone.page, []

        def once(route):
            if len(lost) == 2:
                return route.continue_()
            lost.append(route)
            return route.abort()

        page.route("**/api/ring/answer", once)
        page.evaluate("void (AudioContext.prototype.resume = () => new Promise(() => {}))")  # a browser that waits for a touch
        asyncio.run_coroutine_threadsafe(companion.ringer.ring("Dinner?"), loop).result(5)
        page.click("#ring-answer")
        expect(page.locator("#call-words")).to_have_text("Hi, it's Jarvis. Dinner?", timeout=10000)
        assert len(lost) == 2 and companion.ringer.last.state == "answered"
        page.click("#hang-up")

    await use(companion, GALAXY, go, args=FAKE_MICROPHONE)


SERVICE_WORKER = """() => {
  window.shown = [];
  window.pages = [];
  const live = () => shown.filter((one) => !one.closed);
  window.registration = {
    async showNotification(title, more) {
      for (const one of live()) if (one.tag && one.tag === more.tag) one.closed = true;
      shown.push({ title, ...more, close() { this.closed = true; } });
    },
    getNotifications: async ({ tag }) => live().filter((one) => one.tag === tag),
  };
  window.clients = { matchAll: async () => pages };
  const wait = window.setTimeout.bind(window);
  window.setTimeout = (run, ms) => wait(run, ms / 50);
}"""


def test_a_notification_rings_until_the_call_is_over_and_never_over_the_note_that_follows():
    """web/sw.js, with a stand-in for the phone's notifications. Its five seconds are a tenth of one here."""
    with sync_playwright() as playwright:
        browser = chromium(playwright)
        page = browser.new_page()
        page.evaluate(SERVICE_WORKER)
        page.add_script_tag(path="plugins/companion/web/sw.js")
        note = "{ title: 'Jarvis is calling', body: 'Tap to talk.', ring: 'r1', secs: 45 }"
        page.evaluate(f"void ringOut({note})")
        page.wait_for_function("shown.length >= 3")  # it sounds again and again
        page.evaluate("ringOver({ title: 'Jarvis', body: 'You answered on another device.', over: 'other' })")
        assert page.evaluate("shown.at(-1).data.ring") == "r1", "another call's end is nothing to this one"
        page.evaluate("ringOver({ title: 'Jarvis', body: 'You answered on another device.', over: 'r1' })")
        count = page.evaluate("shown.length")
        page.wait_for_timeout(400)
        assert page.evaluate("shown.length") == count and page.evaluate("shown.at(-1).silent")
        page.evaluate("ringOver({ title: 'Jarvis', body: 'The call is over.', over: 'r1' })")
        assert page.evaluate("shown.length") == count, "said once, and never to a phone where it was wiped away"

        page.evaluate(f"void ringOut({note})")
        page.wait_for_function(f"shown.length > {count}")
        page.evaluate("registration.showNotification('Jarvis', { body: 'I called you.', tag: 'ring' })")  # nobody took it
        count = page.evaluate("shown.length")
        page.wait_for_timeout(400)
        assert page.evaluate("shown.length") == count and page.evaluate("shown.at(-1).body") == "I called you."
        browser.close()


async def test_answer_in_a_notification_takes_the_call_when_the_page_opens(companion, app):  # noqa: F811
    loop = asyncio.get_running_loop()

    def go(phone):
        page = phone.page
        asyncio.run_coroutine_threadsafe(companion.ringer.ring("Dinner?"), loop).result(5)
        page.goto(f"{phone.url}/?call=1&ring={companion.ringer.now.id}")
        expect(page.locator("#call-screen")).to_be_visible()
        expect(page.locator("#call-words")).to_have_text("Hi, it's Jarvis. Dinner?")
        assert companion.ringer.last.state == "answered" and page.url.endswith("/")
        page.click("#hang-up")
        page.goto(f"{phone.url}/?call=1&ring=long-over")
        expect(page.locator("#toast")).to_have_text("It stopped ringing.")
        expect(page.locator("#call-screen")).to_be_hidden()

    await use(companion, GALAXY, go, args=FAKE_MICROPHONE)
