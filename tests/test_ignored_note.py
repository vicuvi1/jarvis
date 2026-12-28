"""Phase 1 of the reliability plan, in the window: why Jarvis stayed quiet is one short line in
every look, and the second half of a sentence takes the place of the first."""
import pytest

pytest.importorskip("playwright.sync_api")

from tests.desktop_page import initial_state, open_page, send
from tests.test_desktop_states import browser  # noqa: F401


def test_each_reason_is_said_in_plain_words_and_goes_away(browser):  # noqa: F811
    page, errors = open_page(browser, clock=True, reduced=True)
    note = page.locator("#ignored-note")
    assert not note.is_visible()
    said = set()
    for why in ("playing", "echo", "noise", "phone", "no_words"):
        send(page, {"type": "ignored", "why": why})
        assert note.is_visible()
        said.add(note.inner_text())
    send(page, {"type": "stranger"})
    said.add(note.inner_text())
    assert len(said) == 6 and all(said)
    page.clock.run_for(8000)
    assert not note.is_visible()
    send(page, {"type": "ignored", "why": "a reason of a newer version"})
    assert not note.is_visible() and not errors
    page.context.close()


def test_the_other_microphone_is_said_once(browser):  # noqa: F811
    page, errors = open_page(browser, clock=True, reduced=True)
    profile = {"type": "audio_profile", "pair": "Webcam / Speakers", "speakers": True, "bluetooth_hfp": False,
               "pc_mic": "", "reason": "avoided_virtual", "avoided": "CABLE Output"}
    send(page, profile)
    assert page.inner_text("#ignored-note") == "“CABLE Output” isn't a real microphone, so I'm listening with “Webcam”."
    page.clock.run_for(16000)
    send(page, profile)
    assert not page.locator("#ignored-note").is_visible() and not errors
    page.context.close()


def test_the_whole_sentence_takes_the_place_of_its_first_half(browser):  # noqa: F811
    page, errors = open_page(browser, reduced=True)
    send(page, {"type": "user", "text": "Close the big window.", "spoken": True},
         {"type": "user", "text": "Close the big window and the small one", "spoken": True, "went_on": True})
    assert page.locator(".message.user .bubble").all_inner_texts() == ["Close the big window and the small one"]
    assert not errors
    page.context.close()


@pytest.mark.parametrize("size", [(1920, 1080), (1024, 768)])
@pytest.mark.parametrize("layout", [{}, {"simple": True}, {"classic": True}])
def test_the_line_is_inside_the_window_and_covers_nothing(browser, layout, size):  # noqa: F811
    page, errors = open_page(browser, width=size[0], height=size[1], reduced=True,
                             state=initial_state(settings={"layout": layout}))
    send(page, {"type": "ignored", "why": "playing"})
    box, field = page.locator("#ignored-note").bounding_box(), page.locator("#ask-input").bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= size[0]
    assert box["y"] >= 0 and box["y"] + box["height"] <= field["y"] + 1
    assert not errors
    page.context.close()


def test_the_line_is_there_in_voice_mode_too(browser):  # noqa: F811
    page, errors = open_page(browser, reduced=True)
    page.evaluate("setStage(true)")
    send(page, {"type": "user", "text": "What time is it?", "spoken": True}, {"type": "assistant", "text": "It's 18:20."},
         {"type": "assistant_end"}, {"type": "ignored", "why": "playing"})
    note, words = page.locator("#ignored-note"), page.locator("#stage-said").bounding_box()
    assert note.is_visible() and not errors
    assert note.bounding_box()["y"] + note.bounding_box()["height"] < words["y"]
    page.context.close()
