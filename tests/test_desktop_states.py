"""Phase 12: the desktop window says what was heard, what waits and what happened, in words.

The browser tests load the real ui/web/index.html in Chromium with a stand-in for pywebview's
API (tests/desktop_page.py) and feed it synthetic engine events. They check text, focus and
which controls work: never colours or motion. Native pywebview keyboard handling, Windows
scaling and idle CPU are not covered here (see documentation/phases/phase-12-results.md).
"""
import time

import pytest
from pipecat.frames.frames import (
    FunctionCallFromLLM,
    FunctionCallResultFrame,
    FunctionCallsStartedFrame,
    LLMFullResponseStartFrame,
)

from core import failures
from core.approvals import PendingAction
from core.failures import REASONS, explain
from core.work import Work
from tests.test_engine import engine  # noqa: F401
from voice import errors as voice_errors

playwright_api = pytest.importorskip("playwright.sync_api")
from tests.desktop_page import chromium, open_page, send

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")

NAMES = {"service": "Gmail", "place": "Springfield", "options": "A, B", "name": "Notepad",
         "age": "5 minutes"}
CALENDAR_TIMEOUT = explain("timeout", service="Google Calendar")
APPROVAL = {"id": "a1", "summary": "Send the email to Dana Example about the budget?",
            "preview": "To: dana@example.org\nSubject: Budget", "source": "voice", "job_id": None,
            "tool": "google__gmail_send", "target": "dana@example.org"}
PROMPT = APPROVAL["summary"] + " Say yes or no."


# The engine side: reason codes and targets reach the window; nothing raw does.

@pytest.mark.parametrize("code", sorted(REASONS))
def test_every_failure_sentence_gives_its_code_back(code):
    assert failures.code_of(explain(code, **NAMES)) == code
    assert failures.code_of("Something odd happened.") == ""


def test_a_failed_step_keeps_its_reason_and_a_yes_is_remembered():
    work = Work("now", "Email Dana")
    work.add_step("c1", "google__gmail_send", {})
    work.end_step("c1", "asking")
    work.answered(True)
    work.end_step("c1", "error", CALENDAR_TIMEOUT, reason="timeout")
    step = work.snapshot()["steps"][0]
    assert step["reason"] == "timeout" and step["asked"] is True


def test_the_approval_card_gets_the_verified_target():
    async def run():
        return ""

    action = PendingAction("Close Notepad? Say yes or no.", run, True, target="Notepad - notes.txt",
                           expires_in=60)
    assert action.view()["target"] == "Notepad - notes.txt"


def test_the_engine_puts_the_reason_code_on_the_failed_step(engine):  # noqa: F811
    engine._begin_work("what's on my calendar")
    calls = FunctionCallsStartedFrame(function_calls=[
        FunctionCallFromLLM("google__calendar_list", "c1", {}, None)])
    engine._on_llm(LLMFullResponseStartFrame())
    engine._on_llm(calls)
    engine._on_tool(calls)
    engine._on_tool(FunctionCallResultFrame(function_name="google__calendar_list", tool_call_id="c1",
                                            arguments={}, result="Error: " + CALENDAR_TIMEOUT))
    step = [event for event in engine.events if event["type"] == "work"][-1]["work"]["steps"][0]
    assert step["status"] == "error" and step["reason"] == "timeout"


def test_raw_errors_lose_tokens_and_tracebacks():
    raw = ('Traceback (most recent call last):\n  File "x.py", line 3\nRuntimeError: '
           'request with key sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789 failed')
    shown = voice_errors.plain_error(raw)
    assert "sk-ant-api03" not in shown and "Traceback" not in shown and "x.py" not in shown
    assert voice_errors.plain_error("STT broke") == "STT broke"
    assert len(voice_errors.plain_error("x" * 1000)) <= 200


# The window.

@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        try:
            launched = chromium(playwright)
        except Exception as error:  # noqa: BLE001
            pytest.skip(f"no Chromium for Playwright here: {error}")
        yield launched
        launched.close()


