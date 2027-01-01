"""The phone app's page in a real browser at phone size, against the real companion server and control layer."""
import asyncio
import re
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from core.plugin import ToolResult
from tests.desktop_page import chromium
from tests.test_companion import companion, waiting  # noqa: F401
from tests.test_first_plugins import FakeSpeakers, jarvis  # noqa: F401
from tests.test_phone_app import app  # noqa: F401
from ui.phone_control import PhoneControl

SMALLEST, USUAL = (320, 568), (390, 844)
GALAXY = (384, 824)  # the user's Galaxy S23 Ultra, with Jarvis on the Home Screen
WEB = Path(__file__).parent.parent / "plugins" / "companion" / "web"
FINGER = 44  # the smallest button, in px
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

    def __init__(self, playwright, url: str, size: tuple[int, int], args=(), **context):
        self.browser = chromium(playwright, *args)
        self.page = self.browser.new_context(viewport={"width": size[0], "height": size[1]}, has_touch=True, is_mobile=True,
                                             reduced_motion="reduce", **context).new_page()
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
        """A place, the way a finger gets there: the chat is where the page starts, the others are in the menu."""
        if tab in ("home", "chat"):
            if self.page.is_visible("#place-close"):
                self.page.click("#place-close")
            return
        self.page.click("#menu-button")
        self.page.click(f"#drawer [data-tab={tab}]")
        expect(self.page.locator(f"#tab-{tab}")).to_be_visible()

    def sticks_out(self) -> list[str]:
        """What is wider than the screen (the example questions may: they scroll), or a button too small for a finger.
        The page and whatever is open over it."""
        return self.page.evaluate("""(finger) => {
            const wrong = document.documentElement.scrollWidth > innerWidth ? ['the page scrolls sideways'] : [];
            for (const node of document.querySelectorAll(':is(#app, #pair, dialog[open]) :is(button, input, textarea, li, article, h1, h2)')) {
              const box = node.getBoundingClientRect();
              if (!box.width) continue;
              const name = node.id || node.getAttribute('aria-label') || node.textContent.slice(0, 30);
              const scrolls = node.closest('#chips, .table, .diagram, pre');
              if (!scrolls && (box.left < -1 || box.right > innerWidth + 1)) wrong.push(`${name} sticks out`);
              if (node.matches('button') && (box.height < finger || box.width < finger)) wrong.push(`${name} is ${box.width}x${box.height}`);
            }
            return wrong;
          }""", FINGER)


def wait_until(page, true: str):
    """Playwright's own wait_for_function polls with eval, which the page's security rule refuses."""
    for _ in range(200):
        if page.evaluate(true):
            return
        page.wait_for_timeout(50)
    raise AssertionError(f"never became true: {true}")


async def use(companion, size, do, pair=True, args=(), **context):  # noqa: F811
    """Runs do(phone) in a browser next to the server."""
    code = companion.devices.new_code()
    url = f"http://{companion.client.host}:{companion.client.port}"

    def run():
        with sync_playwright() as playwright:
            phone = Phone(playwright, url, size, args, **context)
            try:
                if pair:
                    phone.pair(code)
                do(phone)
            finally:  # also after a failed check: a browser left open keeps the whole run waiting
                phone.browser.close()
            assert phone.errors == []

    await asyncio.to_thread(run)


async def test_every_page_fits_a_phone(companion, app, monkeypatch):  # noqa: F811
    with_a_house_and_music(app, monkeypatch)
    waiting(companion.manager)

    def look(phone):
        for size in (USUAL, GALAXY, SMALLEST):
            phone.page.set_viewport_size({"width": size[0], "height": size[1]})
            for tab in ("chat", "control", "tasks", "files", "search", "settings"):
                phone.open(tab)
                phone.page.wait_for_timeout(250)
                assert phone.sticks_out() == [], (size, tab)
            phone.open("chat")
            for opener, layer in (("#menu-button", "#drawer"), ("#plus", "#plus-sheet"), ("#call", "#call-screen")):
                phone.page.click(opener)
                expect(phone.page.locator(layer)).to_be_visible()
                assert phone.sticks_out() == [], (size, layer)
                phone.page.keyboard.press("Escape")
                expect(phone.page.locator(layer)).to_be_hidden()
        assert "Databases seminar" in phone.page.inner_text("#today") and "4°" in phone.page.inner_text("#weather")
        assert phone.page.locator("#home-needs article").count() == 1, "what waits for a yes is on the first screen"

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


async def test_growth_is_a_card_to_read_that_stays_when_the_pc_is_gone(companion, app):  # noqa: F811
    from plugins.growth import ledger

    store = app.plugin("growth").ctx.store
    waits = ledger.open_run(store, time.time(), "candidate")
    store.execute("UPDATE runs SET state='awaiting_approval' WHERE run_id=?", (waits,))

    def read(phone):
        page = phone.page
        phone.open("tasks")
        expect(page.locator("#growth-mode")).to_have_text("Observe")
        expect(page.locator("#growth-words")).to_contain_text("While you were away")
        expect(page.locator("#growth-waiting")).to_have_text("1 waiting for you on the PC")
        expect(page.locator("#growth-synced")).to_have_text(re.compile(r"^Last synced \d"))
        assert page.locator("#growth button").count() == 1, "only the pause: what waits is answered at the PC"
        for size in (USUAL, SMALLEST):
            page.set_viewport_size({"width": size[0], "height": size[1]})
            assert phone.sticks_out() == [], size

        page.route("**/api/growth", lambda route: route.abort())
        page.evaluate("void loadGrowth()")
        expect(page.locator("#growth-synced")).to_have_text(re.compile(r"^Old report\. I can't reach your PC now\. Last synced \d"))
        expect(page.locator("#growth.old #growth-words")).to_contain_text("While you were away")
        expect(page.locator("#growth-pause")).to_be_hidden()
        page.reload()  # a page opened without the PC still has it
        expect(page.locator("#connection")).to_have_text("Connected")
        page.route("**/api/growth", lambda route: route.abort())
        phone.open("tasks")
        expect(page.locator("#growth-synced")).to_contain_text("Old report.")
        page.unroute("**/api/growth")

        page.evaluate("void loadGrowth()")
        expect(page.locator("#growth-synced")).to_have_text(re.compile(r"^Last synced"))
        page.click("#growth-pause")
        expect(page.locator("#pin-question")).to_have_text("Pause Growth until tomorrow: enter your PIN")
        page.fill("#pin-answer", "2468")
        page.click("#pin-ok")
        expect(page.locator("#growth-mode")).to_have_text("Observe · paused until tomorrow")
        expect(page.locator("#growth-pause")).to_be_hidden()

        companion.manager.private = True
        page.evaluate("void loadGrowth()")
        expect(page.locator("#growth")).to_be_hidden()
        assert page.evaluate('localStorage.getItem("jarvis-growth")') is None
        assert page.locator("#growth-words").text_content() == ""
        companion.manager.private = False

    await use(companion, USUAL, read)
    assert store.execute("SELECT state FROM runs WHERE run_id=?", (waits,)).fetchone()[0] == "awaiting_approval"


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
        expect(phone.page.locator("#start")).to_be_visible()
        phone.page.click("#chips button")
        phone.page.wait_for_selector("#chat .msg.jarvis table")
        assert re.search("Two meetings", phone.page.inner_text("#chat")) and phone.sticks_out() == []
        expect(phone.page.locator("#start")).to_be_hidden()
        expect(phone.page.locator("#chat .msg.you")).to_have_count(1)
        expect(phone.page.locator("#chat .acts")).to_have_count(1)

    await use(companion, USUAL, talk)


