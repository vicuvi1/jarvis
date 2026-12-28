"""Focus uses the existing chat, Growth and provider actions in the main window."""
import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
from core.providers import PRESETS
from tests.desktop_page import chromium, open_page, send


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        opened = chromium(playwright)
        yield opened
        opened.close()


@pytest.mark.parametrize("width,height", [(800, 720), (1280, 820)])
def test_focus_keeps_the_composer_present_and_the_draft_intact(browser, width, height):
    page, errors = open_page(browser, width=width, height=height, reduced=True,
                             answers={"growth": {"enabled": False}})
    page.set_default_timeout(3000)
    assert page.locator("body.focus.light").count()
    assert page.locator("#desk").is_hidden()
    for selector in ("#voice-wave", "#ask-main", "#ask-input", "#brief-button", "#focus-ai", "#focus-growth"):
        rect = page.locator(selector).bounding_box()
        assert rect and 0 <= rect["x"] < rect["x"] + rect["width"] <= width
        assert 0 <= rect["y"] < rect["y"] + rect["height"] <= height
    page.fill("#ask-input", "Keep this draft")
    page.click("#brief-button")
    assert page.locator("body.brief-shown").count()
    page.keyboard.press("Escape")
    assert page.locator("#brief-button:focus").get_attribute("aria-expanded") == "false"
    page.click("#focus-growth")
    assert page.locator("#growth").is_visible()
    page.click("#home-button")
    page.keyboard.press("Control+b")
    page.click("#show-sidebar")
    assert page.locator("#focus-ai").is_visible()
    page.evaluate("chooseLook('full')")
    assert page.locator("#voice-wave").is_hidden()
    page.evaluate("chooseLook('focus')")
    assert page.input_value("#ask-input") == "Keep this draft"
    send(page, {"type": "status", "value": "listening"})
    assert page.locator("body[data-state=listening]").count()
    assert not errors
    page.context.close()


@pytest.mark.parametrize("entry", ["settings", "connect", "palette", "shortcut"])
def test_openrouter_can_be_found_without_submitting_a_key(browser, entry):
    providers = {"providers": [], "presets": PRESETS, "brain": "claude", "jobs_brain": "claude"}
    page, errors = open_page(browser, reduced=True, answers={"providers": providers})
    page.set_default_timeout(3000)
    if entry == "settings":
        page.click("#focus-ai")
        page.fill("#settings-find", "OpenRouter")
        page.press("#settings-find", "Enter")
    elif entry == "palette":
        page.keyboard.press("Control+k")
        page.fill("#command-query", "OpenRouter")
        page.press("#command-query", "Enter")
    elif entry == "shortcut":
        page.click("#focus-ai")
        page.click("#provider-router")
    else:
        page.evaluate("openConnect('claude')")
        page.click("#connect-provider")
    page.wait_for_selector("#provider-model:focus")
    assert page.input_value("#provider-preset") == "OpenRouter"
    assert page.input_value("#provider-url") == PRESETS["OpenRouter"]
    assert page.get_attribute("#provider-key", "type") == "password"
    page.fill("#provider-key", "sample")
    page.select_option("#provider-preset", "")
    assert not page.input_value("#provider-key")
    page.fill("#provider-key", "sample")
    page.click("#provider-back")
    assert not page.input_value("#provider-key")
    assert not page.evaluate("calls.some(([name]) => ['add_provider', 'test_provider'].includes(name))")
    assert not errors
    page.context.close()


