"""The phone page inside the Android app (android/): the app holds the live line and the page only shows it.
The seam is plugins/companion/web/in-app.js; a stand-in here plays the app. In a browser nothing changes,
which the other phone tests show."""
import asyncio

from playwright.sync_api import expect, sync_playwright

from plugins.companion import phone_app
from tests.test_companion import companion  # noqa: F401
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_phone_app import app  # noqa: F401
from tests.test_phone_page import FAKE_MICROPHONE, GALAXY, Phone, use

# What the app puts into the page: window.jarvisApp. The stand-in answers like the app and notes what it was told.
THE_APP = """() => {
  window.told = [];
  window.microphones = 0;
  window.theApp = { allowsMicrophone: true, refuses: null, connects: true, version: "0.9.8", can: [], allowsNotices: true,
                    ...JSON.parse(sessionStorage.getItem("the-app") || "{}") };
  const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
  navigator.mediaDevices.getUserMedia = (wanted) => { microphones += 1; return real(wanted); };
  window.jarvisApp = {
    onmessage: null,
    say(message) { this.onmessage({ data: JSON.stringify(message) }); },
    postMessage(text) {
      const message = JSON.parse(text);
      told.push(message);
      const answer = (reply) => setTimeout(() => this.say(reply), 20);
      if (message.do === "microphone") answer({ type: "microphone", ok: theApp.allowsMicrophone });
      if (message.do === "version" && theApp.version) answer({ type: "version", version: theApp.version, can: theApp.can });
      if (message.do === "ring") answer({ type: "ring", on: message.on && theApp.allowsNotices });
      if (message.do === "listens") answer({ type: "listens", on: sessionStorage.getItem("app-listens") === "yes" });
      if (message.do === "open" && theApp.refuses) answer({ type: "open", ok: false, ...theApp.refuses });
      else if (message.do === "open") {
        if (message.byName) sessionStorage.setItem("app-listens", "yes");
        if (theApp.connects) answer({ type: "open", ok: true });
      }
      if (message.do === "close") sessionStorage.removeItem("app-listens");
    },
  };
}"""
DID = "told.map((message) => message.do)"


async def in_the_app(companion, do):  # noqa: F811
    """Runs do(phone) with the page inside the stand-in app, paired."""
    code = companion.devices.new_code()
    url = f"http://{companion.client.host}:{companion.client.port}"

    def run():
        with sync_playwright() as playwright:
            phone = Phone(playwright, url, GALAXY, FAKE_MICROPHONE)
            phone.page.add_init_script(f"({THE_APP})()")
            phone.pair(code)
            do(phone)
            phone.browser.close()
            assert phone.errors == []

    await asyncio.to_thread(run)


async def test_the_app_holds_the_line_and_the_page_shows_it(companion, app):  # noqa: F811
    def go(phone):
        page = phone.page
        page.click("#listen")
        expect(page.locator("#call-state")).to_have_text("Connecting to your PC…")
        expect(page.locator("#call-words")).to_contain_text("with the screen off")
        opened = page.evaluate("told.find((message) => message.do === 'open')")
        assert opened["byName"] is True and opened["token"] == page.evaluate("token")
        assert page.evaluate(DID).index("microphone") < page.evaluate(DID).index("open")
        assert page.evaluate("microphones") == 0, "the app has the microphone, not the page"
        assert {"do": "look", "dark": True} in page.evaluate("told"), "the listening screen is almost black"
        page.evaluate("jarvisApp.say({ type: 'state', state: 'waiting' })")
        expect(page.locator("#call-state")).to_have_text("Say “Jarvis” and what you want")
        page.evaluate("jarvisApp.say({ type: 'state', state: 'calling', words: 'Paused while your phone is in a call' })")
        expect(page.locator("#call-state")).to_have_text("Paused while your phone is in a call")
        assert page.get_attribute("#call-shape", "data-state") == "calling"
        page.evaluate("jarvisApp.say({ type: 'heard', text: 'What time is it?', request_id: 'r1' })")
        expect(page.locator("#chat .msg.you")).to_have_text("What time is it?")
        expect(page.locator("#chat .msg.waiting")).to_have_count(1)
        page.evaluate("jarvisApp.say({ type: 'level', level: 0.05 })")
        page.evaluate("jarvisApp.say({ type: 'state', state: 'speaking' })")
        page.click("#call-shape")
        assert page.evaluate("told.at(-1)") == {"do": "quiet"}
        assert phone.sticks_out() == []
        page.click("#hang-up")
        expect(page.locator("#call-screen")).to_be_hidden()
        page.wait_for_function("() => told.at(-1).do === 'look' && !told.at(-1).dark")  # the status bar is the theme's again
        assert page.evaluate(DID)[-2] == "close"
        assert not page.evaluate("call.on")

    await in_the_app(companion, go)