STEPS = [{"title": "Check today's calendar", "tool": "google__calendar_today", "detail": "", "status": "running"},
         {"title": "Search the web", "tool": "web__search", "detail": "trains to Brașov", "status": "ok",
          "sources": [{"title": f"Page {n}", "url": f"https://www.site{n}.ro/a"} for n in range(6)]}]


async def test_what_jarvis_did_for_an_answer(companion, app):  # noqa: F811
    bus, loop, asked = companion.manager.bus, asyncio.get_running_loop(), []
    bus.subscribe("ask", lambda question: asked.append(question["request_id"]) or asyncio.sleep(0))

    def tell(topic, **event):
        asyncio.run_coroutine_threadsafe(bus.publish(topic, {"request_id": asked[-1], "channel": "phone", "step": "", **event}), loop).result(5)

    def talk(phone):
        page, last = phone.page, phone.page.locator("#chat .msg.jarvis").last
        page.click("#chips button")
        expect(last).to_have_text("Thinking…")
        while not asked:
            page.wait_for_timeout(20)
        tell("reply_part", text="", steps=[STEPS[0] | {"status": "ok"}, STEPS[1] | {"status": "running", "sources": []}])
        expect(last.locator(".step-line")).to_have_text(["Checked today's calendar", "Searching the web trains to Brașov"])
        tell("reply_part", text="There are two.", steps=[STEPS[0] | {"status": "ok"}, STEPS[1]])
        expect(last.locator(".step-source:visible")).to_have_count(4)
        assert phone.sticks_out() == []
        tell("reply", text="There are two trains.\n---\n" + "\n".join(f"- Train {n}" for n in range(60)))
        expect(last.locator("summary")).to_have_text("2 steps")
        expect(last.locator(".step-line").first).to_be_hidden()
        last.locator("summary").click()
        expect(last.locator(".step-line").first).to_be_visible()
        assert last.evaluate("node => node.firstElementChild.className") == "steps", "what it did stands before what it says"

        expect(page.locator("#to-end")).to_be_visible()  # the long answer begins at the top of the screen
        page.click("#to-end")
        expect(page.locator("#to-end")).to_be_hidden()

        page.evaluate("document.querySelector('.msg.you').dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }))")
        said = page.inner_text("#chat .msg.you")
        assert page.inner_text("#said-words") == said and phone.sticks_out() == []
        page.click("#said-change")
        expect(page.locator("#said-sheet")).to_be_hidden()
        assert page.input_value("#ask") == said and page.is_visible("#send")

    await use(companion, GALAXY, talk)


async def test_an_answer_grows_while_it_is_written(companion, app):  # noqa: F811
    bus, loop, asked = companion.manager.bus, asyncio.get_running_loop(), []

    async def on_ask(question):
        asked.append(question["request_id"])
        # Before the page even has the answer to its request
        await bus.publish("reply_part", {**question, "text": "", "step": "Check today's calendar", "steps": [STEPS[0]]})

    bus.subscribe("ask", on_ask)

    def tell(topic, **event):
        asyncio.run_coroutine_threadsafe(bus.publish(topic, {"request_id": asked[-1], "channel": "phone", **event}), loop).result(5)

    def talk(phone):
        chat, last = phone.page.locator("#chat"), phone.page.locator("#chat .msg.jarvis").last
        phone.page.click("#chips button")
        expect(last).to_have_text("Checking today's calendar")
        long = "Two meetings.\n---\n" + "\n".join(f"- Meeting {n}" for n in range(60))
        tell("reply_part", text=long, step="")
        expect(last.locator("li")).to_have_count(60)
        assert last.get_attribute("aria-busy") == "true" and "calendar" not in last.inner_text()
        top = "node => node.getBoundingClientRect().top - node.parentElement.getBoundingClientRect().top"
        assert -2 < last.evaluate(top) < 80, "it follows the answer until that fills the screen"
        tell("reply_part", text="Two.\n---\n| Time | What |\n|---|---|\n| 10:00 | Call |\n| 14:00 | Sem", step="")
        expect(last.locator("tr")).to_have_count(2)
        assert "|" not in last.inner_text()
        tell("reply_part", text=long, step="")
        expect(last.locator("li")).to_have_count(60)
        chat.evaluate("node => (node.scrollTop = 0)")
        tell("reply_part", text=long + "\n- One more", step="")
        expect(last.locator("li")).to_have_count(61)
        assert chat.evaluate("node => node.scrollTop") == 0, "someone who reads the start stays there"
        tell("reply", text="Two meetings.")
        expect(last.locator(".spoken")).to_have_text("Two meetings.")
        expect(last.locator(".step-line")).to_have_text("Checked today's calendar")
        assert last.get_attribute("aria-busy") is None and chat.locator(".msg").count() == 2
        assert phone.sticks_out() == []

    await use(companion, GALAXY, talk)


IPHONE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
          "Version/18.5 Mobile/15E148 Safari/604.1")


async def test_an_iphone_is_told_to_install_it_first(companion, app):  # noqa: F811
    """The Home Screen app has its own storage there: connected in Safari, it would start unconnected."""
    def go(phone):
        code = companion.devices.new_code()
        phone.page.goto(f"{phone.url}/#code={code}")
        assert phone.page.inner_text("#install-code") == f"{code[:3]} {code[3:]}"
        assert not phone.page.is_visible("#pair-form")
        phone.page.click("#pair-here")
        phone.page.fill("#pin", "2468")
        phone.page.click("#pair-form button")
        expect(phone.page.locator("#connection")).to_have_text("Connected")

    await use(companion, USUAL, go, pair=False, user_agent=IPHONE)