@pytest.fixture
def page(browser):
    opened, errors = open_page(browser)
    yield opened
    opened.context.close()
    assert errors == []


def label(page) -> str:
    return page.locator("#stage-state").text_content()


# What the page asks by itself every few seconds (setInterval in app.js), whatever the user does
ROUTINE = {"player", "dashboard", "tasks_list"}


def calls(page, name=None) -> list:
    made = page.evaluate("window.calls")
    return [call for call in made if name is None or call[0] == name]


def voice_turn(page, words, spoken=True):
    """What the user said, up to the page's note for the latency report ("mark"). The note goes out
    with the next drawn frame, which on a slow machine can come in the middle of a test."""
    notes = len(calls(page, "mark"))
    send(page, {"type": "status", "value": "listening"}, {"type": "status", "value": "thinking"},
         {"type": "user", "text": words, "spoken": spoken})
    page.wait_for_function("notes => window.calls.filter(call => call[0] === 'mark').length > notes", arg=notes)


def work(id_, status, steps, goal="What's on my calendar tomorrow?"):
    return {"type": "work", "work": {"id": id_, "kind": "now", "goal": goal, "status": status,
                                     "steps": steps, "result": "", "started": time.time(),
                                     "secs": 1.0, "counts": {}, "plan": []}}


def step(status, reason="", asked=False, detail=CALENDAR_TIMEOUT):
    made = {"id": "c1", "title": "Calendar", "detail": detail, "status": status, "secs": 1.0}
    if reason:
        made["reason"] = reason
    if asked:
        made["asked"] = True
    return made


def failed_turn(page, reason="timeout", asked=False, words="What's on my calendar tomorrow?"):
    voice_turn(page, words)
    send(page, work(5, "working", [step("running")]),
         work(5, "failed", [step("error", reason, asked)]),
         {"type": "assistant", "text": "Google Calendar took too long to answer."},
         {"type": "assistant_end"}, {"type": "status", "value": "idle"})


def test_each_engine_state_has_plain_words(page):
    assert label(page) == "Ready when you are"
    send(page, {"type": "status", "value": "listening"})
    assert label(page) == "Listening"
    send(page, {"type": "status", "value": "thinking"})
    page.wait_for_timeout(50)
    assert label(page) in ("Understanding", "Working")
    send(page, {"type": "user", "text": "Hello", "spoken": True})
    assert label(page) == "Working"
    send(page, {"type": "status", "value": "speaking"})
    assert label(page) == "Speaking"
    send(page, {"type": "status", "value": "idle"})
    assert label(page) == "Ready when you are"
    send(page, {"type": "muted", "value": True})
    assert label(page) == "Microphone muted"
    send(page, {"type": "muted", "value": False})
    send(page, {"type": "approvals", "approvals": [APPROVAL]},
         {"type": "confirm", "prompt": PROMPT, "preview": APPROVAL["preview"]})
    assert label(page) == "Waiting for your approval"
    assert page.locator("#headline").text_content() == "Waiting for your approval"
    send(page, {"type": "confirm", "prompt": None, "preview": ""}, {"type": "approvals", "approvals": []})
    voice_turn(page, "Summarise my notes")
    send(page, {"type": "error", "message": "I'm offline.", "reason": "offline"},
         {"type": "status", "value": "idle"})
    assert label(page) == "Offline"
    assert page.locator("#headline").text_content() == "Offline"


