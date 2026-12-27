"""Round 3, brief 09: feedback on an answer, from the phone. The real phone app server and the real Growth
plugin, two fabricated phones. The reference binds a tag to one completed answer of one phone; which phone,
which way and which build are the PC's to say."""
import asyncio
import time

import pytest
from playwright.sync_api import expect

from plugins.companion import feedback
from tests.test_companion import companion, paired  # noqa: F401
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_phone_app import app  # noqa: F401
from tests.test_phone_page import USUAL, use


@pytest.fixture
async def phones(companion):  # noqa: F811
    """Two paired phones, Growth collecting, and a way to ask and be answered."""
    growth = companion.manager.plugins["growth"].plugin.watcher
    growth.page("feedback", True)
    companion.growth, companion.db = growth, growth.ctx.main_db
    companion.a, companion.b = await paired(companion, "1111"), await paired(companion, "2222")

    async def answered(headers, text="What time is it?", kept=1):
        asked = await (await companion.client.post("/api/ask", json={"text": text}, headers=headers)).json()
        companion.db.execute("INSERT INTO turns (ts, how, text, reply, text_kept) VALUES (?, 'phone', ?, 'Noon.', ?)",
                             (time.time(), text, kept))
        await companion.manager.bus.publish("reply", {"text": "Noon.", "request_id": asked["request_id"], "channel": "phone"})
        return asked["request_id"]

    async def post(path, headers, **body):
        answer = await companion.client.post(path, json=body, headers=headers)
        return answer.status, await answer.json()

    companion.answered, companion.post = answered, post
    return companion


def rows(phone, table="feedback"):
    return phone.growth.ctx.store.execute(f"SELECT * FROM {table}").fetchall()


async def test_a_tag_is_kept_once_undone_alone_and_only_for_the_phone_that_asked(phones):
    request_id = await phones.answered(phones.a)
    status, opened = await phones.post("/api/feedback/open", phones.a, request_id=request_id)
    assert status == 200 and opened["given"] == [] and len(opened["ref"]) >= 20
    assert (await phones.post("/api/feedback", phones.a, ref=opened["ref"], tag="too_slow")) == (200, {"given": ["too_slow"]})
    assert (await phones.post("/api/feedback", phones.a, ref=opened["ref"], tag="too_slow"))[1] == {"given": ["too_slow"]}
    assert len(rows(phones)) == 1, "a tap sent twice (the phone tried again) is one tag"
    assert (await phones.post("/api/feedback", phones.a, ref=opened["ref"], tag="misheard"))[1]["given"] == ["too_slow", "misheard"]
    assert (await phones.post("/api/feedback", phones.a, ref=opened["ref"], tag="too_slow", undo=True))[1] == {"given": ["misheard"]}

    answer, tag, _, _ = rows(phones)[0]
    assert tag == "misheard" and request_id not in answer and "time" not in str(rows(phones) + rows(phones, "answers"))
    (_, _, _, source, build, turn), = rows(phones, "answers")
    assert source == "phone_chat" and build and turn, "the way and the build are the PC's, never the phone's"

    assert (await phones.post("/api/feedback", phones.b, ref=opened["ref"], tag="cut_off"))[0] == 410, "B can't use A's reference"
    assert "off" in (await phones.post("/api/feedback/open", phones.b, request_id=request_id))[1], "nor ask for one"
    for bad in ({"ref": opened["ref"], "tag": "approve"}, {"ref": opened["ref"]}, {"ref": ["x"], "tag": "too_slow"},
                {"ref": "made-up-reference", "tag": "too_slow"}, {"tag": "too_slow", "device": 2, "source": "phone_live"}):
        assert (await phones.post("/api/feedback", phones.a, **bad))[0] in (400, 410)
    assert (await phones.client.post("/api/feedback", json={"ref": opened["ref"], "tag": "too_slow"})).status == 401
    assert [row[1] for row in rows(phones)] == ["misheard"]


async def test_a_reference_grows_old_and_too_many_taps_are_stopped(phones, monkeypatch):
    request_id = await phones.answered(phones.a)
    ref = (await phones.post("/api/feedback/open", phones.a, request_id=request_id))[1]["ref"]
    monkeypatch.setattr(feedback, "REF_SECS", -1)
    assert (await phones.post("/api/feedback", phones.a, ref=ref, tag="cut_off"))[0] == 410
    monkeypatch.setattr(feedback, "REF_SECS", 1800)
    ref = (await phones.post("/api/feedback/open", phones.a, request_id=request_id))[1]["ref"]
    statuses = [(await phones.post("/api/feedback", phones.a, ref=ref, tag="cut_off"))[0] for _ in range(12)]
    assert statuses.count(200) <= feedback.PER_MINUTE and statuses[-1] == 429
    assert (await phones.post("/api/feedback", phones.b, ref="x", tag="cut_off"))[0] == 410, "the other phone is not held up"
    assert len(rows(phones)) == 1


