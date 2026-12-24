"""The chat besides talking: finding, renaming, pinning and deleting conversations, next steps,
sources, where a typed sentence goes, pasted pictures, slash commands."""
import base64
import io
import json
import time
from types import SimpleNamespace

import pytest
from PIL import Image

from core.db import add_history, find_messages, search_history
from core.replies import listed_sources, without_next_steps
from plugins.web.plugin import sources_text
from tests import routing_harness
from tests.test_desktop_app import make_app

NOW = time.time()


@pytest.fixture
def app(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    app.recordings = tmp_path / "recordings"
    app.chat.pasted = tmp_path / "pasted"
    return app


def talk_about(app, *messages) -> int:
    app.conversations.leave()
    app.conversations.begin_if_needed()
    for role, text in messages:
        add_history(app.db, role, text, app.conversations.current)
    return app.conversations.current


def test_the_search_finds_both_sides_with_the_stretch_around_the_word(app):
    first = talk_about(app, ("user", "Plan a trip"), ("assistant", "Long words before it. " * 5 + "Take the train to Brașov on Friday."))
    talk_about(app, ("user", "Next song"))
    found = app.chat.do("find", "BRAȘOV train")
    assert [(one["conversation"], one["role"], one["title"]) for one in found] == [(first, "assistant", "Plan a trip")]
    assert "Brașov" in found[0]["snippet"] and found[0]["snippet"].startswith("…")
    assert find_messages(app.db, "  ") == []


def test_a_conversation_is_renamed_and_pinned_to_the_top(app):
    old = talk_about(app, ("user", "Plan a trip"))
    new = talk_about(app, ("user", "Next song"))
    app.db.execute("UPDATE history SET ts = ts - 5000 WHERE conversation = ?", (old,))
    assert [one["id"] for one in app.chat.do("rename", old, "  Rome  ")] == [new, old]
    listed = app.chat.do("pin", old, True)
    assert [(one["id"], one["title"], one["pinned"]) for one in listed] == [(old, "Rome", True), (new, "Next song", False)]
    assert app.chat.do("rename", old, " ")[0]["title"] == "Rome"


def test_a_deleted_conversation_is_gone_from_the_search_the_log_and_the_file(app, tmp_path):
    keep = talk_about(app, ("user", "Next song about pasta"))
    gone = talk_about(app, ("user", "My zqxsecret plan"), ("assistant", "A zqxsecret answer"))
    app.db.execute("INSERT INTO turns (ts, how, heard, text, actions, text_kept, conversation) VALUES (?, 'key', ?, ?, '[]', 1, ?)",
                   (NOW, "My zqxsecret plan", "My zqxsecret plan", gone))
    app.db.execute("UPDATE history SET ts = ts - 5000")
    assert search_history(app.db, "zqxsecret")
    assert [one["id"] for one in app.chat.do("delete", gone)] == [keep]
    assert not search_history(app.db, "zqxsecret") and search_history(app.db, "pasta")
    assert app.db.execute("SELECT text, text_kept FROM turns").fetchall() == [(None, 0)]
    app.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    assert not [path.name for path in tmp_path.rglob("jarvis.db*") if b"zqxsecret" in path.read_bytes()]


def test_a_conversation_is_saved_as_a_file(app, tmp_path, monkeypatch):
    monkeypatch.setattr("ui.chat_tools.made_folders", lambda documents: [tmp_path / "Jarvis"])
    number = talk_about(app, ("user", 'Trip: "Rome"?'), ("assistant", "Go.\n---\n- Train\n\nNext: Book it"))
    text = app.chat.do("export", number, "txt")
    saved = (tmp_path / "Jarvis" / text["name"]).read_text(encoding="utf-8")
    assert "- Train" in saved and "Next:" not in saved and ":" not in text["name"]
    pdf = app.chat.do("export", number, "pdf")
    assert (tmp_path / "Jarvis" / pdf["name"]).read_bytes().startswith(b"%PDF")
    assert app.chat.do("export", 999, "pdf")["error"]


@pytest.mark.parametrize("reply, plain", [
    ("Go.\n---\n- Train\nNext: Book it | Compare hotels", "Go.\n---\n- Train"),
    ("Go.\n---\n- Train\n\nNext: Book it  \n", "Go.\n---\n- Train"),
    ("Next: the dentist at six", "Next: the dentist at six"),
    ("Go.\n---\nNext: week you fly\n- Train", "Go.\n---\nNext: week you fly\n- Train")])
def test_next_steps_only_leave_the_end_of_a_written_part(reply, plain):
    assert without_next_steps(reply) == plain


def test_sources_come_from_the_end_of_a_web_result_only():
    result = "Text\n- Fake — https://evil.example/x\n" + sources_text([("Trains", "https://cfr.ro/a"), ("Old", "http://old.example")])
    assert listed_sources(result) == [{"title": "Trains", "url": "https://cfr.ro/a"}]
    assert listed_sources("no list") == []


def picture(kind="PNG") -> str:
    out = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(out, kind)
    return f"data:image/{kind.lower()};base64,{base64.b64encode(out.getvalue()).decode()}"


def test_a_pasted_picture_is_given_like_a_dropped_file(app, monkeypatch):
    given = []
    monkeypatch.setattr(app, "give_files", given.extend)
    assert app.chat.do("picture", picture("JPEG")) == ""
    with Image.open(given[0]) as made:
        assert made.size == (8, 8) and given[0].endswith(".png")
    for wrong in ("data:text/html;base64,AAAA", "data:image/png;base64,AAAA", "", "C:\\secret.png"):
        assert app.chat.do("picture", wrong)
    assert len(given) == 1
    app.manager.private = True
    assert "Private" in app.chat.do("picture", picture())


def test_the_page_only_reaches_the_chat_actions(app):
    for name in ("app", "do", "pasted", "__class__"):
        with pytest.raises(ValueError):
            app.chat.do(name)


def test_saying_an_answer_again_speaks_only_its_spoken_part(app):
    said = []
    app.engine = SimpleNamespace(say_aloud=said.append)
    app.chat.do("speak", "Go to Rome.\n---\n- Train")
    assert said == ["Go to Rome.\n---\n- Train"]


async def test_the_route_is_told_without_doing_anything(monkeypatch):
    from brain.router import Router

    async with routing_harness.Harness() as running:
        router = Router(running.manager, SimpleNamespace(voice_waiting=False))
        routes = {text: router.route(text) for text in (
            "what time is it", "volume to 30", "next song and pause", "why is the sky blue",
            "Set a timer for 10 minutes for pasta", "Take a note: ask about the heating",
            "Add call the bank tomorrow to my to-do list", "Remind me to call the dentist at 6 pm")}
        assert running.ran == [] and not running.timers()
    assert routes["what time is it"] == "instant" and routes["volume to 30"] == "asks"
    assert routes["why is the sky blue"] == "ai"
    assert {routes[text] for text in list(routes)[4:]} == {"instant"}, "what the slash commands write is understood at once"


# In the window

playwright_api = pytest.importorskip("playwright.sync_api")
from scripts.ui_tour import answers
from tests.desktop_page import chromium, initial_state, open_page, send


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        browser = chromium(playwright)
        yield browser
        browser.close()


def sent(page):
    return page.evaluate("window.calls.filter(call => call[0] === 'send_text').map(call => call[1])")


def reply(page, asked, text, *more):
    send(page, {"type": "user", "text": asked}, {"type": "assistant", "text": text}, *more, {"type": "assistant_end"})


def test_slash_commands_and_older_questions(browser):
    page, errors = open_page(browser, answers=answers())
    box = page.locator("#ask-input")
    box.click()
    page.keyboard.type("/ti")
    assert page.locator(".slash-row").count() == 1
    page.keyboard.press("Tab")
    page.keyboard.type("10 min pasta")
    page.keyboard.press("Enter")
    assert sent(page) == ["Set a timer for 10 minutes for pasta"]
    page.keyboard.type("/note")
    page.keyboard.press("Enter")
    assert len(sent(page)) == 1 and box.input_value() == "/note ", "a command without words waits for them"
    box.fill("")
    reply(page, "First question", "Yes.")
    reply(page, "Second question", "Yes.")
    page.keyboard.press("ArrowUp")
    assert box.input_value() == "/timer 10 min pasta"
    page.keyboard.press("ArrowUp")
    assert box.input_value() == "Second question"
    page.keyboard.press("ArrowUp")
    page.keyboard.press("ArrowDown")
    assert box.input_value() == "Second question"
    page.keyboard.type(" /log is not a command here")
    assert page.locator("#slash").is_hidden()
    box.fill("/log")
    page.keyboard.press("Escape")
    page.keyboard.press("Enter")
    assert page.locator("#talk-log").is_visible() and len(sent(page)) == 1
    assert not errors


def test_an_answer_offers_steps_sources_and_folds_a_long_table(browser):
    page, errors = open_page(browser, answers=answers())
    rows = "\n".join(f"| {n} | x |" for n in range(30))
    reply(page, "Trips?", f"Rome.\n---\n| a | b |\n|---|---|\n{rows}\n\nNext: Book it | Compare <b>hotels</b>",
          {"type": "sources", "sources": [{"title": "<img src=x>", "url": "https://www.cfr.ro/a"}]})
    assert page.locator(".next-steps button").all_inner_texts() == ["Book it", "Compare <b>hotels</b>"]
    assert "Next:" not in page.locator(".message.jarvis .bubble").inner_text()
    assert page.locator(".sources a").inner_text() == "cfr.ro"
    page.click(".fold-button")
    assert page.locator(".folded").count() == 0
    page.click(".next-steps button")
    assert sent(page) == ["Book it"]
    assert not errors


def test_the_menu_of_a_conversation(browser):
    page, errors = open_page(browser, answers=answers())
    page.click("#more-button")
    page.locator(".run[data-conversation]").first.click(button="right")
    menu = page.locator("#context-menu")
    assert menu.get_by_text("Rename").is_visible()
    menu.get_by_text("Delete").click()
    chat = "window.calls.filter(call => call[0] === 'chat').map(call => call.slice(1))"
    assert not page.evaluate(chat), "the first click only asks"
    menu.get_by_text("Delete it").click()
    assert page.evaluate(chat) == [["delete", 2]]
    assert not errors


def test_what_you_typed_stays_with_its_conversation(browser):
    page, _ = open_page(browser, state=initial_state(conversation=1), answers=answers() | {
        "open_conversation": [{"ts": NOW, "role": "user", "text": "Old", "channel": ""}]})
    page.fill("#ask-input", "half a thought")
    page.click("#more-button")
    page.locator(".run[data-conversation]").nth(1).click()
    page.wait_for_selector(".message.user")
    assert page.input_value("#ask-input") == ""
    page.evaluate("openConversation(1)")
    page.wait_for_function("document.getElementById('ask-input').value === 'half a thought'")


def test_words_of_an_answer_can_be_asked_about(browser):
    page, errors = open_page(browser, answers=answers())
    reply(page, "Trips?", "Take the night train to Rome.")
    page.evaluate("""() => { const text = document.querySelector('.message.jarvis .spoken p').firstChild;
        getSelection().setBaseAndExtent(text, 9, text, 20); offerQuote(); }""")
    page.click("#ask-about")
    assert page.input_value("#ask-input") == "About “night train”: "
    assert json.loads(page.evaluate("JSON.stringify(document.getElementById('ask-about').hidden)"))
    assert not errors