def test_incomplete_speech_failed_action_and_may_have_run_are_told_apart(page):
    voice_turn(page, "Tell me about Rome")
    send(page, {"type": "status", "value": "speaking"}, {"type": "assistant", "text": "Rome was"},
         {"type": "speech_failed", "category": "stall", "replay": True},
         {"type": "assistant_end"}, {"type": "status", "value": "idle"})
    assert label(page) == "Speech incomplete"
    failed_turn(page)
    assert label(page) == "Action failed"
    voice_turn(page, "Email Dana")
    send(page, work(6, "working", [step("running", detail="")]),
         work(6, "uncertain", [step("unknown", detail="")]), {"type": "status", "value": "idle"})
    assert label(page) == "May have run"
    voice_turn(page, "Tell me a joke")
    send(page, {"type": "status", "value": "speaking"},
         {"type": "error", "message": "A noise cut off my answer. Please ask again.",
          "outcome": "incomplete"}, {"type": "status", "value": "idle"})
    assert label(page) == "Speech incomplete"


def test_success_is_never_claimed_from_time_or_animation(page):
    voice_turn(page, "Book the table")
    send(page, work(5, "working", [step("running", detail="")]))
    page.wait_for_timeout(2600)
    assert label(page) == "Working"
    assert "Done" not in page.locator("body").inner_text()


def test_a_late_event_from_an_older_turn_changes_nothing(page):
    voice_turn(page, "First question")
    send(page, work(8, "working", [step("running", detail="")]))
    voice_turn(page, "Second question")
    send(page, work(9, "working", [step("running", detail="")]))
    send(page, work(8, "failed", [step("error", "timeout")]))
    assert label(page) == "Working"
    assert page.evaluate("works.now.id") == 9
    send(page, work(9, "done", [step("ok", detail="")]), {"type": "status", "value": "idle"})
    assert label(page) in ("Done", "Ready when you are")


def test_the_next_turn_clears_the_last_outcome(page):
    failed_turn(page)
    page.evaluate("setStage(true)")
    assert page.locator("#stage-outcome").is_visible()
    send(page, {"type": "status", "value": "listening"})
    assert label(page) == "Listening"
    assert not page.locator("#stage-outcome").is_visible()
    assert page.locator("#chat .outcome-card").count() == 0


def test_the_last_heard_phrase_stays_but_never_in_private_chat(page):
    page.evaluate("setStage(true)")
    voice_turn(page, "What's the weather in Brașov tomorrow?")
    send(page, {"type": "status", "value": "speaking"},
         {"type": "assistant", "text": "Light rain tomorrow."}, {"type": "assistant_end"},
         {"type": "status", "value": "idle"})
    heard = page.locator("#stage-heard")
    assert heard.is_visible() and "What's the weather in Brașov tomorrow?" in heard.text_content()
    assert "Heard" in heard.text_content()
    voice_turn(page, "Open my notes", spoken=False)
    assert "You typed" in heard.text_content()
    page.evaluate("showPrivacy(true)")
    assert not heard.is_visible() and heard.text_content() == ""
    voice_turn(page, "Something private")
    assert not heard.is_visible() and "private" not in heard.text_content()


def test_stop_is_written_on_the_button_while_jarvis_works_or_speaks(page):
    for stage in (False, True):
        page.evaluate(f"setStage({str(stage).lower()}); openDrawer('chat')")
        voice_turn(page, "Tell me a long story")
        stop = page.locator("#ask-main")
        assert stop.get_attribute("aria-label") == "Stop"
        assert stop.locator(".for-stop").is_visible()
        send(page, {"type": "status", "value": "speaking"})
        assert stop.locator(".for-stop").is_visible()
        page.wait_for_timeout(400)
        stop.click()
        assert calls(page, "send_text")[-1] == ["send_text", "Stop"]
        send(page, {"type": "status", "value": "idle"})
        assert not stop.locator(".for-stop").is_visible()


def test_the_approval_card_shows_target_effect_and_cancel(page):
    voice_turn(page, "Email Dana")
    send(page, {"type": "approvals", "approvals": [APPROVAL | {"expires": time.time() + 60}]},
         {"type": "confirm", "prompt": PROMPT, "preview": APPROVAL["preview"]},
         {"type": "status", "value": "idle"})
    card = page.locator("#confirm")
    assert card.is_visible()
    assert "dana@example.org" in page.locator("#confirm-target").text_content()
    assert "Subject: Budget" in page.locator("#confirm-preview").text_content()
    cancel = page.locator("#confirm-no")
    assert cancel.text_content() == "Not now" and cancel.is_visible()
    cancel.click()
    assert calls(page, "answer_approval") == [["answer_approval", "a1", False]]