async def test_stop_in_the_notification_is_the_end_also_for_a_page_that_opens_later(companion, app):  # noqa: F811
    def go(phone):
        page = phone.page
        page.click("#listen")
        expect(page.locator("#call-state")).to_have_text("Connecting to your PC…")
        page.reload()  # the app's window was closed and opened again: the app still listens
        expect(page.locator("#call-screen")).to_be_visible()
        page.wait_for_function("() => told.some((message) => message.do === 'open')")
        assert page.evaluate(DID).count("open") == 1 and page.inner_text("#hang-up") == "Stop listening"
        page.evaluate("jarvisApp.say({ type: 'ended' })")  # "Stop listening" in the notification
        expect(page.locator("#call-screen")).to_be_hidden()
        assert not page.evaluate("call.on")
        page.wait_for_function("() => !history.state?.over")  # the closed screen's step back in the history is done
        page.evaluate("localStorage.setItem('jarvis-listen', 'on'); sessionStorage.removeItem('app-listens')")
        page.reload()  # it was stopped while the page was closed: what the page remembers doesn't count
        expect(page.locator("#connection")).to_have_text("Connected")
        page.wait_for_timeout(300)
        assert "open" not in page.evaluate(DID) and not page.evaluate("call.on")
        assert not page.is_visible("#call-screen")

    await in_the_app(companion, go)


async def test_hanging_up_while_it_still_connects_lets_go_of_the_microphone(companion, app):  # noqa: F811
    def go(phone):
        page = phone.page
        page.evaluate("theApp.connects = false")
        page.click("#call")
        expect(page.locator("#call-state")).to_have_text("Calling Jarvis…")
        page.wait_for_function("() => told.some((message) => message.do === 'open')")
        page.click("#hang-up")
        expect(page.locator("#call-screen")).to_be_hidden()
        assert "close" in page.evaluate(DID) and not page.evaluate("call.on")

        page.evaluate("theApp.connects = true; told.length = 0")
        page.click("#call")  # the next call is not ended by what is left of the one before
        page.wait_for_function("() => Boolean(call.live)")
        assert "close" not in page.evaluate(DID) and page.evaluate("call.on")

    await in_the_app(companion, go)


async def test_without_the_permission_nothing_starts_and_without_a_live_line_the_page_takes_turns(companion, app):  # noqa: F811
    def go(phone):
        page = phone.page
        page.evaluate("theApp.allowsMicrophone = false")
        page.click("#listen")
        expect(page.locator("#toast")).to_contain_text("Allow the microphone")
        assert not page.evaluate("call.on") and "open" not in page.evaluate(DID)
        page.keyboard.press("Escape")
        expect(page.locator("#call-screen")).to_be_hidden()
        page.evaluate("theApp.allowsMicrophone = true; theApp.refuses = { status: 503, error: 'Jarvis can’t take a live call now.' }")
        page.click("#call")  # a call, and Jarvis has no live line (the hub): one sentence, then its answer
        expect(page.locator("#call-state")).to_have_text("Listening…")
        expect(page.locator("#toast")).to_contain_text("this call takes turns")  # the change of mode is said
        assert page.evaluate("call.mode") == "turns"
        assert page.evaluate("microphones") == 1 and page.evaluate("Boolean(call.meter && call.recorder)")
        assert page.evaluate("told.find((message) => message.do === 'open').byName") is False
        page.click("#hang-up")
        expect(page.locator("#call-screen")).to_be_hidden()
        page.evaluate("theApp.refuses = { status: 403, error: 'Private chat is on at the PC.' }")
        page.click("#call")
        expect(page.locator("#toast")).to_contain_text("Private chat is on")
        assert not page.evaluate("call.on")

    await in_the_app(companion, go)