async def test_scanning_again_after_the_pc_forgot_the_phone_needs_only_the_pin(companion, app):  # noqa: F811
    def go(phone):
        companion.devices.revoke()
        phone.page.goto("about:blank")
        phone.pair(companion.devices.new_code())

    await use(companion, USUAL, go)


async def test_a_switch_shows_what_it_does_even_when_an_old_look_is_on_its_way(companion, app, monkeypatch):  # noqa: F811
    with_a_house_and_music(app, monkeypatch)
    lights, hall, slow = app.plugin("lights"), {"state": "off"}, {"secs": 0}

    async def overview():
        now = [THINGS[1] | hall]
        await asyncio.sleep(slow["secs"])
        return now, ""

    async def set_light(light_id, on, brightness=None):
        hall["state"] = "on" if on else "off"
        return ToolResult("Done.")

    monkeypatch.setattr(lights, "overview", overview)
    monkeypatch.setattr(lights, "set_light", set_light)

    def go(phone):
        phone.open("control")
        switch = phone.page.locator("#house [aria-label='Hall']")
        expect(switch).to_have_attribute("aria-checked", "false")
        slow["secs"] = 0.6
        phone.page.evaluate("look()")
        phone.page.wait_for_timeout(200)
        switch.click()
        phone.page.wait_for_timeout(2000)
        expect(switch).to_have_attribute("aria-checked", "true", timeout=100)

    await use(companion, USUAL, go)


async def test_the_player_stays_right_after_the_volume_was_touched(companion, app, monkeypatch):  # noqa: F811
    with_a_house_and_music(app, monkeypatch)
    song = {"title": "Clair de Lune", "artist": "Claude Debussy", "paused": False}

    async def playing():
        return dict(song)

    monkeypatch.setattr(app.plugin("media"), "playing", playing)

    def go(phone):
        phone.open("control")
        phone.page.locator("[aria-label='Volume of the PC']").focus()
        phone.page.fill("#song", "half a na")
        phone.page.locator("[aria-label='Volume of the PC']").focus()
        song["title"] = "Arabesque"
        phone.page.evaluate("look()")
        expect(phone.page.locator("#player b")).to_have_text("Arabesque")
        assert phone.page.input_value("#song") == "half a na"

    await use(companion, USUAL, go)


async def test_private_chat_at_the_pc_shows_and_goes_by_itself(companion, app):  # noqa: F811
    def go(phone):
        companion.manager.private = True
        phone.page.evaluate("look()")
        expect(phone.page.locator("#private")).to_be_visible()
        companion.manager.private = False
        phone.page.evaluate("refreshTab()")
        expect(phone.page.locator("#private")).to_be_hidden()

    await use(companion, USUAL, go)


async def test_a_file_opens_in_the_app(companion, app, tmp_path):  # noqa: F811
    from PIL import Image

    (tmp_path / "Jarvis").mkdir()
    Image.new("RGB", (40, 30), "#335577").save(tmp_path / "Jarvis" / "Plan.png")
    (tmp_path / "Jarvis" / "Plan.docx").write_bytes(b"words")

    def go(phone):
        phone.open("files")
        phone.page.click("text=Plan.png")
        expect(phone.page.locator("#file-preview img")).to_have_js_property("naturalWidth", 40)
        phone.page.click("#file-close")
        phone.page.click("text=Plan.docx")
        phone.page.evaluate("navigator.canShare = () => false")
        with phone.page.expect_download() as saved:
            phone.page.click("#file-save")
        assert saved.value.suggested_filename == "Plan.docx"

    await use(companion, USUAL, go)


async def test_an_answer_that_was_already_drawn_is_not_shown_twice(companion, app):  # noqa: F811
    def go(phone):
        when = companion.log_chat(companion.phones()[0]["id"], "jarvis", "Two meetings.")
        phone.page.evaluate("refresh().then(drawChat)")
        expect(phone.page.locator("#chat .msg")).to_have_count(1)
        phone.page.evaluate("ts => onEvent({type: 'reply', request_id: 'x', text: 'Two meetings.', ts})", when)
        phone.page.wait_for_timeout(3300)
        expect(phone.page.locator("#chat .msg")).to_have_count(1)

    await use(companion, USUAL, go)


async def test_a_pc_that_stopped_answering_is_noticed_and_found_again(companion, app):  # noqa: F811
    """The line stays open without a word, as when the PC falls asleep; and the page still opens then."""
    def go(phone):
        page = phone.page
        page.evaluate("navigator.serviceWorker.ready.then(() => 1)")
        page.reload()
        expect(page.locator("#connection")).to_have_text("Connected")
        page.context.route("**/*", lambda route: None)  # never answered, never refused
        page.evaluate("stream.abort(); stream = null; start()")
        expect(page.locator("#lost")).to_be_visible(timeout=9000)
        page.context.unroute("**/*")
        expect(page.locator("#connection")).to_have_text("Connected", timeout=20000)
        expect(page.locator("#lost")).to_be_hidden()

    await use(companion, USUAL, go)


async def test_a_message_shows_above_an_open_window(companion, app):  # noqa: F811
    """As bright with a window open as without: not behind the dark layer under that window."""
    import io

    from PIL import Image

    def go(phone):
        def brightest():
            phone.page.wait_for_timeout(300)
            picture = phone.page.locator("#toast").screenshot()
            return max(high for _, high in Image.open(io.BytesIO(picture)).convert("RGB").getextrema())

        phone.page.evaluate("toast('Allow notifications', true)")
        alone = brightest()
        phone.page.click("#plus")
        expect(phone.page.locator("#plus-sheet")).to_be_visible()
        phone.page.evaluate("toast('Allow notifications', true)")
        assert brightest() >= alone - 5
        phone.page.wait_for_timeout(4800)
        expect(phone.page.locator("#toast")).to_be_hidden()

    await use(companion, USUAL, go)