def test_an_expired_approval_can_no_longer_be_pressed(page):
    voice_turn(page, "Email Dana")
    send(page, {"type": "approvals", "approvals": [APPROVAL | {"expires": time.time() + 0.6}]},
         {"type": "confirm", "prompt": PROMPT, "preview": ""})
    page.evaluate("openActivity()")
    page.wait_for_timeout(900)
    assert page.locator("#confirm-yes").is_disabled() and page.locator("#confirm-no").is_disabled()
    assert "expired" in page.locator("#confirm").inner_text().lower()
    assert all(button.is_disabled() for button in page.locator("#approvals button").all())
    page.locator("#confirm-yes").click(force=True)
    assert calls(page, "answer_approval") == [] and calls(page, "answer_button") == []


def test_approvals_and_errors_stay_in_view_while_the_page_rests(browser):
    page, errors = open_page(browser, clock=True)
    page.evaluate("setStage(true)")
    voice_turn(page, "Email Dana")
    send(page, {"type": "approvals", "approvals": [APPROVAL | {"expires": time.time() + 600}]},
         {"type": "confirm", "prompt": PROMPT, "preview": ""}, {"type": "status", "value": "idle"})
    page.keyboard.press("Escape")
    page.clock.run_for(10000)
    page.wait_for_timeout(800)
    assert page.evaluate("document.body.classList.contains('resting')")
    opacity = "getComputedStyle(document.querySelector('.stage-top')).opacity"
    assert page.evaluate(opacity) == "1"
    assert page.locator("#confirm").is_visible()
    send(page, {"type": "confirm", "prompt": None, "preview": ""}, {"type": "approvals", "approvals": []})
    failed_turn(page)
    page.evaluate("openDrawer(null)")
    page.clock.run_for(10000)
    page.wait_for_timeout(800)
    assert page.evaluate("document.body.classList.contains('resting')")
    assert page.evaluate(opacity) == "1" and page.locator("#stage-outcome").is_visible()
    page.context.close()
    assert errors == []


def test_a_failed_turn_says_what_failed_and_offers_one_way_on(page):
    failed_turn(page)
    page.evaluate("setStage(true)")
    outcome = page.locator("#stage-outcome")
    assert "Calendar" in outcome.text_content()
    assert "took too long to answer" in outcome.text_content()
    assert outcome.locator("button").all_text_contents() == ["Ask again"]
    card = page.locator("#chat .outcome-card")
    assert card.count() == 1 and card.locator("button").all_text_contents() == ["Ask again"]
    assert card.get_attribute("aria-label") == "Action failed"
    outcome.locator("button").click()
    assert calls(page, "send_text")[-1] == ["send_text", "What's on my calendar tomorrow?"]
    assert calls(page, "replay_speech") == []


@pytest.mark.parametrize(("reason", "asked", "action"), [
    ("timeout", True, []),
    ("sign_in_needed", False, ["Open Connect"]),
    ("not_found", False, []),
    ("unknown_outcome", False, []),
])
def test_an_action_is_never_offered_again_after_a_yes_or_an_unknown_outcome(page, reason, asked, action):
    failed_turn(page, reason=reason, asked=asked)
    page.evaluate("setStage(true)")
    assert page.locator("#stage-outcome button").all_text_contents() == action


def test_may_have_run_points_to_activity_and_never_asks_again(page):
    voice_turn(page, "Send the contract to Dana")
    send(page, work(6, "working", [step("running", detail="")]),
         work(6, "uncertain", [step("unknown", detail="")]), {"type": "status", "value": "idle"})
    page.evaluate("setStage(true)")
    outcome = page.locator("#stage-outcome")
    assert "may have" in outcome.text_content().lower()
    assert outcome.locator("button").all_text_contents() == ["Open Activity"]


