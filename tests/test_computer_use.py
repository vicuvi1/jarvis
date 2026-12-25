"""The background worker's hands (plugins/tasks/computer.py), on a pretend screen: what our code
lets through, what needs the user's yes, what is never done, and that the user takes over."""
import asyncio
import base64
import io

import pytest
from PIL import Image

from plugins.tasks import computer
from plugins.tasks.computer import Computer


class FakeDesktop:
    """A 2732 x 1536 screen (screenshots are halved to 1366 x 768) that records every action."""

    def __init__(self):
        self.mouse = (10, 10)
        self.esc = False
        self.ctrl = False
        self.input_time = 1
        self.front = "notepad"
        self.programs: dict[tuple[int, int], str] = {}
        self.names: dict[tuple[int, int], str] = {}
        self.field = ("text", "Body")
        self.done: list[tuple] = []

    def screen_size(self):
        return 2732, 1536

    def screenshot(self):
        return Image.new("RGB", (2732, 1536), "navy")

    def mouse_position(self):
        return self.mouse

    def esc_down(self):
        return self.esc

    def ctrl_down(self):
        return self.ctrl

    def last_input(self):
        return self.input_time

    def program_at(self, x, y):
        return self.programs.get((x, y), "notepad")

    def foreground_program(self):
        return self.front

    def control_name(self, x, y):
        return self.names.get((x, y), "")

    def button_name(self, x, y):
        return ""

    def focused_field(self):
        return self.field

    def move(self, x, y):
        self.mouse = (x, y)

    def click(self, x, y, button, count, held):
        self.mouse = (x, y)
        self.done.append(("click", x, y, button, count, tuple(held)))

    def drag(self, start, end, held):
        self.mouse = end
        self.done.append(("drag", start, end))

    def scroll(self, x, y, direction, amount, held):
        self.done.append(("scroll", x, y, direction, amount))

    def type_text(self, text):
        self.done.append(("type", text))

    def press(self, held, last, repeat):
        self.done.append(("press", tuple(held), last, repeat))


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(computer, "STILL_SECS", 0.05)
    monkeypatch.setattr(computer, "SETTLE_SECS", 0)
    monkeypatch.setattr(computer, "LOOK_EVERY_SECS", 0.01)


def hands(answers=()):
    """A Computer on the fake screen. answers: what the user says to each question, in order."""
    desktop, asked, stopped = FakeDesktop(), [], []
    replies = list(answers)

    async def ask(question):
        asked.append(question)
        return replies.pop(0) if replies else False

    return Computer(desktop, ask, stopped.append), desktop, asked, stopped


async def test_nothing_happens_before_the_users_yes():
    computer_, desktop, _, _ = hands()
    content, is_error = await computer_.run("left_click", {"coordinate": [100, 50]})
    assert is_error and "use_computer first" in content
    assert desktop.done == []


async def test_clicks_land_on_real_pixels_and_screenshots_are_scaled():
    computer_, desktop, _, _ = hands()
    await computer_.grant()
    content, is_error = await computer_.run("left_click", {"coordinate": [100, 50]})
    assert (content, is_error) == ("OK", False)
    assert desktop.done == [("click", 200, 100, "left", 1, ())]
    content, is_error = await computer_.run("screenshot", {})
    picture = Image.open(io.BytesIO(base64.b64decode(content[0]["source"]["data"])))
    assert not is_error and picture.size == (1366, 768)
    _, is_error = await computer_.run("left_click", {"coordinate": [1366, 10]})
    assert is_error, "outside the screen"
    computer_.end()


async def test_risky_buttons_wait_for_a_yes():
    computer_, desktop, asked, _ = hands(answers=[False, True])
    await computer_.grant()
    desktop.names[(400, 400)] = "Send"
    content, is_error = await computer_.run("left_click", {"coordinate": [200, 200]})
    assert is_error and "didn't say yes" in content and desktop.done == []
    _, is_error = await computer_.run("left_click", {"coordinate": [200, 200]})
    assert not is_error and desktop.done == [("click", 400, 400, "left", 1, ())]
    assert asked == ["click “Send”", "click “Send”"]
    computer_.end()


async def test_never_passwords_cards_terminals_the_windows_key_or_jarvis():
    computer_, desktop, _, _ = hands(answers=[True] * 5)
    await computer_.grant()
    desktop.field = ("password", "Password")
    assert (await computer_.run("type", {"text": "hunter2"}))[1]
    desktop.field = ("text", "Note")
    assert (await computer_.run("type", {"text": "card 4111 1111 1111 1111"}))[1]
    assert (await computer_.run("key", {"text": "super"}))[1]
    assert (await computer_.run("key", {"text": "ctrl+1"}))[1], "Jarvis's talk key"
    desktop.front = "powershell"
    assert (await computer_.run("type", {"text": "Remove-Item C:\\"}))[1]
    desktop.programs[(600, 600)] = "jarvis"
    desktop.front = "notepad"
    assert (await computer_.run("left_click", {"coordinate": [300, 300]}))[1], "own yes card"
    desktop.names[(800, 800)] = "setup.exe"
    assert (await computer_.run("double_click", {"coordinate": [400, 400]}))[1]
    assert desktop.done == []
    computer_.end()


async def test_enter_asks_except_in_a_search_field():
    computer_, desktop, asked, _ = hands(answers=[False])
    await computer_.grant()
    desktop.front = "telegram"
    desktop.field = ("text", "Search")
    assert await computer_.run("key", {"text": "Return"}) == ("OK", False)
    desktop.field = ("text", "Message")
    _, is_error = await computer_.run("key", {"text": "Return"})
    assert is_error and len(asked) == 1 and "Enter" in asked[0]
    assert await computer_.run("type", {"text": "hello"}) == ("OK", False)
    assert desktop.done == [("press", (), "enter", 1), ("type", "hello")]
    computer_.end()


