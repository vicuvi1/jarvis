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
GALAXY = (384, 824)  # the user's Galaxy S23 Ultra, with Jarvis on the Home Screen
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


async def use(companion, size, do, pair=True, args=(), **context):  # noqa: F811
    """Runs do(phone) in a browser next to the server."""
    code = companion.devices.new_code()
    url = f"http://{companion.client.host}:{companion.client.port}"

    def run():
        with sync_playwright() as playwright:
            phone = Phone(playwright, url, size, args, **context)
            if pair:
                phone.pair(code)
            do(phone)
            phone.browser.close()
            assert phone.errors == []

    await asyncio.to_thread(run)


async def test_every_page_fits_a_phone(companion, app, monkeypatch):  # noqa: F811
    with_a_house_and_music(app, monkeypatch)
    waiting(companion.manager)

    def look(phone):
        for size in (USUAL, GALAXY, SMALLEST):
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


async def test_an_answer_grows_while_it_is_written(companion, app):  # noqa: F811
    bus, loop, asked = companion.manager.bus, asyncio.get_running_loop(), []

    async def on_ask(question):
        asked.append(question["request_id"])
        # Before the page even has the answer to its request
        await bus.publish("reply_part", {**question, "text": "", "step": "Check today's calendar"})

    bus.subscribe("ask", on_ask)

    def tell(topic, **event):
        asyncio.run_coroutine_threadsafe(bus.publish(topic, {"request_id": asked[-1], "channel": "phone", **event}), loop).result(5)

    def talk(phone):
        chat, last = phone.page.locator("#chat"), phone.page.locator("#chat .msg.jarvis").last
        phone.page.click("#chips button")
        expect(last).to_have_text("Check today's calendar…")
        long = "Two meetings.\n---\n" + "\n".join(f"- Meeting {n}" for n in range(60))
        tell("reply_part", text=long, step="")
        expect(last.locator("li")).to_have_count(60)
        assert last.get_attribute("aria-busy") == "true" and "calendar" not in last.inner_text()
        place = "node => node.scrollHeight - node.scrollTop - node.clientHeight"
        assert chat.evaluate(place) < 2, "it follows the answer down"
        chat.evaluate("node => (node.scrollTop = 0)")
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
        expect(last).to_have_text("Two meetings.")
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
        phone.page.click("#options-button")
        expect(phone.page.locator("#options")).to_be_visible()
        phone.page.evaluate("toast('Allow notifications', true)")
        assert brightest() >= alone - 5
        phone.page.wait_for_timeout(4800)
        expect(phone.page.locator("#toast")).to_be_hidden()

    await use(companion, USUAL, go)


async def test_talking_hands_free_keeps_the_first_word(companion, app, tmp_path, monkeypatch):  # noqa: F811
    """A made-up microphone: 2 s of quiet, 1.5 s of a tone, quiet. What reaches the PC has the whole tone,
    with some quiet before it, and the answer is written in the chat."""
    import wave

    import numpy as np

    from voice.voice_note import decode

    rate, quiet = 48000, np.zeros(48000 * 2, np.int16)
    tone = (np.sin(np.arange(int(rate * 1.5)) * 2 * np.pi * 300 / rate) * 12000).astype(np.int16)
    with wave.open(str(tmp_path / "mic.wav"), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(np.concatenate([quiet, tone, quiet, quiet, quiet]).tobytes())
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
        expect(phone.page.locator("#call-bar")).to_be_visible()
        expect(phone.page.locator("#chat .msg.jarvis")).to_have_text("Ten past six.", timeout=15000)
        phone.page.click("#hang-up")
        expect(phone.page.locator("#talk-label")).to_have_text("Talk to Jarvis")

    await use(companion, USUAL, go, args=("--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                                          f"--use-file-for-fake-audio-capture={tmp_path / 'mic.wav'}%noloop"))
    loud = np.flatnonzero(np.abs(heard[0]) > 1500)
    assert loud[0] > 16000 * 0.2, "the recording began before the first word"
    assert (loud[-1] - loud[0]) / 16000 > 1.3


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
        page.click("#call")  # ended while the phone still opens the microphone
        page.wait_for_timeout(1200)
        assert page.evaluate("tracks.length") == 1 and page.evaluate(live) == 0 and not page.is_visible("#call-bar")
        page.click("#call")
        expect(page.locator("#call-bar")).to_be_visible()
        page.evaluate("wakeCall()")
        expect(page.locator("#call-state")).to_have_text("Listening…")
        page.evaluate("tracks.at(-1).stop(); wakeCall()")  # a real phone call took it
        expect(page.locator("#toast")).to_contain_text("took the microphone")
        page.click("#call")
        expect(page.locator("#call-bar")).to_be_visible()
        companion.devices.revoke()
        page.evaluate("refresh().catch(() => {})")
        expect(page.locator("#pair")).to_be_visible()
        assert page.evaluate(live) == 0 and not page.evaluate("call.on")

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
        page.click("text=Disconnect")
        calls = page.evaluate("window.calls.filter(call => call[0] === 'phone').map(call => call.slice(1, 3))")
        assert calls[0] == [] and ["check", None] in calls and ["pair", None] in calls and ["unpair", 3] in calls
        assert errors == []
        browser.close()