def test_say_it_again_only_replays_audio(page):
    page.evaluate("setStage(true)")
    voice_turn(page, "Tell me about Rome")
    send(page, {"type": "status", "value": "speaking"}, {"type": "assistant", "text": "Rome was"},
         {"type": "speech_failed", "category": "stall", "replay": True},
         {"type": "assistant_end"}, {"type": "status", "value": "idle"})
    before = len(calls(page))
    page.locator("#stage-outcome button", has_text="Say it again").click()
    made = [call[0] for call in calls(page)[before:] if call[0] not in ROUTINE]
    assert made == ["replay_speech"], "no new request, no tool, no yes"
    assert not page.locator("#stage-outcome button").count()


def test_private_chat_and_raw_errors_show_no_details(page):
    page.evaluate("setStage(true)")
    voice_turn(page, "Read my bank statement")
    send(page, {"type": "error", "message": 'Traceback (most recent call last):\n  File "a.py"\n'
                "KeyError: sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"},
         {"type": "status", "value": "idle"})
    shown = page.locator("body").inner_text()
    assert "sk-ant-api03" not in shown and "Traceback" not in shown
    page.evaluate("showPrivacy(true)")
    failed_turn(page, words="My private question")
    assert "My private question" not in page.locator("#stage-outcome").text_content()
    assert "My private question" not in page.locator("#state-announcer").text_content()


def test_drawers_take_focus_and_give_it_back(page):
    page.evaluate("setStage(true)")
    page.focus("#stage-chat")
    page.keyboard.press("Enter")
    assert page.evaluate("document.querySelector('.main').contains(document.activeElement)")
    page.keyboard.press("Escape")
    assert page.evaluate("document.activeElement.id") == "stage-chat"
    page.evaluate("setStage(false)")
    page.click("#more-button")
    page.focus("#settings-button")
    page.keyboard.press("Enter")
    assert page.evaluate("document.getElementById('settings').contains(document.activeElement)")
    page.keyboard.press("Escape")
    assert page.evaluate("document.activeElement.id") in ("settings-button", "more-button")


def test_closed_drawers_are_out_of_the_tab_order_but_a_waiting_yes_is_not(page):
    page.evaluate("setStage(true)")
    send(page, {"type": "approvals", "approvals": [APPROVAL | {"expires": time.time() + 60}]},
         {"type": "confirm", "prompt": PROMPT, "preview": ""})
    page.keyboard.press("Escape")
    assert not page.evaluate("document.body.classList.contains('chat-open')")
    page.evaluate("document.activeElement.blur()")
    reached = []
    for _ in range(40):
        page.keyboard.press("Tab")
        reached.append(page.evaluate("""() => {
            const node = document.activeElement;
            return {id: node.id, rail: !!node.closest('.rail'),
                    hiddenMain: !!node.closest('.main') && !node.closest('#confirm')};
        }"""))
    assert not any(item["rail"] or item["hiddenMain"] for item in reached)
    assert {"confirm-yes", "confirm-no"} <= {item["id"] for item in reached}


def test_escape_closes_the_innermost_thing_first(page):
    page.evaluate("setStage(true); openDrawer('chat'); addMessage('jarvis', 'A result to edit')")
    page.locator(".message.jarvis").last.click(button="right")
    page.locator("#context-menu").get_by_text("Edit result").click()
    page.keyboard.press("Escape")
    assert not page.evaluate("document.getElementById('result-studio').open")
    page.wait_for_function("!document.activeElement.closest('dialog')")
    assert page.evaluate("document.body.classList.contains('chat-open')") and page.evaluate("stageOn")
    page.keyboard.press("Escape")
    assert not page.evaluate("document.body.classList.contains('chat-open')") and page.evaluate("stageOn")
    page.keyboard.press("Escape")
    assert not page.evaluate("stageOn")