@pytest.mark.parametrize("width", [800, 1024, 1280])
def test_designs_share_navigation_and_keep_the_draft(browser, width):
    page, errors = open_page(browser, width=width, height=720, reduced=True, answers={"growth": {"enabled": False}})
    page.set_default_timeout(4000)
    page.fill("#ask-input", "Still working on it")
    for look in ("Ink", "Orbit", "Dawn", "Focus"):
        page.click("#look-switch")
        assert page.locator("#context-menu .scene-sample").count() == 4
        page.locator("#context-menu").get_by_text(look).click()
        assert page.input_value("#window-look") == look.lower()
        assert page.input_value("#ask-input") == "Still working on it"
        assert page.locator(".rail").evaluate("node => node.scrollWidth <= node.clientWidth")
        assert page.locator("#ask-main").bounding_box()["y"] < 670
        if look in ("Focus", "Ink"):
            assert page.locator(".rail > #channels").count() == 1
            assert page.locator("#voice-wave").is_visible()
            assert page.locator("#collections").is_hidden()
            continue
        assert page.locator("#voice-scene").is_visible()
        assert page.get_attribute("#voice-scene", "data-drawn") == look.lower()
        assert page.locator("#voice-wave").is_hidden()
        page.click("#collections")
        assert page.locator("#collection-list #new-channel").is_visible()
        page.keyboard.press("Escape")
        page.click("#focus-growth")
        assert page.locator("#growth").is_visible()
        page.click("#home-button")
        page.keyboard.press("F11")
        assert page.locator("#voice-scene").is_hidden()
        page.keyboard.press("F11")
        assert page.locator("#voice-scene").is_visible()
        assert page.locator("#channels").count() == 1
    assert not errors
    page.context.close()


def test_orbit_activity_and_composer(browser):
    page, errors = open_page(browser, width=1154, height=820, reduced=True)
    page.set_default_timeout(4000)
    page.evaluate("chooseLook('orbit')")
    page.fill("#ask-input", "Preserve this draft")
    page.click("#orbit-add")
    menu = page.locator("#context-menu")
    assert menu.bounding_box()["y"] + menu.bounding_box()["height"] <= page.locator("#orbit-add").bounding_box()["y"]
    page.keyboard.press("Escape")
    assert page.input_value("#ask-input") == "Preserve this draft"
    page.fill("#ask-input", "")
    send(page, {"type": "user", "text": "Check the guide"}, {"type": "status", "value": "thinking"})
    assert page.locator("#thinking .orbit-activity").is_visible()
    assert page.eval_on_selector("#thinking .orbit-activity", "n => getComputedStyle(n).animationName") == "none"
    send(page, {"type": "assistant", "text": "Here is "}, {"type": "assistant", "text": "the guide."})
    assert page.locator("#thinking").is_hidden()
    page.wait_for_selector("#orbit-writing")
    assert page.locator("#orbit-writing").count() == 1
    send(page, {"type": "assistant_end"}, {"type": "status", "value": "idle"})
    assert not page.locator("#orbit-writing").count()
    assert not errors
    page.context.close()


def test_ink_file_timeline(browser):
    page, errors = open_page(browser, width=1154, height=820, reduced=True)
    page.evaluate("chooseLook('ink')")
    send(page, {"type": "user", "text": "Check the voice pipeline"},
         {"type": "status", "value": "thinking"})
    work = {"kind": "now", "id": 42, "status": "working", "goal": "Review", "secs": 1,
            "steps": [{"id": "a", "status": "running", "title": "Read a file", "detail": "voice/engine.py"}]}
    send(page, {"type": "work", "work": work})
    assert page.inner_text(".step.running .ink-file") == "engine.py"
    assert page.eval_on_selector(".step.running", "n => getComputedStyle(n,'::before').animationName") == "none"
    work["steps"][0]["status"] = "ok"
    send(page, {"type": "work", "work": dict(work, status="done")})
    assert page.is_visible(".step.ok .ink-file")
    assert not errors
    page.context.close()


def test_the_big_dot_reads_searches_and_acts_while_a_tool_runs(browser):
    page, errors = open_page(browser, width=1154, height=820)
    page.evaluate("chooseLook('ink')")
    face = "getComputedStyle(document.querySelector('#headline'),'::before').animationName"
    send(page, {"type": "user", "text": "What does the file say?"}, {"type": "status", "value": "thinking"})
    assert page.evaluate(face) == "ink-bob"
    for title, does in (("Read a file", "read"), ("Check your calendar", "read"), ("Search the web", "search"),
                        ("Set a timer", "type")):
        work = {"kind": "now", "id": 43, "status": "working", "goal": "Look", "secs": 1,
                "steps": [{"id": "a", "status": "running", "title": title, "detail": ""}]}
        send(page, {"type": "work", "work": work})
        assert page.evaluate(face) == f"ink-{does}", title
    send(page, {"type": "status", "value": "speaking"})
    assert page.evaluate(face) == "ink-say"
    work["steps"][0]["status"] = "ok"
    send(page, {"type": "work", "work": dict(work, status="done")}, {"type": "status", "value": "thinking"})
    assert page.evaluate(face) == "ink-bob" and page.evaluate("document.body.dataset.doing") == ""
    assert not errors
    page.context.close()