async def test_the_page_keeps_clear_of_the_phones_bars_and_tells_the_app_its_look(companion, app):  # noqa: F811
    def go(phone):
        page = phone.page
        assert page.evaluate("told[0]") == {"do": "look", "dark": False}, "before anything is drawn"
        bar = "parseFloat(getComputedStyle($('bar')).paddingTop)"
        dock = "parseFloat(getComputedStyle($('dock')).paddingBottom)"
        before = page.evaluate(bar), page.evaluate(dock)
        page.evaluate("jarvisApp.say({ type: 'insets', top: 41, right: 0, bottom: 24, left: 0 })")
        assert (page.evaluate(bar), page.evaluate(dock)) == (before[0] + 41, before[1] + 24)
        assert phone.sticks_out() == []
        phone.open("settings")
        page.click("#theme-choice [data-theme=dark]")
        assert page.evaluate("told.at(-1)") == {"do": "look", "dark": True}
        assert not page.is_visible("#install-note") and page.inner_text("#push-note") == "Update the Jarvis app first."
        assert not page.is_visible("#lost button")
        page.evaluate("$('lost').hidden = false")  # the PC can't be reached
        page.click("#lost button")
        assert page.evaluate("told.at(-1)") == {"do": "tailscale"} and phone.sticks_out() == []
        page.evaluate("$('lost').hidden = true")
        page.evaluate("jarvisApp.say({ type: 'toast', text: 'Saved in Downloads.' })")
        expect(page.locator("#toast")).to_have_text("Saved in Downloads.")

    await in_the_app(companion, go)


async def test_a_file_is_saved_by_the_app_and_leaving_tells_it(companion, app, tmp_path):  # noqa: F811
    (tmp_path / "Jarvis").mkdir(exist_ok=True)
    (tmp_path / "Jarvis" / "Trip.txt").write_text("Friday", encoding="utf-8")

    def go(phone):
        page = phone.page
        phone.open("files")
        page.click("#files .open")
        expect(page.locator("#file-dialog")).to_be_visible()
        page.click("#file-save")
        saved = page.evaluate("told.at(-1)")
        assert saved == {"do": "save", "id": companion.files()[0]["id"], "name": "Trip.txt", "token": page.evaluate("token")}
        page.click("#file-close")
        expect(page.locator("#file-dialog")).to_be_hidden()
        companion.devices.revoke()  # the PC forgot this phone
        page.evaluate("refresh().catch(() => {})")
        expect(page.locator("#pair")).to_be_visible()
        assert page.evaluate("told.at(-1)") == {"do": "forget"}
        page.evaluate("jarvisApp.say({ type: 'unpaired' })")
        expect(page.locator("#pair")).to_be_visible()

    await in_the_app(companion, go)


def with_app(monkeypatch, folder, *versions):
    """The Android app that came with this Jarvis."""
    (folder / "phone").mkdir()
    for version in versions:
        (folder / "phone" / f"Jarvis-{version}.apk").write_bytes(f"app {version}".encode())
    monkeypatch.setattr(phone_app, "FOLDER", folder / "phone")