def test_state_changes_are_announced_but_not_every_word(page):
    announcer = page.locator("#state-announcer")
    assert announcer.get_attribute("role") == "status"
    assert page.locator("#stage-said").get_attribute("aria-live") is None
    page.evaluate("""() => {
        window.announced = [];
        new MutationObserver(() => announced.push(document.getElementById('state-announcer').textContent))
            .observe(document.getElementById('state-announcer'), {childList: true, characterData: true, subtree: true});
    }""")
    voice_turn(page, "Tell me a story")
    send(page, {"type": "status", "value": "speaking"})
    for word in ["Once", "upon", "a", "time", "there", "was", "a", "very", "small", "robot", "who"]:
        send(page, {"type": "assistant", "text": word + " "})
    page.wait_for_timeout(1200)
    announced = page.evaluate("window.announced")
    assert len(announced) <= 4
    assert announced[-1] == "Speaking"
    failed_turn(page)
    page.wait_for_timeout(1200)
    assert "Action failed" in announcer.text_content()


@pytest.mark.parametrize("options", [{"scale": 1.25}, {"scale": 1.5}, {"width": 780, "height": 600},
                                     {"width": 780, "height": 600, "scale": 1.5}])
def test_long_romanian_text_and_scaling_keep_everything_reachable(browser, options):
    page, errors = open_page(browser, **options)
    page.evaluate("setStage(true)")
    long_ro = ("Programează întâlnirea cu echipa de proiect pentru joi dimineață la nouă și jumătate "
               "în sala mare de la etajul al doilea și trimite invitația tuturor participanților") * 2
    voice_turn(page, long_ro)
    send(page, {"type": "approvals", "approvals": [APPROVAL | {"expires": time.time() + 60}]},
         {"type": "confirm", "prompt": PROMPT, "preview": APPROVAL["preview"]},
         {"type": "status", "value": "idle"})
    for selector in ("#confirm-yes", "#confirm-no"):
        box = page.locator(selector).bounding_box()
        assert box and box["x"] >= 0 and box["y"] >= 0
        assert box["x"] + box["width"] <= page.viewport_size["width"]
        assert box["y"] + box["height"] <= page.viewport_size["height"]
    send(page, {"type": "confirm", "prompt": None, "preview": ""}, {"type": "approvals", "approvals": []})
    page.keyboard.press("Escape")
    failed_turn(page, words=long_ro)
    for selector in ("#stage-heard", "#stage-outcome", "#stage-state"):
        assert page.evaluate(f"(n => n.scrollWidth <= n.clientWidth + 1)(document.querySelector('{selector}'))")
    action = page.locator("#stage-outcome button:visible, #chat .outcome-card button:visible")
    assert action.count() >= 1
    box = action.first.bounding_box()
    assert box["x"] + box["width"] <= page.viewport_size["width"]
    page.context.close()
    assert errors == []


def test_reduced_motion_still_says_everything_and_the_page_rests(browser):
    page, errors = open_page(browser, reduced=True, clock=True)
    page.evaluate("setStage(true)")
    failed_turn(page)
    assert label(page) == "Action failed" and page.locator("#stage-outcome").is_visible()
    page.clock.run_for(10000)
    assert page.evaluate("document.body.classList.contains('resting')")
    endless = page.evaluate("""document.getAnimations().filter(a => a.playState === 'running' &&
        a.effect.getTiming().iterations === Infinity).length""")
    assert endless == 0
    page.context.close()
    assert errors == []


def test_the_window_offers_the_same_recovery_as_the_reason_codes():
    import re

    from core.paths import PROJECT_DIR

    source = (PROJECT_DIR / "ui" / "web" / "app.js").read_text("utf-8")

    def listed(name):
        return set(re.findall(r'"(\w+)"', re.search(rf"const {name} = \[(.*?)\];", source).group(1)))

    assert listed("RETRY_REASONS") == {code for code, reason in REASONS.items() if reason.action == "retry"}
    assert listed("CONNECT_REASONS") == {code for code, reason in REASONS.items() if reason.action == "connect"}