def test_ink_companion_actions_and_voice(browser):
    page, errors = open_page(browser, width=1280, height=820, reduced=True)
    page.set_default_timeout(4000)
    page.evaluate("chooseLook('ink')")
    assert page.is_visible("#hero .ink-face")
    page.click("#ink-actions")
    page.get_by_role("menuitem", name="Type a message").click()
    assert page.is_visible("#ask-input:focus")
    page.click("#ink-voice")
    assert page.is_visible("body.ink-stage #stage-state")
    page.keyboard.press("F11")
    page.click("#focus-growth")
    assert page.is_visible("#growth")
    page.click("#home-button")
    page.evaluate("chooseLook('focus')")
    assert page.is_hidden("#ink-actions") and page.is_hidden("#hero .ink-face")
    assert not errors
    page.context.close()


def test_ink_eyes_respect_live_motion_preference(browser):
    page, errors = open_page(browser, width=1280, height=820, reduced=False)
    page.evaluate("chooseLook('ink')")
    face = page.locator("#hero .ink-face")
    face.wait_for(state="visible")
    offset = "el => el.style.getPropertyValue('--eye-x')"
    page.mouse.move(10, 100)
    page.wait_for_function("document.querySelector('#hero .ink-face').style.getPropertyValue('--eye-x').startsWith('-')")
    page.emulate_media(reduced_motion="reduce")
    page.mouse.move(1200, 100)
    page.wait_for_function("!document.querySelector('#hero .ink-face').style.getPropertyValue('--eye-x')",
                           timeout=2000)
    page.emulate_media(reduced_motion="no-preference")
    page.mouse.move(1250, 100)
    page.wait_for_function("parseFloat(document.querySelector('#hero .ink-face').style.getPropertyValue('--eye-x')) > 0")
    page.evaluate("document.body.dataset.motion = 'still'")
    assert not face.evaluate(offset)
    assert not errors
    page.context.close()


def test_guide_offers_ink_without_changing_existing_choice(browser):
    page, errors = open_page(browser, reduced=True)
    page.evaluate("openGuide()")
    page.get_by_role("button", name="Ink · Pearl Dot").click(timeout=3000)
    assert page.is_visible("body.ink #hero .ink-face")
    assert page.get_by_role("button", name="Ink · Pearl Dot").get_attribute("aria-pressed") == "true"
    page.get_by_role("button", name="Focus · Wave").click(timeout=3000)
    assert page.is_hidden("#hero .ink-face")
    assert not errors
    page.context.close()


def test_local_question_is_isolated_and_cleared(browser):
    page, errors = open_page(browser, reduced=True, answers={"private_local_question": "A local reply"})
    page.set_default_timeout(4000)
    page.fill("#ask-input", "Existing draft")
    page.evaluate("document.getElementById('local-only-open').click()")
    page.fill("#local-only-input", "Only for Ollama")
    page.click("#local-only-send")
    page.wait_for_function("document.getElementById('local-only-output').textContent === 'A local reply'")
    page.click("#local-only-close")
    page.wait_for_function("!document.getElementById('local-only-input').value")
    assert page.input_value("#ask-input") == "Existing draft"
    assert not errors
    page.context.close()


def test_ink_warning_shapes_and_provider_consent(browser):
    page, errors = open_page(browser, reduced=True)
    page.evaluate("chooseLook('ink')")
    face = page.locator("#hero .ink-face")
    page.evaluate("document.body.dataset.state='error'")
    assert face.evaluate("el => getComputedStyle(el).borderRadius") == "25%"
    page.evaluate("document.getElementById('confirm').hidden=false")
    assert face.evaluate("el => getComputedStyle(el).outlineStyle") == "solid"
    page.evaluate("""() => {
        providersNow = {presets:{},brain:'claude', jobs_brain:'claude', accounts:[],
            providers:[{id:'other',name:'Other',base_url:'https://example.org',model:'test'}]};
        window.confirm = text => { window.lastConsent = text; return false; };
        return chooseBrain('other');
    }""")
    assert "example.org" in page.evaluate("window.lastConsent")
    assert not page.evaluate("window.calls.some(call => call[0] === 'choose_brain')")
    assert not errors
    page.context.close()
