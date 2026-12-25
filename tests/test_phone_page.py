"""The phone app's page in a real browser at phone size, against the real companion server and control layer."""
import asyncio
import re

from playwright.sync_api import expect, sync_playwright

from core.plugin import ToolResult
from tests.desktop_page import chromium
from tests.test_companion import companion, waiting  # noqa: F401
from tests.test_first_plugins import FakeSpeakers, jarvis  # noqa: F401
from tests.test_phone_app import app  # noqa: F401
from ui.phone_control import PhoneControl

SMALLEST, USUAL = (320, 568), (390, 844)
THINGS = [{"id": "light.desk", "name": "Desk lamp", "state": "on", "brightness": 60},
          {"id": "light.hall", "name": "Hall", "state": "off"},
          {"id": "switch.kettle", "name": "Kettle", "state": "off"},
          {"id": "media_player.tv", "name": "Television in the living room", "state": "unavailable"},
          {"id": "scene.film", "name": "Film night", "state": "unknown"}]


def with_a_house_and_music(app, monkeypatch):  # noqa: F811
    async def overview():
        return THINGS, ""

    async def playing():
        return {"title": "Clair de Lune", "artist": "Claude Debussy", "paused": False}

    lights = app.plugin("lights")
    monkeypatch.setattr(lights, "not_ready", lambda: None)
    monkeypatch.setattr(lights, "overview", overview)
    monkeypatch.setattr(app.plugin("media"), "playing", playing)
    monkeypatch.setattr(app.plugin("protocols"), "overview", lambda: [{"name": "study"}, {"name": "good night"}])
    app.weather = lambda: {"temp": 4, "now": "light rain", "city": "Bucharest"}
    app.google = lambda: {"events": [{"time": "14:00", "title": "Databases seminar"}]}


class Phone:
    """One phone's browser. Used from a thread, because the server runs on the test's own loop."""

    def __init__(self, playwright, url: str, size: tuple[int, int]):
        self.browser = chromium(playwright)
        self.page = self.browser.new_context(viewport={"width": size[0], "height": size[1]}, has_touch=True, is_mobile=True,
                                             reduced_motion="reduce").new_page()
        self.errors: list[str] = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.on("console", lambda line: "Security Policy" in line.text and self.errors.append(line.text))
        self.url = url

    def pair(self, code: str, pin: str = "2468"):
        self.page.goto(f"{self.url}/#code={code}")
        assert not self.page.is_visible("#code"), "the QR code already brought the code"
        self.page.fill("#pin", pin)
        self.page.click("#pair-form button")
        expect(self.page.locator("#connection")).to_have_text("Connected")

    def open(self, tab: str):
        self.page.click(f"nav [data-tab={tab}]")

    def sticks_out(self) -> list[str]:
        """What is wider than the screen (the example questions may: they scroll), or a button too small for a finger."""
        return self.page.evaluate("""() => {
            const wrong = document.documentElement.scrollWidth > innerWidth ? ['the page scrolls sideways'] : [];
            for (const node of document.querySelectorAll('#app :is(button, input, li, article, h1, h2):not(#chips *)')) {
              const box = node.getBoundingClientRect();
              if (!box.width) continue;
              const name = node.id || node.getAttribute('aria-label') || node.textContent.slice(0, 30);
              if (box.left < -1 || box.right > innerWidth + 1) wrong.push(`${name} sticks out`);
              if (node.matches('button') && (box.height < 40 || box.width < 40)) wrong.push(`${name} is ${box.width}x${box.height}`);
            }
            return wrong;
          }""")


async def use(companion, size, do):  # noqa: F811
    """Runs do(phone) in a browser next to the server."""
    code = companion.devices.new_code()
    url = f"http://{companion.client.host}:{companion.client.port}"

    def run():
        with sync_playwright() as playwright:
            phone = Phone(playwright, url, size)
            phone.pair(code)
            do(phone)
            phone.browser.close()
            assert phone.errors == []

    await asyncio.to_thread(run)


async def test_every_page_fits_a_phone(companion, app, monkeypatch):  # noqa: F811
    with_a_house_and_music(app, monkeypatch)
    waiting(companion.manager)

    def look(phone):
        for size in (USUAL, SMALLEST):
            phone.page.set_viewport_size({"width": size[0], "height": size[1]})
            for tab in ("home", "chat", "control", "tasks", "files"):
                phone.open(tab)
                phone.page.wait_for_timeout(250)
                assert phone.sticks_out() == [], (size, tab)
        phone.open("home")
        assert "Databases seminar" in phone.page.inner_text("#today") and "4°" in phone.page.inner_text("#weather")

    await use(companion, USUAL, look)