async def test_a_newer_app_is_offered_and_a_tap_updates_it(companion, app, tmp_path, monkeypatch):  # noqa: F811
    with_app(monkeypatch, tmp_path, "0.9.9", "0.9.10")

    def go(phone):
        page = phone.page
        card, words = page.locator("#app-update"), page.locator("#app-update-words")
        expect(card).to_be_visible()
        expect(card).to_contain_text("New update ready")
        expect(words).to_have_text("Jarvis 0.9.10 for this phone.")
        assert phone.sticks_out() == []
        page.click("#app-update-later")
        expect(card).to_be_hidden()
        page.reload()  # "Later" holds for this version, and Settings still has it
        expect(page.locator("#connection")).to_have_text("Connected")
        phone.open("settings")
        expect(page.locator("#app-option-words")).to_have_text("You have 0.9.8. 0.9.10 is ready.")
        assert not card.is_visible() and phone.sticks_out() == []
        page.click("#app-option-now")
        assert page.evaluate("told.at(-1)") == {"do": "update"}
        phone.open("chat")
        page.evaluate("jarvisApp.say({ type: 'update', percent: 40, over: false, problem: '' })")
        expect(words).to_have_text("Getting it from your PC, 40 %")
        assert not page.is_visible("#app-update-now")
        page.evaluate("jarvisApp.say({ type: 'update', percent: 100, over: false, problem: '' })")
        expect(words).to_contain_text("If Android asks, tap Update")
        page.evaluate("localStorage.removeItem('jarvis-app-later')")
        page.evaluate("jarvisApp.say({ type: 'update', percent: 0, over: true, problem: 'Your phone blocked the update.' })")
        expect(page.locator("#toast")).to_have_text("Your phone blocked the update.")
        expect(card).to_contain_text("New update ready")  # and it can be tried again
        page.click("#app-update-now")
        assert page.evaluate("told.at(-1)") == {"do": "update"}

    await in_the_app(companion, go)


async def test_the_newest_app_offers_nothing(companion, app, tmp_path, monkeypatch):  # noqa: F811
    with_app(monkeypatch, tmp_path, "0.9.8")

    def go(phone):
        page = phone.page
        phone.open("settings")
        expect(page.locator("#app-option-words")).to_have_text("Version 0.9.8, the newest one for your PC.")
        assert not page.is_visible("#app-option-now") and not page.is_visible("#app-update")

    await in_the_app(companion, go)


async def test_an_android_browser_gets_the_app_before_it_is_paired(companion, app, tmp_path, monkeypatch):  # noqa: F811
    with_app(monkeypatch, tmp_path, "0.9.8")

    def go(phone):
        page = phone.page
        page.goto(f"{phone.url}/#code=123456")
        expect(page.locator("#get-app")).to_be_visible()
        assert not page.is_visible("#pair-form") and phone.sticks_out() == []
        with page.expect_download() as got:
            page.click("#get-app")
        assert got.value.suggested_filename == "Jarvis-0.9.8.apk"
        page.click("#in-browser")
        expect(page.locator("#pin")).to_be_visible()
        assert not page.is_visible("#get-app") and page.input_value("#code") == "123456"

    await use(companion, GALAXY, go, pair=False, user_agent="Mozilla/5.0 (Linux; Android 16; K) Chrome/140.0 Mobile Safari/537.36")


async def test_the_app_file_is_the_newest_one_and_only_an_app(companion, tmp_path, monkeypatch):  # noqa: F811
    assert (await companion.client.head("/Jarvis.apk")).status in (200, 404)
    monkeypatch.setattr(phone_app, "FOLDER", tmp_path / "nothing")
    assert phone_app.phone_app() is None and (await companion.client.get("/Jarvis.apk")).status == 404
    with_app(monkeypatch, tmp_path, "0.9.9", "0.10.0")
    (tmp_path / "phone" / "Jarvis-9.9.9-debug.apk").write_bytes(b"x")
    assert phone_app.phone_app()[0] == "0.10.0"
    answer = await companion.client.get("/Jarvis.apk")
    assert answer.status == 200 and await answer.read() == b"app 0.10.0"
    assert answer.headers["Content-Type"] == "application/vnd.android.package-archive"