def test_rapid_state_changes_end_on_the_last_one_and_are_said_once(page):
    page.evaluate("setStage(true)")
    page.wait_for_timeout(600)
    page.evaluate("""() => {
        window.announced = [];
        new MutationObserver(() => announced.push(document.getElementById('state-announcer').textContent))
            .observe(document.getElementById('state-announcer'), {childList: true, characterData: true, subtree: true});
    }""")
    for _ in range(25):
        send(page, {"type": "status", "value": "listening"}, {"type": "status", "value": "thinking"},
             {"type": "status", "value": "speaking"})
    send(page, {"type": "status", "value": "idle"})
    page.wait_for_timeout(700)
    assert label(page) == "Ready when you are"
    assert page.evaluate("window.announced") in ([], ["Ready when you are"])


def test_a_failure_is_explained_once(page):
    failed_turn(page, reason="not_found")
    assert page.locator("#chat .outcome-card").count() == 0, "the failed step already says it"
    assert page.locator("#chat .step.error").is_visible()
    assert page.locator("#headline").text_content() == "Ready when you are"
    page.evaluate("setStage(true)")
    page.evaluate("openDrawer(null)")
    assert label(page) == "Action failed"
    assert not page.locator("#stage-outcome .outcome-text").is_visible()
    assert "took too long" in page.locator("#stage-said").text_content()


def test_the_chat_stays_at_its_end_when_the_view_changes(page):
    page.evaluate("setStage(true)")
    for number in range(8):
        voice_turn(page, f"Question {number}")
        send(page, {"type": "assistant", "text": "A longer answer. " * 20}, {"type": "assistant_end"},
             {"type": "status", "value": "idle"})
    page.evaluate("scrollDown()")
    left = "chat => chat.scrollHeight - chat.scrollTop - chat.clientHeight"
    page.evaluate("setStage(false)")
    page.set_viewport_size({"width": 1100, "height": 620})
    page.wait_for_timeout(300)
    assert page.locator("#chat").evaluate(left) < 2
    page.locator("#chat").hover()
    page.mouse.wheel(0, -900)  # a smooth scroll: on a busy machine it takes a while to get there
    page.wait_for_function("(() => { const chat = document.querySelector('#chat'); return chat.scrollHeight - chat.scrollTop - chat.clientHeight > 400; })()")
    page.set_viewport_size({"width": 1100, "height": 560})
    page.wait_for_timeout(300)
    assert page.locator("#chat").evaluate(left) > 400, "reading older messages"


@pytest.mark.parametrize("width", [1024, 1920])
def test_messages_line_up_with_the_typing_box_and_times_with_their_bubble(browser, width):
    page, errors = open_page(browser, width=width, height=700)
    page.evaluate("chooseSimple(true)")
    for words in ("Change it.", "Not that one.", "The other one."):
        voice_turn(page, words)
    send(page, {"type": "assistant", "text": "Done."}, {"type": "assistant_end"},
         {"type": "status", "value": "idle"})
    page.wait_for_timeout(500)
    boxes = page.evaluate("""() => {
      const box = node => { const {left, right} = node.getBoundingClientRect(); return {left, right}; };
      const said = [...document.querySelectorAll('.message.user')];
      return {ask: box(document.getElementById('ask')), answer: box(document.querySelector('.message.jarvis')),
              bubble: box(said.at(-1).querySelector('.bubble')), time: box(said.at(-1).querySelector('.meta span'))};
    }""")
    assert abs(boxes["answer"]["left"] - boxes["ask"]["left"]) <= 1
    assert abs(boxes["bubble"]["right"] - boxes["ask"]["right"]) <= 1
    assert abs(boxes["bubble"]["right"] - boxes["time"]["right"]) <= 8
    page.context.close()
    assert errors == []
