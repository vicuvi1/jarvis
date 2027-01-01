"""Watching Jarvis work (2027-01-01): Claude's long answers come as a stream, the window shows the page that is being
written, each step says what it did in plain words, and a finished file is a card to open."""
import asyncio
import json
from itertools import pairwise
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from playwright.sync_api import sync_playwright

from core import llm
from core.writing import TAIL_CHARS, Writing, what_is_written
from tests.desktop_page import chromium, initial_state, open_page, send
from tests.test_first_plugins import PretendStream, claude_says, jarvis, tasks_with, text, tool_call  # noqa: F401

LINES = "# Weekend\\n\\nLeave on Friday at 18:10, arrive at 20:50.\\n\\n**Saturday**: the cable car, the walls and the White Tower."


def written(tool, args, size=20):
    """The events of one tool call, its arguments in pieces as Claude sends them."""
    yield SimpleNamespace(type="content_block_start", content_block=SimpleNamespace(type="tool_use", name=tool))
    for at in range(0, len(args), size):
        yield SimpleNamespace(type="content_block_delta", delta=SimpleNamespace(partial_json=args[at:at + size]))
    yield SimpleNamespace(type="content_block_stop")


def follow(events, monkeypatch, **options):
    monkeypatch.setattr("core.writing.SHOWN_EVERY", 0)
    shown = []
    writing = Writing(shown.append, **options)
    for event in events:
        writing.on_event(event)
    return shown


def test_a_document_is_seen_while_it_is_written(monkeypatch):
    args = '{"title": "Weekend in Brașov", "content": "' + LINES + '"}'
    shown = follow(written("documents__make_word", args), monkeypatch)
    assert shown[-1] is None, "the page goes when the writing is over"
    assert all(new["text"].startswith(old["text"]) for old, new in pairwise(shown[:-1]))
    last = shown[-2]
    assert (last["title"], last["name"]) == ("Make a Word document", "Weekend in Brașov")
    assert last["text"].startswith("# Weekend\n") and last["words"] > 15


def test_what_is_never_shown(monkeypatch):
    long = json.dumps({"text": "secret words " * 20})
    assert follow(written("computer__type", long), monkeypatch) == [] == follow(written("hidden_browser__type", long), monkeypatch)
    assert follow(written("timers__set_timer", '{"seconds": 420, "label": "eggs"}'), monkeypatch) == [], "over before anybody reads it"
    said = [SimpleNamespace(type="content_block_start", content_block=SimpleNamespace(type="text")),
            SimpleNamespace(type="content_block_delta", delta=SimpleNamespace(text="The plan is ready. " * 9)),
            SimpleNamespace(type="content_block_stop")]
    assert follow(said, monkeypatch) == [], "the answer of a conversation is in the chat already"
    assert [one and one["title"] for one in follow(said, monkeypatch, answers=True)] == ["Write the answer", None]
    assert follow([SimpleNamespace(type="content_block_start")], monkeypatch) == [], "a strange event costs no answer"


def test_tables_and_long_texts():
    name, words = what_is_written({"name": "Budget", "sheets": [{"name": "May", "rows": [["Rent", 400], ["Food", 210]]}]})
    assert name == "Budget" and "Rent  400\nFood  210" in words
    shown = []
    Writing(shown.append).on_event(SimpleNamespace(type="content_block_start", content_block=SimpleNamespace(type="tool_use", name="notes__add_note")))
    writing = Writing(shown.append)
    writing.tool = "notes__add_note"
    writing.on_event(SimpleNamespace(type="content_block_delta", delta=SimpleNamespace(partial_json=json.dumps({"text": "word " * 900}))))
    assert len(shown[0]["text"]) == TAIL_CHARS and shown[0]["chars"] == 4500