async def test_the_app_waits_for_jarvis_calls_once_the_user_allowed_it(companion, app):  # noqa: F811
    def go(phone):
        page = phone.page
        assert page.locator("#let-ring").is_hidden(), "an older app can't ring, so nothing is offered"
        phone.open("settings")
        assert page.locator("#push-switch").is_disabled() and "Update the Jarvis app" in page.inner_text("#push-note")
        page.evaluate("sessionStorage.setItem('the-app', JSON.stringify({ can: ['session', 'settings', 'ring'], allowsNotices: false }))")
        page.reload()
        expect(page.locator("#let-ring")).to_be_visible()
        assert "ring" not in page.evaluate(DID) and phone.sticks_out() == []
        page.click("#let-ring-yes")
        expect(page.locator("#toast")).to_contain_text("Allow notifications for Jarvis")
        assert page.evaluate("told.at(-1)") == {"do": "ring", "on": True, "ask": True, "token": page.evaluate("token")}
        page.reload()
        page.wait_for_function(f"() => {DID}.includes('version')")
        page.wait_for_timeout(200)
        assert page.locator("#let-ring").is_hidden() and "ring" not in page.evaluate(DID), "a no is asked once"
        page.evaluate("theApp.allowsNotices = true")
        phone.open("settings")
        page.click("#push-switch")
        expect(page.locator("#push-switch")).to_have_attribute("aria-checked", "true")
        page.evaluate("sessionStorage.setItem('the-app', JSON.stringify({ can: ['ring'] }))")
        page.reload()
        page.wait_for_function(f"() => {DID}.includes('ring')")
        assert page.evaluate("told.find((message) => message.do === 'ring').ask") is False, "the app gets the token again, without a question"
        phone.open("settings")
        expect(page.locator("#push-switch")).to_have_attribute("aria-checked", "true")
        page.click("#push-switch")
        expect(page.locator("#push-switch")).to_have_attribute("aria-checked", "false")
        assert page.evaluate("told.at(-1).on") is False

    await in_the_app(companion, go)


async def test_answer_on_the_phones_own_screen_takes_the_call(companion, app):  # noqa: F811
    loop = asyncio.get_running_loop()

    def go(phone):
        page = phone.page
        asyncio.run_coroutine_threadsafe(companion.ringer.ring("Dinner?"), loop).result(5)
        page.evaluate("(id) => jarvisApp.say({ type: 'answer', id })", companion.ringer.now.id)
        expect(page.locator("#call-screen")).to_be_visible()
        page.wait_for_function("() => told.some((message) => message.do === 'open' && !message.byName)")
        assert companion.ringer.last.state == "answered"
        expect(page.locator("#chat .msg.jarvis").last).to_contain_text("Dinner?")
        page.click("#hang-up")
        page.wait_for_function("() => told.some((message) => message.do === 'done')")

    await in_the_app(companion, go)


async def test_however_a_call_of_jarvis_ends_the_page_leaves_the_lock_screen(companion, app):  # noqa: F811
    """The app shows that call over the lock screen: the chat must never be left there."""
    loop = asyncio.get_running_loop()

    def go(phone):
        page = phone.page

        def rings():
            asyncio.run_coroutine_threadsafe(companion.ringer.ring("Dinner?"), loop).result(5)
            page.evaluate("(id) => { told.length = 0; jarvisApp.say({ type: 'answer', id }); }", companion.ringer.now.id)

        def taken():
            rings()
            page.wait_for_function("() => Boolean(call.live)")
            assert page.locator("#call-hide").is_hidden(), "no way to the chat during this call"

        def left():
            page.wait_for_function("() => told.some((message) => message.do === 'done')")
            assert page.evaluate(DID).count("done") == 1 and not page.evaluate("call.on")

        taken()
        page.keyboard.press("Escape")  # and the phone's back button
        expect(page.locator("#call-screen")).to_be_hidden()
        left()
        taken()
        page.evaluate("micGone()")
        left()
        page.keyboard.press("Escape")
        page.evaluate("theApp.refuses = { status: 403, error: 'Private chat is on at the PC.' }")
        rings()
        left()
        page.keyboard.press("Escape")
        page.evaluate("theApp.refuses = null; told.length = 0")
        page.click("#call")  # an ordinary call was never over the lock screen
        page.wait_for_function("() => Boolean(call.live)")
        expect(page.locator("#call-hide")).to_be_visible()
        page.click("#hang-up")
        expect(page.locator("#call-screen")).to_be_hidden()
        assert "done" not in page.evaluate(DID)

    await in_the_app(companion, go)