async def test_talking_hands_free_keeps_the_first_word(companion, app, tmp_path, monkeypatch):  # noqa: F811
    """A made-up microphone: 4 s of quiet (a busy PC needs a while until "Listening"), 1.5 s of a tone, quiet. What reaches the PC has the whole tone,
    with some quiet before it, and the answer is written in the chat."""
    import wave

    import numpy as np

    from voice.voice_note import decode

    rate, quiet = 48000, np.zeros(48000 * 4, np.int16)
    tone = (np.sin(np.arange(int(rate * 1.5)) * 2 * np.pi * 300 / rate) * 12000).astype(np.int16)
    with wave.open(str(tmp_path / "mic.wav"), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(np.concatenate([quiet, tone, quiet, quiet]).tobytes())
    heard = []

    async def hear(audio):
        heard.append(decode(audio))
        return "What time is it?"

    async def on_ask(question):
        await companion.manager.bus.publish("reply", {"text": "Ten past six.", "request_id": question["request_id"]})

    monkeypatch.setattr(companion, "hear", hear)
    companion.manager.bus.subscribe("ask", on_ask)

    def go(phone):
        phone.page.click("#call")
        expect(phone.page.locator("#call-screen")).to_be_visible()
        expect(phone.page.locator("#chat .msg.jarvis")).to_have_text("Ten past six.", timeout=20000)
        expect(phone.page.locator("#call-words")).to_have_text("Ten past six.")
        phone.page.wait_for_timeout(3500)  # the event stream had its time to bring the same answer again
        expect(phone.page.locator("#chat .msg.jarvis")).to_have_count(1)
        expect(phone.page.locator("#chat .msg.you")).to_have_text("What time is it?")
        phone.page.click("#hang-up")
        expect(phone.page.locator("#call-screen")).to_be_hidden()
        assert not phone.page.evaluate("call.on") and not phone.page.is_visible("#call-bar")

    await use(companion, USUAL, go, args=("--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                                          f"--use-file-for-fake-audio-capture={tmp_path / 'mic.wav'}%noloop"))
    loud = np.flatnonzero(np.abs(heard[0]) > 1500)
    assert loud[0] > 16000 * 0.2, "the recording began before the first word"
    assert (loud[-1] - loud[0]) / 16000 > 1.3


async def test_a_loud_beginning_is_not_a_cough(companion, app):  # noqa: F811
    """One loud sound, then the sentence goes on more quietly: it is one recording, not started again."""
    def go(phone):
        page = phone.page
        page.evaluate("""() => {
          window.starts = 0;
          const listen = window.callListen;
          window.callListen = () => { window.starts += 1; listen(); };
          window.level = () => 0;
        }""")
        page.click("#call")
        wait_until(page, "call.state === 'listening'")
        page.wait_for_timeout(300)
        page.evaluate("window.level = () => 0.6")
        wait_until(page, "call.loudAt > 0")
        page.evaluate("window.level = () => 0.06")
        page.wait_for_timeout(1500)
        assert page.evaluate("window.starts") == 1 and page.evaluate("call.state") == "listening"
        assert page.evaluate("call.quietSince") == 0, "still talking"

    await use(companion, USUAL, go, args=FAKE_MICROPHONE)


SLOW_MICROPHONE = """() => {
  window.tracks = [];
  const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
  navigator.mediaDevices.getUserMedia = async (wanted) => {
    await new Promise((done) => setTimeout(done, 600));
    const stream = await real(wanted);
    window.tracks.push(...stream.getTracks());
    return stream;
  };
}"""
FAKE_MICROPHONE = ("--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream")


async def test_the_microphone_is_let_go_however_a_call_ends(companion, app):  # noqa: F811
    def go(phone):
        page = phone.page
        live = "tracks.filter((track) => track.readyState === 'live').length"
        page.evaluate(SLOW_MICROPHONE)
        page.click("#call")
        page.click("#hang-up")  # ended while the phone still opens the microphone
        page.wait_for_timeout(1200)
        assert page.evaluate("tracks.length") == 1 and page.evaluate(live) == 0
        assert not page.is_visible("#call-bar") and not page.is_visible("#call-screen")
        page.click("#call")
        expect(page.locator("#call-state")).to_have_text("Listening…")
        page.keyboard.press("Escape")  # leaving the call's screen ends the call
        expect(page.locator("#call-screen")).to_be_hidden()
        wait_until(page, "!call.on")  # the browser hides the screen first and says so a moment later
        assert page.evaluate(live) == 0
        page.click("#call")
        expect(page.locator("#call-state")).to_have_text("Listening…")
        page.click("#call-hide")  # "show the chat" keeps it, with a bar above the box
        expect(page.locator("#call-bar")).to_be_visible()
        assert page.evaluate(live) == 1 and page.evaluate("call.on")
        page.click("#call-back")
        expect(page.locator("#call-screen")).to_be_visible()
        expect(page.locator("#call-bar")).to_be_hidden()
        page.evaluate("wakeCall()")
        expect(page.locator("#call-state")).to_have_text("Listening…")
        page.evaluate("tracks.at(-1).stop(); wakeCall()")  # a real phone call took it
        expect(page.locator("#toast")).to_contain_text("took the microphone")
        expect(page.locator("#call-state")).to_have_text("Talk to Jarvis")
        page.click("#call-shape")
        expect(page.locator("#call-state")).to_have_text("Listening…")
        companion.devices.revoke()
        page.evaluate("refresh().catch(() => {})")
        expect(page.locator("#pair")).to_be_visible()
        wait_until(page, "!call.on")
        assert page.evaluate(live) == 0

    await use(companion, USUAL, go, args=FAKE_MICROPHONE)


async def test_a_photo_says_that_it_arrived_even_when_the_page_connects_again(companion, app, tmp_path):  # noqa: F811
    from PIL import Image

    Image.new("RGB", (40, 30), "#335577").save(tmp_path / "photo.png")
    taken = []

    async def take(picture):
        await asyncio.sleep(1)
        picture["problem"] = ""
        taken.append(picture["data"][:2])

    companion.manager.bus.subscribe("shared_picture", take)

    def go(phone):
        phone.open("chat")
        phone.page.set_input_files("#photo-file", tmp_path / "photo.png")
        phone.page.evaluate("stream.abort(); stream = null; start()")
        expect(phone.page.locator("#chat")).to_contain_text("I have your photo", timeout=8000)
        phone.page.evaluate("refresh().then(drawChat)")
        phone.page.wait_for_timeout(500)
        expect(phone.page.locator("#chat .msg")).to_have_count(1)
        expect(phone.page.locator("#chat img.sent-photo")).to_have_count(1)

    await use(companion, USUAL, go)
    assert taken == [b"\xff\xd8"]


async def test_a_timer_stays_on_the_page_until_a_tap(companion, app):  # noqa: F811
    def go(phone):
        phone.page.evaluate("onEvent({type: 'alert', text: 'The pasta timer is done.'})")
        phone.page.wait_for_timeout(5000)
        phone.page.click("#toast")
        expect(phone.page.locator("#toast")).to_be_hidden()

    await use(companion, USUAL, go)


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


async def test_the_menu_opens_and_closes_like_on_any_phone(companion, app):  # noqa: F811
    """The button, Escape, the back gesture, a tap beside it; and it leads to every place."""
    def go(phone):
        page, drawer = phone.page, phone.page.locator("#drawer")
        for close in (lambda: page.keyboard.press("Escape"), page.go_back, lambda: page.touchscreen.tap(380, 420),
                      lambda: page.click("#drawer-close")):
            page.click("#menu-button")
            expect(drawer).to_be_visible()
            close()
            expect(drawer).to_be_hidden()
            expect(page.locator("#app")).to_be_visible()
            assert page.evaluate("document.activeElement.id") == "menu-button", "the keyboard is back where it was"
        for tab, title in (("tasks", "Tasks"), ("control", "Control"), ("files", "Files"), ("search", "Search"), ("settings", "Settings")):
            phone.open(tab)
            expect(drawer).to_be_hidden()
            expect(page.locator("#place-title")).to_have_text(title)
        page.go_back()  # from a place, back is the chat, not the page before Jarvis
        expect(page.locator("#tab-chat")).to_be_visible()
        expect(page.locator("#connection")).to_have_text("Connected")

    await use(companion, USUAL, go)


async def test_earlier_chats_and_a_new_one(companion, app):  # noqa: F811
    def go(phone):
        page, me = phone.page, companion.phones()[0]["id"]
        companion.log_chat(me, "you", "How long does the 331 bus take?")
        companion.log_chat(me, "jarvis", "About forty minutes.")
        companion.ctx.store.execute("UPDATE chat SET ts = ts - 3600")  # an hour ago: that conversation is over
        companion.log_chat(me, "you", "What's on today?")
        companion.log_chat(me, "jarvis", "Two meetings.")
        page.evaluate("refresh().then(drawChat)")
        expect(page.locator("#chat .msg")).to_have_count(2)
        expect(page.locator("#place-title")).to_have_text("What's on today?")
        page.click("#menu-button")
        expect(page.locator("#recents button")).to_have_count(2)
        page.click("#recents button >> text=331 bus")
        expect(page.locator("#chat .msg.jarvis")).to_have_text("About forty minutes.")
        page.click("#new-chat")
        expect(page.locator("#start")).to_be_visible()
        expect(page.locator("#chat .msg")).to_have_count(0)
        page.reload()
        expect(page.locator("#connection")).to_have_text("Connected")
        expect(page.locator("#start")).to_be_visible()  # the new chat is still new after the page opens again
        page.click("#menu-button")
        expect(page.locator("#recents button")).to_have_count(2)

    await use(companion, USUAL, go)


async def test_the_plus_sheet(companion, app, tmp_path):  # noqa: F811
    from PIL import Image

    Image.new("RGB", (40, 30), "#335577").save(tmp_path / "photo.png")

    async def take(picture):
        picture["problem"] = ""

    companion.manager.bus.subscribe("shared_picture", take)

    def go(phone):
        page, sheet = phone.page, phone.page.locator("#plus-sheet")
        page.click("#plus")
        expect(sheet).to_be_visible()
        page.touchscreen.tap(195, 120)  # beside it
        expect(sheet).to_be_hidden()
        page.click("#plus")
        page.go_back()
        expect(sheet).to_be_hidden()
        page.click("#plus")
        with page.expect_file_chooser() as picker:
            page.click("#photo")
        expect(sheet).to_be_hidden()
        picker.value.set_files(tmp_path / "photo.png")
        expect(page.locator("#chat")).to_contain_text("I have your photo", timeout=8000)
        page.click("#plus")
        page.click("#plus-search")
        expect(sheet).to_be_hidden()
        expect(page.locator("#tab-search")).to_be_visible()
        assert page.evaluate("document.activeElement.id") == "knowledge-q"

    await use(companion, USUAL, go)


async def test_what_you_write_grows_the_box_and_sends(companion, app):  # noqa: F811
    asked = []

    async def on_ask(question):
        asked.append(question["text"])

    companion.manager.bus.subscribe("ask", on_ask)

    def go(phone):
        page = phone.page
        assert page.is_visible("#call") and not page.is_visible("#send")
        low = page.locator("#ask").bounding_box()["height"]
        page.fill("#ask", "Remind me to call the dentist tomorrow at nine, and tell Ana that I will be ten minutes late tonight, please")
        assert page.is_visible("#send") and not page.is_visible("#call")
        assert page.locator("#ask").bounding_box()["height"] > low
        page.click("#send")
        expect(page.locator("#chat .msg.you")).to_contain_text("Remind me to call the dentist")
        expect(page.locator("#chat .msg.waiting")).to_have_text("Thinking…")
        assert page.input_value("#ask") == "" and page.is_visible("#call")
        assert phone.sticks_out() == []

    await use(companion, USUAL, go)
    assert asked and asked[0].startswith("Remind me to call the dentist")


async def test_an_answer_with_code_is_drawn_and_the_page_stays_connected(companion, app):  # noqa: F811
    """answer.js needs copyButton: without it the whole chat stopped at "Connecting…"."""
    def go(phone):
        page = phone.page
        companion.log_chat(companion.phones()[0]["id"], "you", "Show me the loop")
        companion.log_chat(companion.phones()[0]["id"], "jarvis", "Here it is.\n---\n```python\nfor n in range(3):\n    print(n)\n```\n\n- [x] done\n- [ ] open")
        page.reload()
        expect(page.locator("#connection")).to_have_text("Connected")
        expect(page.locator("#chat .code-block pre")).to_contain_text("for n in range(3):")
        assert phone.sticks_out() == []
        assert page.locator("#chat script, #chat [onclick]").count() == 0

    await use(companion, USUAL, go)


async def test_text_from_outside_is_never_html(companion, app):  # noqa: F811
    def go(phone):
        page, me = phone.page, companion.phones()[0]["id"]
        bad = '<img src=x onerror="window.hit = 1"><b>bold</b>'
        companion.log_chat(me, "you", bad)
        companion.log_chat(me, "jarvis", f"{bad}\n---\n| a | b |\n|---|---|\n| {bad} | 1 |")
        page.evaluate("refresh().then(drawChat)")
        expect(page.locator("#chat .msg.you")).to_have_text(bad)
        page.click("#menu-button")
        expect(page.locator("#recents button")).to_have_text(bad)
        assert page.locator("#chat img, #chat b, #recents img, #bar img").count() == 0
        assert page.evaluate("window.hit") is None

    await use(companion, USUAL, go)
    for script in WEB.glob("*.js"):
        assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write", script.read_text(encoding="utf-8")), script.name


async def test_a_link_that_asks_for_a_call_shows_one_button(companion, app):  # noqa: F811
    """Telegram's /call opens "?tab=chat&call=1". Sound and microphone need a tap, so the call's screen opens with
    its one button, also when this browser has to be connected first."""
    def go(phone):
        page = phone.page
        page.goto(f"{phone.url}/?tab=chat&call=1")
        expect(page.locator("#pair")).to_be_visible()
        page.fill("#code", companion.devices.new_code())
        page.fill("#pin", "2468")
        page.click("#pair-form button")
        for again in (False, True):
            if again:
                page.wait_for_timeout(300)  # the step back that closing the call's screen took
                page.goto(f"{phone.url}/?tab=chat&call=1")
            expect(page.locator("#call-screen")).to_be_visible()
            expect(page.locator("#call-state")).to_have_text("Talk to Jarvis")
            box = page.locator("#call-shape").bounding_box()
            assert box["width"] >= 150 and box["height"] >= 150
            assert not page.evaluate("call.on") and "call=1" not in page.url
            page.click("#call-shape")
            expect(page.locator("#call-state")).to_have_text("Listening…")
            assert page.evaluate("call.context.state") == "running"
            page.click("#hang-up")
            expect(page.locator("#call-screen")).to_be_hidden()

    await use(companion, USUAL, go, pair=False, args=FAKE_MICROPHONE)


FAKE_SOCKET = """() => {
  window.sockets = [];
  window.WebSocket = class {
    static OPEN = 1;
    constructor() { this.readyState = 1; this.sent = []; sockets.push(this); setTimeout(() => this.onopen?.(), 0); }
    send(data) { this.sent.push(data); }
    close() { this.readyState = 3; }
    say(message) { this.onmessage({ data: JSON.stringify(message) }); }
    drop() { this.readyState = 3; this.onclose?.(); }
  };
  window.spoken = [];
  const real = window.callSpeak;
  window.callSpeak = (text) => { spoken.push(text); return real(text); };
}"""


async def test_a_call_shows_each_answer_once_and_speaks_the_late_ones(companion, app):  # noqa: F811
    """The call's socket, played by the test: an answer that also comes on the event stream, one that comes
    after the socket's wait, and one whose socket dropped while Jarvis thought."""
    def go(phone):
        page = phone.page
        answers, waiting_line = page.locator("#chat .msg.jarvis:not(.waiting)"), page.locator("#chat .msg.waiting")
        page.evaluate(FAKE_SOCKET)
        page.click("#call")
        expect(page.locator("#call-state")).to_have_text("Listening…")
        wait_until(page, "sockets.length === 1 && call.ws === sockets[0]")

        page.evaluate("sendCallSentence(new Blob(['one']))")
        page.evaluate("""() => {
          sockets[0].say({ type: 'transcript', text: 'What time is it?' });
          sockets[0].say({ type: 'asked', request_id: 'r1' });
          sockets[0].say({ type: 'reply_text', request_id: 'r1', text: 'Ten past six.' });
          sockets[0].say({ type: 'audio_end', has_audio: false });
          onEvent({ type: 'reply', request_id: 'r1', text: 'Ten past six.' });
        }""")
        page.wait_for_timeout(3300)
        expect(answers).to_have_count(1)
        assert page.evaluate("spoken") == [], "the socket's own answer isn't read a second time"

        page.evaluate("sendCallSentence(new Blob(['two']))")
        page.evaluate("""() => {
          sockets[0].say({ type: 'asked', request_id: 'r2' });
          sockets[0].say({ type: 'late', request_id: 'r2' });
          sockets[0].say({ type: 'status', state: 'listening' });
        }""")
        expect(waiting_line).to_have_text("Still working on it…")
        expect(page.locator("#call-state")).to_have_text("Listening…")
        page.evaluate("onEvent({ type: 'reply', request_id: 'r2', text: 'The report is ready.' })")
        expect(answers).to_have_count(2)
        expect(page.locator("#call-words")).to_have_text("The report is ready.")
        assert page.evaluate("spoken") == ["The report is ready."]

        page.evaluate("sockets[0].openedAt = Date.now() - 60000; sendCallSentence(new Blob(['three']))")
        page.evaluate("sockets[0].say({ type: 'asked', request_id: 'r3' }); sockets[0].drop()")
        expect(waiting_line).to_have_text("Thinking…")
        wait_until(page, "sockets.length === 2 && call.ws === sockets[1]")  # the next sentence has a socket again
        page.evaluate("onEvent({ type: 'reply', request_id: 'r3', text: 'Still here.' })")
        expect(answers).to_have_count(3)
        assert page.evaluate("spoken") == ["The report is ready.", "Still here."]

        page.evaluate("sendCallSentence(new Blob(['four']))")  # a PC that never says the request's id
        page.evaluate("sockets[1].drop()")
        page.evaluate("onEvent({ type: 'reply', request_id: 'r4', text: 'And this one.' })")
        expect(answers).to_have_count(4)
        expect(waiting_line).to_have_count(0)
        assert page.evaluate("spoken").pop() == "And this one."
        page.click("#hang-up")

    await use(companion, USUAL, go, args=FAKE_MICROPHONE)


def half_a_second_of_mp3() -> bytes:
    import io

    import av
    import numpy as np
    out = io.BytesIO()
    with av.open(out, "w", format="mp3") as file:
        stream = file.add_stream("mp3", rate=24000, layout="mono")
        frame = av.AudioFrame.from_ndarray(np.zeros((1, 12000), np.int16), format="s16", layout="mono")
        frame.sample_rate = 24000
        for packet in [*stream.encode(frame), *stream.encode(None)]:
            file.mux(packet)
    return out.getvalue()


async def test_a_whole_call_between_the_real_page_and_the_real_server(companion, app, monkeypatch):  # noqa: F811
    """Nothing of the connection is pretended: only the words heard, the answer and its sound are."""
    async def hear(audio):
        assert audio
        return "What time is it?"

    async def speak(text, language=""):
        return half_a_second_of_mp3()

    async def answer(event):
        await companion.ctx.bus.publish("reply", {"request_id": event["request_id"], "channel": "phone", "text": "Ten past six."})

    monkeypatch.setattr(companion, "hear", hear)
    monkeypatch.setattr(companion, "speak", speak)
    stop = companion.ctx.bus.subscribe("ask", answer, background=True)

    def go(phone):
        page = phone.page
        page.click("#call")
        expect(page.locator("#call-state")).to_have_text("Listening…")
        wait_until(page, "call.ws?.readyState === WebSocket.OPEN")
        page.evaluate("""() => {
          const real = callState;
          callState = (state, words) => { document.body.dataset.states += ` ${state}`; real(state, words); };
        }""")
        for count in (1, 2):
            page.evaluate("document.body.dataset.states = ''; callState('thinking', ''); endRecording(false); sendCallSentence(new Blob(['a sentence']))")
            expect(page.locator("#chat .msg.jarvis:not(.waiting)")).to_have_count(count)
            expect(page.locator("body")).to_have_attribute("data-states", " thinking speaking listening")
        page.wait_for_timeout(500)
        assert page.locator("#chat .msg.you").all_inner_texts() == ["What time is it?"] * 2
        assert page.locator("#chat .msg.jarvis").all_inner_texts() == ["Ten past six."] * 2
        page.click("#hang-up")
        assert page.evaluate("!call.on && !call.ws")

    try:
        await use(companion, USUAL, go, args=(*FAKE_MICROPHONE, "--autoplay-policy=no-user-gesture-required"))
    finally:
        stop()


async def test_links_shared_text_the_return_key_and_disconnecting(companion, app, monkeypatch):  # noqa: F811
    asked = []

    async def speak(text, language=""):
        await asyncio.sleep(3)  # long enough to see that it reads
        return b""

    monkeypatch.setattr(companion, "speak", speak)

    async def on_ask(question):
        asked.append(question["text"])
        await companion.manager.bus.publish("reply", {"text": "Done.", "request_id": question["request_id"]})

    companion.manager.bus.subscribe("ask", on_ask)

    def go(phone):
        page = phone.page
        page.goto(f"{phone.url}/?tab=control")  # a notification or the home screen's shortcut
        expect(page.locator("#tab-control")).to_be_visible()
        page.goto(f"{phone.url}/?text=Read+this&url=https%3A%2F%2Fexample.org%2Fa")  # "Share" in another app
        expect(page.locator("#ask")).to_have_value("Read this https://example.org/a")
        page.wait_for_timeout(500)
        assert asked == [], "shared text is only filled in"
        page.fill("#ask", "What time is it?")
        page.press("#ask", "Enter")
        expect(page.locator("#chat .msg.jarvis")).to_have_text("Done.")
        read = page.locator("#chat .acts [aria-label='Read aloud']")
        read.click()
        expect(read).to_have_class(re.compile("did"))
        read.click()
        expect(read).not_to_have_class(re.compile("did"))
        phone.open("settings")
        expect(page.locator("#fact-name")).to_have_text("My phone")
        page.click("#enter-switch")
        phone.open("chat")
        page.fill("#ask", "one")
        page.press("#ask", "Enter")
        page.keyboard.type("two")
        expect(page.locator("#ask")).to_have_value("one\ntwo")
        phone.open("settings")
        page.click("#disconnect")
        expect(page.locator("#sure")).to_be_visible()
        page.click("#sure-no")
        expect(page.locator("#sure")).to_be_hidden()
        assert page.evaluate("localStorage.getItem('jarvis-token')")
        page.click("#disconnect")
        page.click("#sure-yes")
        expect(page.locator("#pair")).to_be_visible()
        assert page.evaluate("localStorage.getItem('jarvis-token')") is None

    await use(companion, USUAL, go)
    assert asked == ["What time is it?"]
    assert companion.phones() == []


async def test_light_and_dark_follow_the_phone_or_the_choice_in_settings(companion, app):  # noqa: F811
    def go(phone):
        page = phone.page
        theme = "document.documentElement.dataset.theme"
        ground = "getComputedStyle(document.body).backgroundColor"
        assert page.evaluate(theme) == "dark" and page.evaluate(ground) == "rgb(19, 20, 28)"
        page.emulate_media(color_scheme="light")
        expect(page.locator("html")).to_have_attribute("data-theme", "light")
        assert page.evaluate(ground) == "rgb(253, 253, 255)"
        assert page.get_attribute("meta[name=theme-color]", "content") == "#fdfdff"
        phone.open("settings")
        page.click("#theme-choice [data-theme=dark]")
        assert page.evaluate(theme) == "dark"
        expect(page.locator("#theme-choice [data-theme=dark]")).to_have_attribute("aria-pressed", "true")
        page.click("#size-choice [data-size=larger]")
        assert phone.sticks_out() == []
        page.reload()
        expect(page.locator("#connection")).to_have_text("Connected")
        assert page.evaluate(theme) == "dark" and page.evaluate("document.documentElement.dataset.size") == "larger"
        for tab in ("chat", "control", "tasks", "settings"):
            phone.open(tab)
            assert phone.sticks_out() == [], f"{tab} with the biggest text"
        page.click("#theme-choice [data-theme=auto]")
        assert page.evaluate(theme) == "light"
        assert phone.sticks_out() == []

    await use(companion, USUAL, go, color_scheme="dark")


def tokens(theme: str) -> dict[str, str]:
    """The phone's colours of one theme, by name (app.css)."""
    css = (WEB / "app.css").read_text(encoding="utf-8")
    light = re.search(r":root \{(.*?)\n\}", css, re.DOTALL).group(1)
    dark = re.search(r':root\[data-theme="dark"\] \{(.*?)\n\}', css, re.DOTALL).group(1)
    found = dict(re.findall(r"(--[\w-]+): (#[0-9a-f]{6});", light))
    return found | dict(re.findall(r"(--[\w-]+): (#[0-9a-f]{6});", dark)) if theme == "dark" else found


def contrast(one: str, other: str) -> float:
    def light(colour: str) -> float:
        parts = [int(colour[at:at + 2], 16) / 255 for at in (1, 3, 5)]
        red, green, blue = (part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4 for part in parts)
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue

    high, low = sorted((light(one), light(other)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_the_phones_colours_can_be_read_in_light_and_dark():
    words = ("--text", "--soft", "--muted", "--faint", "--accent", "--success", "--warning", "--danger",
             "--listening", "--thinking", "--speaking")
    for theme in ("light", "dark"):
        colours = tokens(theme)
        for ground in ("--bg", "--surface-1", "--surface-2", "--surface-3"):
            for word in words:
                assert contrast(colours[word], colours[ground]) >= 4.5, (theme, word, ground)
        assert contrast(colours["--ink"], colours["--accent"]) >= 4.5, theme
        assert contrast(colours["--bg"], colours["--text"]) >= 4.5, theme  # the round button: paper on ink
        assert f'{theme}: "{colours["--bg"]}"' in (WEB / "theme.js").read_text(encoding="utf-8")


def test_every_file_of_the_page_is_served_and_kept_for_offline():
    from plugins.companion.server import SHARED, STATIC

    worker = (WEB / "sw.js").read_text(encoding="utf-8")
    kept = set(re.findall(r'"(/[^"]*)"', re.search(r"const SHELL = \[(.*?)\];", worker, re.DOTALL).group(1)))
    page = (WEB / "index.html").read_text(encoding="utf-8") + (WEB / "app.css").read_text(encoding="utf-8")
    used = set(re.findall(r'(?:src|href)="(/[^"#]+)"', page)) | set(re.findall(r'url\("(/[^"]+)"\)', page))
    used.remove("/Jarvis.apk")  # the Android app: downloaded, never kept
    assert used and used <= kept, "sw.js keeps every file the page loads"
    assert kept <= set(STATIC) | set(SHARED), "and the server hands each of them out"
    for name, _ in STATIC.values():
        assert (WEB / name).is_file(), name
    assert "Open Font License" in (WEB / "fonts" / "OFL.txt").read_text(encoding="utf-8")
    assert not re.search(r"https?://(?!www\.w3\.org)", page), "nothing is loaded from outside"


async def test_one_tap_installs_it(companion, app):  # noqa: F811
    """Chromium's own question can't be answered in a test, so the page gets a pretend event."""
    offer = """() => { const event = new Event('beforeinstallprompt', {cancelable: true});
                       event.prompt = () => { window.prompted = true; }; dispatchEvent(event); return event.defaultPrevented; }"""

    def go(phone):
        page = phone.page
        assert not page.is_visible("#install")
        assert page.evaluate(offer) and page.is_visible("#install") and phone.sticks_out() == []
        page.click("#install-now")
        assert page.evaluate("window.prompted") and not page.is_visible("#install")
        page.evaluate(offer)
        page.click("#install-later")
        page.evaluate(offer)
        assert not page.is_visible("#install"), "not now means it doesn't ask again"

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
                      ready | {"get": "https://tailscale.com/download", "qr": svg_path("https://tailscale.com/download")})
        page.click("text=Get Tailscale on the phone")
        page.wait_for_selector("#phone-code svg")
        assert "tailscale.com/download" in page.inner_text("#phone-code") and "enter" not in page.inner_text("#phone-code")
        page.evaluate("answer => window.sampleAnswers.phone = answer",
                      ready | {"code": "123456", "qr": svg_path(f"{url}/#code=123456")})
        page.click("text=Show Jarvis's code")
        page.wait_for_selector("#phone-code svg")
        expect(page.locator("#phone-code")).to_contain_text("123 456")
        page.evaluate("answer => window.sampleAnswers.phone = answer", ready | {"ringing": True})
        page.click("#phone-call")
        expect(page.locator("#phone-rang")).to_have_text("Your phone is ringing…")
        page.evaluate("answer => window.sampleAnswers.phone = answer", ready | {"rang": "missed"})
        expect(page.locator("#phone-rang")).to_contain_text("Nobody answered")
        page.evaluate("answer => window.sampleAnswers.phone = answer", ready | {"calls": [
            {"ok": True, "text": "The page answers.", "fix": ""}, {"ok": False, "text": "The firewall blocks Jarvis.", "fix": "unblock"},
            {"ok": None, "text": "Pixel doesn't answer now.", "fix": ""}]})
        page.click("#phone-check-calls")
        expect(page.locator("#phone-checks li")).to_have_count(3)
        assert [mark.get_attribute("aria-label") for mark in page.locator("#phone-checks i").all()] == ["Works", "Doesn't work", "Not sure"]
        page.click("text=Let my devices in")
        page.click("text=Disconnect")
        calls = page.evaluate("window.calls.filter(call => call[0] === 'phone').map(call => call.slice(1, 3))")
        assert calls[0] == [] and ["check", None] in calls and ["pair", None] in calls and ["unpair", 3] in calls
        assert ["call", None] in calls and ["calls", None] in calls and ["unblock", None] in calls
        assert errors == []
        browser.close()




async def test_design_choices_survive_reloading_the_phone(companion, app):  # noqa: F811
    def choose(phone):
        page = phone.page
        for scene in ("orbit", "dawn", "ink", "focus"):
            phone.open("settings")
            page.click(f"#scene-choice [data-scene={scene}]")
            phone.open("chat")
            if scene in ("orbit", "ink"):
                page.reload()
                expect(page.locator("#connection")).to_have_text("Connected")
            assert page.get_attribute("html", "data-scene") == scene
            assert page.locator("#voice-wave").is_visible() == (scene in ("focus", "ink"))
            assert page.locator("#voice-scene").is_visible() == (scene in ("orbit", "dawn"))
            assert not phone.sticks_out()
    await use(companion, SMALLEST, choose)


async def test_a_page_that_lost_a_file_on_the_way_opens_again(companion, app):  # noqa: F811
    """The network changed while the page came in: it stayed empty until somebody loaded it again."""
    def look(phone):
        lost = []

        def lose(times):
            def answer(route):
                if len(lost) >= times:
                    return route.continue_()
                lost.append(route.request.url)
                route.abort("internetdisconnected")
            phone.page.unroute("**/phone.js")
            phone.page.route("**/phone.js", answer)

        lose(2)
        phone.page.goto(f"{phone.url}/#code=123456")
        expect(phone.page.locator("#pin")).to_be_visible()
        assert len(lost) == 2 and phone.page.input_value("#code") == "123456", "the code from the QR code is still there"
        assert phone.page.evaluate("sessionStorage.getItem('jarvis-again')") is None
        lost.clear()
        lose(99)
        phone.page.goto(f"{phone.url}/?again")
        phone.page.wait_for_timeout(6000)
        assert len(lost) == 4, "three more tries, then it stops"
        phone.errors.clear()  # the scripts after the lost one complain, of course

    await use(companion, USUAL, look, pair=False, service_workers="block")


async def test_a_place_says_what_is_going_on_before_the_pc_answers(companion, app):  # noqa: F811
    """No empty headings: a list waits with a word, and a search that failed says so where its answer would be."""
    def go(phone):
        page = phone.page
        page.evaluate("navigator.serviceWorker.ready.then(() => 1)")
        page.reload()
        expect(page.locator("#connection")).to_have_text("Connected")
        page.context.route("**/api/**", lambda route: None)  # the PC never answers
        page.reload()
        for tab, place in (("tasks", "#jobs"), ("files", "#files"), ("control", "#protocols")):
            phone.open(tab)
            expect(page.locator(place)).to_have_text("One moment…")
        page.context.unroute("**/api/**")
        page.context.route("**/api/knowledge**", lambda route: route.abort())
        expect(page.locator("#connection")).to_have_text("Connected", timeout=20000)
        phone.open("tasks")
        expect(page.locator("#jobs")).to_contain_text("No background tasks")
        phone.open("search")
        page.fill("#knowledge-q", "exam")
        page.click("#knowledge-go")
        expect(page.locator("#knowledge-results")).to_contain_text("The search didn't work.")
        expect(page.locator("#knowledge-go")).to_be_enabled()

    await use(companion, USUAL, go)