async def test_a_job_streams_and_tells_only_the_window(jarvis, monkeypatch):  # noqa: F811
    monkeypatch.setattr("core.writing.SHOWN_EVERY", 0)
    plugin, _ = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("notes__add_note", {"text": "milk"}), stop_reason="tool_use"), claude_says(text("Done, it is in your notes."))])
    monkeypatch.setattr(PretendStream, "events", list(written("notes__add_note", json.dumps({"text": "milk and bread " * 9}))))
    drafts = []

    async def draft(event):
        drafts.append(event)
    jarvis.manager.bus.subscribe("draft", draft)
    await plugin.start({"goal": "Write down what to buy"})
    await plugin.latest.running
    await asyncio.sleep(0)
    assert plugin.newest()["status"] == "done"
    assert drafts[0]["job"] == plugin.latest.task_id and drafts[0]["draft"]["title"] == "Write a note" and drafts[-1]["draft"] is None


def broken(error):
    class Breaks(PretendStream):
        async def __aiter__(self):
            raise error
            yield

    def stream(**request):
        return Breaks(asyncio.sleep(0))
    return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(stream=stream)))


ANSWER = httpx2.Response(200, request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))


@pytest.mark.parametrize("error", [
    anthropic.APIStatusError("busy", response=ANSWER, body={"error": {"type": "overloaded_error"}}),
    anthropic.OverloadedError("busy", response=httpx2.Response(529, request=ANSWER.request), body=None),
    httpx2.RemoteProtocolError("the connection broke")])
async def test_a_busy_service_or_a_broken_connection_is_tried_again(error):
    with pytest.raises(llm.LLMUnavailable):
        await llm.complete([], system="", model="claude-haiku-5-5", max_tokens=9, client=broken(error), on_event=lambda event: None)


async def test_an_answer_that_broke_off_is_still_on_the_bill():
    logged = []
    client = broken(httpx2.RemoteProtocolError("the connection broke"))
    begun = SimpleNamespace(model="claude-opus-5-6", content=[SimpleNamespace(text="x" * 4000)], usage=SimpleNamespace(
        input_tokens=30_000, output_tokens=1, cache_read_input_tokens=None, cache_creation_input_tokens=500))
    whole = client.beta.messages.stream

    def stream(**request):
        made = whole(**request)
        made.current_message_snapshot = begun
        return made

    client.beta.messages.stream = stream
    with pytest.raises(llm.LLMUnavailable):
        await llm.complete([], system="", model="claude-opus-5-6", max_tokens=9, client=client, on_event=lambda event: None,
                           log_usage=lambda *counts: logged.append(counts))
    assert logged == [("claude-opus-5-6", 30_000, 1000, 0, 500)]


async def test_a_refused_request_is_no_busy_service():
    error = anthropic.BadRequestError("wrong", response=httpx2.Response(400, request=ANSWER.request), body=None)
    with pytest.raises(llm.LLMError) as raised:
        await llm.complete([], system="", model="claude-haiku-5-5", max_tokens=9, client=broken(error), on_event=lambda event: None)
    assert not isinstance(raised.value, llm.LLMUnavailable)


async def test_the_voice_tells_the_window_what_it_writes(monkeypatch):
    from voice.speech import CountingLLM
    monkeypatch.setattr("core.writing.SHOWN_EVERY", 0)
    shown = []
    events = list(written("documents__make_pdf", '{"title": "Plan", "content": "' + LINES + '"}'))
    service = SimpleNamespace(on_writing=shown.append)

    async def answer():
        for event in events:
            yield event
    assert [event async for event in CountingLLM.watched(service, answer())] == events
    assert shown[0]["title"] == "Make a PDF" and shown[-1] is None

    shown.clear()
    watched = CountingLLM.watched(service, answer())
    for _ in range(6):
        await anext(watched)
    await watched.aclose()  # the user talks
    assert shown[-1] is None


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        running = chromium(playwright)
        yield running
        running.close()