async def test_after_a_call_of_jarvis_the_phone_goes_on_listening_for_its_name(companion, app):  # noqa: F811
    loop = asyncio.get_running_loop()

    def go(phone):
        page = phone.page

        def call_and_hang_up():
            asyncio.run_coroutine_threadsafe(companion.ringer.ring(), loop).result(5)
            page.evaluate("(id) => jarvisApp.say({ type: 'answer', id })", companion.ringer.now.id)
            page.wait_for_function("() => Boolean(call.live) && call.rang")
            page.evaluate("told.length = 0")
            page.click("#hang-up")
            expect(page.locator("#call-screen")).to_be_hidden()

        page.click("#listen")
        page.wait_for_function("() => Boolean(call.live)")
        call_and_hang_up()
        page.wait_for_function("() => told.some((message) => message.do === 'open' && message.byName)")
        expect(page.locator("#call-bar")).to_be_visible()
        assert page.evaluate("call.byName")
        page.click("#bar-hang-up")
        assert not page.evaluate("call.on")
        call_and_hang_up()  # it didn't listen before this one
        page.wait_for_timeout(300)
        assert "open" not in page.evaluate(DID) and not page.evaluate("call.on")

    await in_the_app(companion, go)


async def test_the_pages_own_line_outlives_a_look_at_another_app(companion, app):  # noqa: F811
    """Without a direct line the page holds the call itself, and the app's service knows nothing of it."""
    def go(phone):
        page = phone.page
        page.evaluate("appCan = ['session']; openLine = async () => ({ muted: () => false, unmute() {}, quiet() {}, close() {} })")
        page.click("#call")
        expect(page.locator("#call-path")).to_have_text("Live")
        page.evaluate("wakeCall()")
        page.wait_for_timeout(300)
        assert "session" not in page.evaluate(DID) and page.evaluate("call.on")

    await in_the_app(companion, go)


async def test_behind_another_app_only_the_phone_itself_rings(companion, app):  # noqa: F811
    def go(phone):
        page = phone.page
        ring = "showRing({ type: 'ring', id: 'a', words: '', secs: 45 })"
        page.evaluate("appRings = true; Object.defineProperty(document, 'hidden', { value: true, configurable: true })")
        page.evaluate(ring)
        assert not page.evaluate("Boolean(ringing)") and "rings" not in page.evaluate(DID), "then the app rings"

        page.evaluate("Object.defineProperty(document, 'hidden', { value: false, configurable: true })")
        page.evaluate(ring)
        assert page.evaluate("ringing.id") == "a" and page.evaluate("told.at(-1)") == {"do": "rings", "id": "a"}
        page.evaluate("Object.defineProperty(document, 'hidden', { value: true }); document.dispatchEvent(new Event('visibilitychange'))")
        assert not page.evaluate("Boolean(ringing)") and page.evaluate("told.at(-1)") == {"do": "rings", "id": ""}, "locked while it rings"
        assert companion.ringer.last is None, "that is no no"

        page.evaluate("appRings = false")  # without the app's notifications the page is all there is
        page.evaluate(ring)
        for motion in ("reduce", "no-preference"):
            page.emulate_media(reduced_motion=motion)
            page.evaluate(f"() => {{ stopRinging(); {ring}; }}")
            page.wait_for_timeout(600)
            assert page.evaluate("ringing?.id") == "a", "the screen of the call before was still closing: that is no no to this one"
            assert page.locator("#ring-screen").is_visible()
        page.evaluate("ringOver('a')")
        assert not page.evaluate("Boolean(ringing)")

    await in_the_app(companion, go)