async def test_a_message_in_a_chat_app_is_sent_only_after_a_yes():
    computer_, desktop, asked, _ = hands(answers=[True, False])
    await computer_.grant()
    desktop.front, desktop.field = "viber", ("unknown", "")  # Viber names nothing
    assert await computer_.run("type", {"text": "hi"}) == ("OK", False)
    assert await computer_.run("key", {"text": "Return"}) == ("OK", False)
    assert "sends the message to the chat that is open" in asked[0]
    desktop.button_name = lambda x, y: computer.risk_in_type("SendToolbarButton_QMLTYPE_12")
    _, is_error = await computer_.run("left_click", {"coordinate": [100, 50]})
    assert is_error and "Send" in asked[1]
    assert desktop.done == [("type", "hi"), ("press", (), "enter", 1)]
    computer_.end()


@pytest.mark.parametrize("made_as, risk", [
    ("SendToolbarButton", "Send"), ("AISendButton_QMLTYPE_1418", "Send"), ("DeleteChatButton_QMLTYPE_3", "Delete"),
    ("RoundIconButton_QMLTYPE_4", ""), ("ViberCallButton_QMLTYPE_8", ""), ("Button", ""), ("", ""),
])
def test_a_button_without_a_name_is_known_by_its_type(made_as, risk):
    assert computer.risk_in_type(made_as) == risk


async def test_enter_makes_a_new_line_in_notepad_but_asks_on_its_buttons():
    computer_, desktop, asked, _ = hands(answers=[False])
    await computer_.grant()
    desktop.field = ("text", "Text editor")
    assert await computer_.run("key", {"text": "Return"}) == ("OK", False)
    desktop.field = ("other", "Save")
    _, is_error = await computer_.run("key", {"text": "Return"})
    assert is_error and len(asked) == 1
    assert desktop.done == [("press", (), "enter", 1)]
    computer_.end()


async def test_opening_things_in_file_explorer_asks_first():
    computer_, desktop, asked, _ = hands(answers=[True])
    await computer_.grant()
    desktop.programs[(100, 100)] = "explorer"
    desktop.names[(100, 100)] = "Exam dates"
    assert await computer_.run("double_click", {"coordinate": [50, 50]}) == ("OK", False)
    assert asked == ["open “Exam dates” in File Explorer"]
    computer_.end()


@pytest.mark.parametrize("take_over", ["mouse", "keyboard", "esc"])
async def test_the_user_takes_over_and_the_job_cant_go_on(take_over):
    computer_, desktop, _, stopped = hands()
    await computer_.grant()
    if take_over == "mouse":
        desktop.mouse = (900, 900)
    elif take_over == "keyboard":
        desktop.input_time += 5
    else:
        desktop.esc = True
    for _ in range(100):
        await asyncio.sleep(0.01)
        if stopped:
            break
    assert len(stopped) == 1 and not computer_.active
    content, is_error = await computer_.run("left_click", {"coordinate": [10, 10]})
    assert is_error and "any more" in content and desktop.done == []


async def test_talking_to_jarvis_takes_over_but_answering_its_question_does_not():
    computer_, desktop, _, stopped = hands()

    async def ask(question):
        computer_.heard()
        return True

    computer_.ask = ask
    await computer_.grant()
    desktop.names[(20, 20)] = "Submit"
    assert await computer_.run("left_click", {"coordinate": [10, 10]}) == ("OK", False)
    assert computer_.active
    computer_.quiet_until = 0
    computer_.heard()
    assert stopped == ["You talked to Jarvis."] and not computer_.active


async def test_after_the_job_the_hands_are_off():
    computer_, _, _, stopped = hands()
    await computer_.grant()
    computer_.end()
    _, is_error = await computer_.run("screenshot", {})
    assert is_error and stopped == []


async def test_a_triple_click_opens_things_too():
    computer_, desktop, asked, _ = hands(answers=[False])
    await computer_.grant()
    desktop.programs[(100, 100)] = "explorer"
    desktop.names[(100, 100)] = "Exam dates"
    _, is_error = await computer_.run("triple_click", {"coordinate": [50, 50]})
    assert is_error and asked == ["open “Exam dates” in File Explorer"] and desktop.done == []
    computer_.end()


@pytest.mark.parametrize("action, words", [
    ("key", "space"), ("key", "shift+Return"), ("key", "ctrl+shift+Return"),
    ("type", "two words"), ("type", "\n")])
async def test_the_keyboard_is_no_way_around_the_question_for_a_send_button(action, words):
    computer_, desktop, asked, _ = hands(answers=[False])
    await computer_.grant()
    desktop.field = ("other", "Send")
    _, is_error = await computer_.run(action, {"text": words})
    assert is_error and len(asked) == 1 and desktop.done == []
    desktop.field = ("text", "Reply")
    if words != "ctrl+shift+Return":
        assert await computer_.run(action, {"text": words}) == ("OK", False), "in a text it is only text"
        assert len(asked) == 1
    computer_.end()


async def test_a_stop_before_the_hands_have_started_counts():
    computer_, _, _, _ = hands()
    starting = asyncio.create_task(computer_.grant())
    await asyncio.sleep(0.02)
    computer_.stop("You said stop.")
    await starting
    assert not computer_.active and computer_.stopped == "You said stop."
