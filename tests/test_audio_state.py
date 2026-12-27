"""Audio state 08: a fault is never shown beside "Ready", the window says which microphone and
speakers are really in use and why, and the diagnostics button has a neutral name."""
import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
from tests.desktop_page import chromium, open_page, send

FAULT = "The microphone was unplugged."


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        opened = chromium(playwright)
        yield opened
        opened.close()


def view(page) -> tuple:
    return (page.inner_text("#headline"), page.locator("#broken").is_visible(),
            page.locator("#hint").is_visible())


@pytest.mark.parametrize("width, height", [(1280, 820), (800, 720)])
def test_a_fault_stays_until_a_new_start_really_finished(browser, width, height):
    """U01. Before: an "idle" that was already on its way hid the fault, and while it was
    shown the window still said "Ready when you are" and invited the user to say Jarvis."""
    page, errors = open_page(browser, width=width, height=height, reduced=True)
    assert view(page) == ("Ready when you are", False, True)
    send(page, {"type": "broken", "message": FAULT})
    assert view(page) == ("Voice unavailable", True, False)
    assert page.inner_text("#broken-what") == FAULT
    send(page, {"type": "status", "value": "idle"})  # stale
    assert view(page) == ("Voice unavailable", True, False)
    send(page, {"type": "status", "value": "loading"})
    assert view(page)[0] == "Starting the voice again…" and page.locator("#broken").is_visible()
    send(page, {"type": "broken", "message": FAULT})  # the new start failed too
    send(page, {"type": "status", "value": "idle"})
    assert view(page) == ("Voice unavailable", True, False)
    send(page, {"type": "status", "value": "loading"}, {"type": "status", "value": "idle"})
    assert view(page) == ("Ready when you are", False, True)
    assert not errors
    page.context.close()


def test_typing_and_the_recovery_action_work_during_a_fault(browser):
    """U02 for a lost input: the first recovery action is one click away, and text still goes."""
    page, errors = open_page(browser, width=800, height=720, reduced=True)
    send(page, {"type": "broken", "message": FAULT})
    assert page.locator("#broken-retry").is_visible() and page.locator("#ask-input").is_enabled()
    page.click("#broken-retry")
    assert ["restart_voice"] in page.evaluate("window.calls")
    page.fill("#ask-input", "What time is it?")
    page.keyboard.press("Enter")
    assert ["send_text", "What time is it?"] in [call[:2] for call in page.evaluate("window.calls")]
    assert not errors
    page.context.close()


def test_the_copy_button_has_a_neutral_name_and_shows_what_it_copies(browser):
    """U06."""
    page, errors = open_page(browser, width=800, height=720, reduced=True,
                             answers={"broken_report": "Jarvis 0.9.8\nNo microphone", "copy_broken": True})
    send(page, {"type": "broken", "message": FAULT})
    assert page.inner_text("#broken-copy") == "Copy diagnostics"
    page.wait_for_function("document.getElementById('broken-report').textContent.includes('No microphone')")
    page.click("#broken-copy")
    page.wait_for_function("document.getElementById('broken-note').textContent.startsWith('Copied.')")
    assert "Claude" not in page.inner_text("#broken")
    assert not errors
    page.context.close()


@pytest.mark.parametrize("event, said", [
    ({"pair": "Webcam mic / Speakers", "reason": "default"}, "Listening with Webcam mic, speaking through Speakers. Why this microphone: Windows' default microphone."),
    ({"pair": "Laptop array / Buds", "reason": "avoided_handsfree"}, "the earbuds' call microphone was left alone"),
    ({"pair": "USB mic #2 / Speakers", "reason": "favourite"}, "your favourite microphone"),
    ({"pair": "Webcam mic / Speakers", "reason": "favourite_ambiguous"}, "pick one here"),
    ({"pair": "Webcam mic / Speakers", "reason": "chosen_missing"}, "isn't connected"),
    ({"pair": "", "reason": "default"}, "No microphone is in use right now."),
])
def test_the_settings_say_which_microphone_is_really_used_and_why(browser, event, said):
    """Before: the list showed "System default" also when another microphone was used."""
    page, errors = open_page(browser, width=1280, height=820, reduced=True)
    send(page, {"type": "audio_profile", "speakers": True, "bluetooth_hfp": False, "pc_mic": "", **event})
    page.evaluate("openSettings('voice')")
    assert said in page.inner_text("#audio-route")
    assert page.input_value("#input-device") == ""
    assert not errors
    page.context.close()


def test_check_my_microphone_shows_preferred_and_used_a_level_in_words_and_one_next_step(browser):
    """Round 3, 05. The check starts only after a tap; Cancel, Try again and another input are there."""
    result = {"result": "too_quiet", "message": "Your voice is too quiet even with the most gain Jarvis adds.",
              "next": "Move closer or raise the input level in Windows' sound settings.",
              "detail": {"raw_peak": -41.2, "voice": -52.0, "noise": -66.1, "speech_secs": 3.1, "gain_db": 30.0,
                         "saturated_in": 0, "clipped": 0}}
    page, errors = open_page(browser, width=1024, height=768, reduced=True, answers={"microphone_check": result})
    send(page, {"type": "audio_profile", "speakers": True, "bluetooth_hfp": False, "pc_mic": "",
                "pair": "Webcam mic / Speakers", "reason": "default"})
    page.evaluate("openSettings('voice')")
    assert page.inner_text("#mic-preferred") == "Preferred: Windows' default microphone."
    assert page.inner_text("#audio-route").startswith("Using now. Listening with Webcam mic")
    assert ["microphone_check"] not in page.evaluate("window.calls")
    assert page.locator("#mic-level").is_hidden() and page.locator("#mic-check-cancel").is_hidden()
    send(page, {"type": "mic_check", "step": "speech", "message": "Now talk in your normal voice for five seconds.",
                "left": 3.4, "level": -22.0})
    assert page.inner_text("#mic-level-text") == "good"
    assert page.get_attribute("#mic-level", "aria-valuenow") == "69"
    assert page.inner_text("#mic-check-result") == "Now talk in your normal voice for five seconds. 4 s"
    page.click("#mic-check")
    page.wait_for_function("document.getElementById('mic-check').textContent === 'Try again'")
    assert ["microphone_check"] in page.evaluate("window.calls")
    assert page.inner_text("#mic-check-result") == f"{result['message']} {result['next']}"
    assert "voice -52 dBFS" in page.inner_text("#mic-check-detail") and "room -66.1 dBFS" in page.inner_text("#mic-check-detail")
    assert page.locator("#mic-check-other").is_visible() and page.locator("#mic-level").is_hidden()
    page.click("#mic-check-other")
    assert page.evaluate("document.activeElement.id") == "input-device"
    send(page, {"type": "mic_recovery", "state": "gave_up"})
    assert "kept changing" in page.inner_text("#audio-route")
    assert not errors
    page.context.close()