async def test_off_private_no_history_and_an_unpaired_phone(phones):
    request_id = await phones.answered(phones.a)
    ref = (await phones.post("/api/feedback/open", phones.a, request_id=request_id))[1]["ref"]
    assert (await phones.post("/api/feedback", phones.a, ref=ref, tag="wrong_voice"))[0] == 200

    hidden = await phones.answered(phones.b, "Another question entirely", kept=0)  # the talk log keeps no words
    assert "talk log" in (await phones.post("/api/feedback/open", phones.b, request_id=hidden))[1]["off"]
    never = (await (await phones.client.post("/api/ask", json={"text": "Still thinking"}, headers=phones.b)).json())["request_id"]
    assert "off" in (await phones.post("/api/feedback/open", phones.b, request_id=never))[1], "no answer yet: nothing to tag"

    phones.manager.private = True  # private chat begins while the phone still shows the row
    assert (await phones.post("/api/feedback", phones.a, ref=ref, tag="cut_off"))[0] == 403
    assert "Private" in (await phones.post("/api/feedback/open", phones.a, request_id=request_id))[1]["off"]
    phones.manager.private = False

    phones.growth.page("toggle", False)  # Growth off at the PC
    assert (await phones.post("/api/feedback", phones.a, ref=ref, tag="cut_off"))[0] == 409
    phones.growth.page("toggle", True)
    phones.growth.page("feedback", False)  # collection off again: what was kept is forgotten
    assert rows(phones) == [] and rows(phones, "answers") == []
    assert "Growth room" in (await phones.post("/api/feedback/open", phones.a, request_id=request_id))[1]["off"]
    phones.growth.page("feedback", True)

    again = await phones.answered(phones.a, "And one more question")
    ref = (await phones.post("/api/feedback/open", phones.a, request_id=again))[1]["ref"]
    assert (await phones.post("/api/feedback", phones.a, ref=ref, tag="too_slow"))[0] == 200
    device = phones.devices.find(phones.a["Authorization"].split()[1])["id"]
    phones.forget_phone(device)  # unpaired at the PC
    for _ in range(20):
        if not rows(phones):
            break
        await asyncio.sleep(0.01)
    assert rows(phones) == [] and rows(phones, "answers") == [], "its tags go with it"
    assert (await phones.client.post("/api/feedback", json={"ref": ref, "tag": "too_slow"}, headers=phones.a)).status == 401


async def test_without_growth_the_phone_is_told_and_nothing_breaks(phones):
    request_id = await phones.answered(phones.a)
    phones.manager.plugins["growth"].plugin.unsubscribe()  # as if the Growth plugin were switched off
    assert "Growth" in (await phones.post("/api/feedback/open", phones.a, request_id=request_id))[1]["off"]
    answer = await phones.client.post("/api/ask", json={"text": "Still works"}, headers=phones.a)
    assert answer.status == 200


async def test_the_row_under_an_answer_on_the_phone(phones, app):  # noqa: F811
    """The page in Chromium: four choices under the answer, "Noted" with Undo, and why not when it is off."""
    async def answer(event):
        phones.db.execute("INSERT INTO turns (ts, how, text, reply) VALUES (?, 'phone', ?, 'Noon.')", (time.time(), event["text"]))
        await phones.manager.bus.publish("reply", {"request_id": event["request_id"], "channel": "phone", "text": "Noon."})

    stop = phones.ctx.bus.subscribe("ask", answer, background=True)

    def go(phone):
        page = phone.page
        page.fill("#ask", "What time is it?")
        page.keyboard.press("Enter")
        more = page.locator("#chat .acts .more").last
        expect(more).to_be_visible()
        more.click()
        row = page.locator("#chat .feedback")
        expect(row.locator("button[aria-pressed]")).to_have_text(["Too slow", "Misheard me", "Wrong voice", "Answer was cut off"])
        assert page.locator("dialog[open]").count() == 0, "a row, never a window"
        row.get_by_role("button", name="Too slow", exact=True).click()
        expect(row.locator("[role=status]")).to_contain_text("Noted: Too slow.")
        expect(row.get_by_role("button", name="Too slow", exact=True)).to_have_attribute("aria-pressed", "true")
        assert phone.sticks_out() == []
        row.get_by_role("button", name="Undo", exact=True).click()
        expect(row.get_by_role("button", name="Too slow", exact=True)).to_have_attribute("aria-pressed", "false")
        expect(row.locator("[role=status]")).to_have_count(0)
        more.click()
        expect(row).to_have_count(0)
        page.evaluate("stream.abort(); stream = null")  # no connection: the tag is not kept for later
        more.click()
        page.route("**/api/feedback", lambda route: route.abort())
        row.get_by_role("button", name="Misheard me", exact=True).click()
        expect(page.locator("#toast")).to_contain_text("can't reach")
        expect(row.get_by_role("button", name="Misheard me", exact=True)).to_have_attribute("aria-pressed", "false")
        page.unroute("**/api/feedback")

    try:
        await use(phones, USUAL, go)
    finally:
        stop()
    assert rows(phones) == []
    phones.growth.page("feedback", False)

    def off(phone):
        page = phone.page
        page.fill("#ask", "And now?")
        page.keyboard.press("Enter")
        page.locator("#chat .acts .more").last.click()
        expect(page.locator("#chat .feedback small")).to_contain_text("Switch it on in the Growth room")
        assert page.locator("#chat .feedback button").count() == 0

    stop = phones.ctx.bus.subscribe("ask", answer, background=True)
    try:
        await use(phones, USUAL, off)
    finally:
        stop()