STEPS = [
    {"id": "1", "title": "Search the web", "tool": "web__search", "detail": "quiet trips", "status": "ok", "secs": 1.2, "sources": [
        {"title": f"Page {n}", "url": f"https://www.site{n}.ro/a"} for n in range(6)]},
    {"id": "2", "title": "Read a file", "tool": "files__read", "detail": "C:\\Users\\a\\Budget 2026.xlsx", "status": "ok", "secs": 0.4},
    {"id": "3", "title": "Make a Word document", "tool": "documents__make_word", "detail": "Weekend, # Weekend Leave at 18:10", "status": "running", "secs": None}]


def work(steps, status="working"):
    return {"type": "work", "work": {"id": 7, "kind": "now", "goal": "Plan it", "status": status, "steps": steps, "result": "", "secs": 14, "counts": {}, "plan": []}}


def draft(words, job="now"):
    return {"type": "draft", "job": job, "draft": {"tool": "documents__make_word", "title": "Make a Word document", "name": "Weekend", "text": words, "chars": len(words), "words": len(words.split())}}


@pytest.fixture
def page(browser):
    page, errors = open_page(browser, reduced=True, state=initial_state(settings={"layout": {"scene": "ink"}}))
    send(page, {"type": "user", "text": "Plan it", "mic": False}, {"type": "status", "value": "thinking"})
    yield page
    assert errors == []
    page.context.close()


def test_the_page_being_written_and_the_finished_file(page):
    send(page, work(STEPS[:2]), draft("# Weekend\n- **Leave** on Friday at 18:10"))
    assert page.inner_text(".draft-head b") == "Making a Word document" and page.inner_text(".draft-head small") == "8 words"
    assert page.locator(".draft-paper p").all_inner_texts() == ["Weekend", "• Leave on Friday at 18:10"]
    assert not page.is_visible(".next-step"), "the page says what is next"
    send(page, {"type": "draft", "job": "now", "draft": None}, work(STEPS), {"type": "made_file", "file": {"id": "ab", "name": "Weekend.docx", "made": 1}})
    assert page.locator(".draft-page").count() == 0
    assert page.inner_text(".made-card").split("\n")[:3] == ["W", "Weekend.docx", "Word document"]
    page.click(".made-card")
    assert ["open_made_file", "ab"] in page.evaluate("window.calls")

    send(page, work([*STEPS[:2], STEPS[2] | {"status": "ok", "secs": 2}], "done"), {"type": "assistant", "text": "It's done."}, {"type": "assistant_end"})
    assert page.inner_text(".work-fold > summary") == "3 steps in 14 s" and not page.is_visible(".work-fold .step")
    below = page.evaluate("[...document.querySelectorAll('.work-card, .made-card, .message.jarvis')].map((one) => one.classList[0])")
    assert below == ["work-card", "made-card", "message"]


def test_steps_say_what_they_did(page):
    send(page, work(STEPS))
    assert page.locator(".step .step-head b").all_inner_texts() == [
        "Searched the web\nquiet trips", "Read a file\nBudget 2026.xlsx", "Making a Word document\nWeekend"]
    chips = page.locator(".step-source:visible b")
    assert chips.all_inner_texts() == ["site0.ro", "site1.ro", "site2.ro", "site3.ro"]
    page.click(".step-more")
    assert chips.count() == 6
    chips.nth(5).click()
    assert ["open_link", "https://www.site5.ro/a"] in page.evaluate("window.calls")


def test_a_file_of_a_background_task_stays_out_of_the_conversation(page):
    send(page, {"type": "made_file", "file": {"id": "ab", "name": "Report.pdf", "made": 1}})
    send(page, work(STEPS[:2]), {"type": "made_file", "file": {"id": "ab", "name": "Report.pdf", "made": 1}})
    assert page.locator(".made-card").count() == 0


def test_a_new_question_takes_the_page_away(page):
    send(page, draft("A long letter to the landlord about the heating, which has been cold since Friday."))
    assert page.is_visible(".draft-page")
    send(page, {"type": "user", "text": "Stop, never mind", "mic": False})
    assert page.locator(".draft-page").count() == 0