async def test_control_from_the_page(companion, app, monkeypatch):  # noqa: F811
    with_a_house_and_music(app, monkeypatch)
    did = []

    async def set_light(light_id, on, brightness=None):
        did.append((light_id, on, brightness))
        return ToolResult("Hall is on.")

    async def switch_tool(args):
        did.append(args)
        return ToolResult("Kettle is on.")

    monkeypatch.setattr(app.plugin("lights"), "set_light", set_light)
    monkeypatch.setattr(app.plugin("lights"), "switch_tool", switch_tool)

    def touch(phone):
        page = phone.page
        phone.open("control")
        page.wait_for_selector("#player >> text=Clair de Lune")
        page.locator("[aria-label='Volume of the PC']").evaluate(
            "node => { node.value = 20; node.dispatchEvent(new Event('change')); }")
        expect(page.locator("#player output")).to_have_text("20 %")
        page.click("#house [aria-label='Hall']")
        page.wait_for_selector("text=Hall is on.")
        page.click("#house [aria-label='Kettle']")
        page.fill("#pin-answer", "1111")
        page.click("#pin-ok")
        expect(page.locator("#pin-wrong")).to_have_text("Wrong PIN.")
        page.fill("#pin-answer", "2468")
        page.click("#pin-ok")
        page.wait_for_selector("text=Kettle is on.")
        assert "Not reachable" in page.locator("#house li", has_text="Television").inner_text()

    await use(companion, USUAL, touch)
    assert FakeSpeakers.level == 0.2
    assert did == [("light.hall", True, None), {"id": "switch.kettle", "on": True}]


async def test_the_screen_shows_after_the_pin_and_is_let_go(companion, app, monkeypatch):  # noqa: F811
    from io import BytesIO

    from PIL import Image

    file = BytesIO()
    Image.new("RGB", (1600, 900), "#335577").save(file, "JPEG")
    monkeypatch.setattr(PhoneControl, "take_screen", staticmethod(file.getvalue))

    def see(phone):
        phone.open("control")
        phone.page.click("#see-screen")
        phone.page.fill("#pin-answer", "2468")
        phone.page.keyboard.press("Enter")
        expect(phone.page.locator("#screen-picture")).to_have_js_property("naturalWidth", 1600)
        phone.page.click("#screen-close")
        expect(phone.page.locator("#screen-picture")).not_to_have_attribute("src", re.compile("."))

    await use(companion, USUAL, see)


async def test_a_question_and_its_answer(companion, app):  # noqa: F811
    bus = companion.manager.bus

    async def on_ask(question):
        await bus.publish("reply", {"text": "Two meetings.\n---\n| Time | What |\n|---|---|\n| 14:00 | Seminar |",
                                    "request_id": question["request_id"]})

    bus.subscribe("ask", on_ask)

    def talk(phone):
        phone.page.click("#chips button")
        phone.page.wait_for_selector("#chat .msg.jarvis table")
        assert re.search("Two meetings", phone.page.inner_text("#chat")) and phone.sticks_out() == []

    await use(companion, USUAL, talk)


async def test_private_chat_and_an_unpaired_phone(companion, app):  # noqa: F811
    loop = asyncio.get_running_loop()

    def go(phone):
        companion.manager.private = True
        phone.page.reload()
        phone.page.wait_for_selector("#private:visible")
        companion.manager.private = False
        asyncio.run_coroutine_threadsafe(companion.panel("unpair", companion.phones()[0]["id"]), loop).result(5)
        phone.page.wait_for_selector("#pair:visible")
        assert phone.page.evaluate("localStorage.getItem('jarvis-token')") is None

    await use(companion, SMALLEST, go)


def test_the_panel_on_the_pc_shows_the_steps_the_code_and_the_phones():
    from plugins.companion.qr import svg_path
    from tests.desktop_page import open_page, press

    url = "https://pc.example.ts.net:8765"
    phones = [{"id": 3, "name": "Pixel", "seen": 1798200000, "push": True}]
    ready = {"step": "ready", "text": "", "url": url, "phones": phones}
    with sync_playwright() as playwright:
        browser = chromium(playwright)
        page, errors = open_page(browser, answers={"phone": {"step": "sign_in", "text": "Sign in", "url": "", "phones": []}})
        press(page, "#your-phone-button")
        page.wait_for_selector("#phone-steps li.now")
        assert page.inner_text("#phone-steps li.now").startswith("Sign in to Tailscale")
        assert page.locator("#phone-steps li.done").count() == 1 and not page.is_visible("#phone-list-card")
        page.evaluate("answer => window.sampleAnswers.phone = answer", ready)
        page.click("text=Check again")
        page.wait_for_selector("text=Notifications on.")
        page.evaluate("answer => window.sampleAnswers.phone = answer",
                      ready | {"code": "123456", "qr": svg_path(f"{url}/#code=123456")})
        page.click("text=Show the code")
        page.wait_for_selector("#phone-code svg")
        assert "123 456" in page.inner_text("#phone-code")
        page.click("text=Disconnect")
        calls = page.evaluate("window.calls.filter(call => call[0] === 'phone').map(call => call.slice(1, 3))")
        assert calls[0] == [] and ["check", None] in calls and ["pair", None] in calls and ["unpair", 3] in calls
        assert errors == []
        browser.close()


