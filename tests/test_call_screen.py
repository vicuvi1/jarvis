"""One-handed calls (round 3, brief 02): at a glance the call's screen says whether the microphone is on,
whether the PC hears you and how to stop; End call is on the screen in every state, at every size; and inside
the Android app the service's word about the call counts, not what the page remembers."""
from pathlib import Path

from playwright.sync_api import expect

from tests.test_call_ownership import RIG
from tests.test_companion import companion  # noqa: F401
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_phone_app import app  # noqa: F401
from tests.test_phone_in_app import DID, in_the_app
from tests.test_phone_page import FAKE_MICROPHONE, SMALLEST, USUAL, use, wait_until

PICTURES = Path(__file__).parent.parent / "documentation" / "phases"
ON_ITS_SIDE = (844, 390)
TOUCH = 48  # the smallest button of a call, in px
# Every button of the call that is shown: on the screen, large enough, and with a name
LOOK = """(touch) => {
  const wrong = [];
  for (const node of document.querySelectorAll('#call-screen button')) {
    const box = node.getBoundingClientRect();
    if (!box.width) continue;
    const name = node.getAttribute('aria-label') || node.textContent.trim();
    if (!name) wrong.push(`${node.id} has no name`);
    if (box.top < 0 || box.left < 0 || box.bottom > innerHeight + 1 || box.right > innerWidth + 1) wrong.push(`${name} is off the screen`);
    if (node.closest('.call-actions') && (box.height < touch || box.width < touch)) wrong.push(`${name} is ${box.width}x${box.height}`);
  }
  const end = document.getElementById('hang-up').getBoundingClientRect();
  const middle = document.querySelector('.call-middle').getBoundingClientRect();
  if (middle.bottom > end.top + 1) wrong.push('the words cover the buttons');
  return wrong;
}"""


def shown(page, name="", folder="round3-02"):
    """The call's screen has every button on it; with a name, a picture is kept for the report."""
    assert page.evaluate(LOOK, TOUCH) == [], name or page.inner_text("#call-state")
    if name:
        page.screenshot(path=str(PICTURES / folder / f"{name}.png"))


async def test_the_calls_screen_says_what_is_on_and_end_call_is_always_there(companion, app):  # noqa: F811
    def go(phone):
        page = phone.page
        page.evaluate(RIG)
        mic, pc = page.locator("#call-mic-words"), page.locator("#call-pc")
        page.evaluate("showCall()")
        expect(mic).to_have_text("Microphone off")
        shown(page, "1-idle")

        page.evaluate("rig.lineWorks = true")
        page.click("#call-shape")
        expect(page.locator("#call-path")).to_have_text("Live")
        expect(mic).to_have_text("Microphone on")
        expect(pc).to_have_text("Your PC hears you")
        assert page.inner_text("#hang-up") == "End call" and page.is_visible("#call-hide")
        page.evaluate("rig.lines[0].on.state('listening'); rig.lines[0].on.heard('What is on today?', 'r1')")
        expect(page.locator("#call-you")).to_have_text("What is on today?")
        shown(page, "2-listening")
        shown(page, "live", "round3-01")
        page.evaluate("rig.lines[0].on.state('thinking')")
        assert page.is_hidden("#call-interrupt"), "on the live line only an answer that is spoken can be stopped"
        shown(page, "3-thinking")
        page.evaluate("rig.lines[0].on.state('speaking'); onEvent({ type: 'reply', request_id: 'r1', text: 'A seminar at two, then nothing until six.' })")
        expect(page.locator("#call-words")).to_have_text("A seminar at two, then nothing until six.")
        expect(page.locator("#call-interrupt")).to_be_visible()
        shown(page, "4-speaking")
        page.evaluate("document.documentElement.style.fontSize = '200%'")  # large text
        shown(page, "4-speaking-large-text")
        page.evaluate("document.documentElement.style.fontSize = ''")
        page.click("#call-interrupt")
        assert page.evaluate("call.on && rig.lines[0].closed === false"), "interrupting leaves the call ready"
        page.evaluate("void rig.lines[0].on.lost()")
        expect(page.locator("#call-path")).to_have_text("Reconnecting")
        expect(pc).to_have_text("Reaching your PC…")
        expect(page.locator("#hang-up")).to_be_visible()
        page.click("#hang-up")
        wait_until(page, "!call.on")
        assert page.evaluate("rig.open().tracks") == 0 and page.inner_text("#call-mic-words") == "Microphone off"

        page.evaluate("rig.lineWorks = false")
        page.click("#call")
        expect(page.locator("#call-path")).to_have_text("Taking turns")
        expect(pc).to_have_text("Your PC gets each sentence")
        expect(page.locator("#call-retry")).to_be_visible()
        shown(page, "5-taking-turns")
        shown(page, "taking-turns", "round3-01")
        for size in (SMALLEST, ON_ITS_SIDE, USUAL):
            page.set_viewport_size({"width": size[0], "height": size[1]})
            for words in ("Listening…", "Jarvis is thinking…", "Jarvis is speaking…"):
                page.evaluate(f"callState({words.split()[-1].rstrip('…').lower()!r}, {words!r}); callHeard('Set a timer for fifteen minutes and tell me when the pasta is done'); "
                              "callWords('The pasta timer is set for fifteen minutes. I will tell you when it is done.')")
                shown(page)
                assert phone.sticks_out() == [], (size, words)
            page.evaluate("document.documentElement.style.fontSize = '200%'")
            shown(page)
            page.evaluate("document.documentElement.style.fontSize = ''")
        page.evaluate("callState('listening', 'Listening…')")
        page.click("#call-hide")  # back to the chat: the call goes on, with its bar
        expect(page.locator("#call-bar")).to_be_visible()
        assert page.inner_text("#bar-path") == "Taking turns" and page.evaluate("call.on")
        page.click("#bar-hang-up")
        wait_until(page, "!call.on")

        page.evaluate("rig.refuseMicrophone = true")
        page.click("#call")
        expect(page.locator("#call-words")).to_contain_text("needs the microphone")
        expect(mic).to_have_text("Microphone off")
        assert page.is_hidden("#call-settings"), "a browser has no button for Android's settings"
        shown(page, "7-permission-denied")
        assert page.evaluate("rig.asked") == {"ticket": 1, "voice": 0, "speak": 0}, "a refusal sends no speech anywhere"

    await use(companion, USUAL, go, args=FAKE_MICROPHONE)


async def test_a_pc_that_is_away_is_not_a_microphone_problem(companion, app):  # noqa: F811
    def go(phone):
        page = phone.page
        page.evaluate(RIG)
        page.click("#listen")  # listening for the name: it keeps trying and never takes turns
        expect(page.locator("#call-state")).to_have_text("I can't reach your PC. I keep trying…")
        expect(page.locator("#call-pc")).to_have_text("PC unavailable")
        assert page.inner_text("#hang-up") == "Stop listening" and page.evaluate("call.mode") == ""
        page.wait_for_timeout(1500)
        assert page.evaluate("rig.asked") == {"ticket": 0, "voice": 0, "speak": 0}, "nothing is kept to send later"
        shown(page, "6-pc-unavailable")
        page.evaluate("rig.lineWorks = true")
        expect(page.locator("#call-pc")).to_have_text("Your PC hears you", timeout=12000)
        page.click("#hang-up")
        wait_until(page, "!call.on")
        assert page.evaluate("localStorage.getItem('jarvis-listen')") is None

    await use(companion, USUAL, go, args=FAKE_MICROPHONE)


async def test_the_page_agrees_with_the_apps_service_when_it_comes_back(companion, app):  # noqa: F811
    """Inside the Android app. A newer app answers "session"; an older one is never asked, and a message this
    page doesn't know changes nothing."""
    def go(phone):
        page = phone.page
        page.evaluate("""() => {
          const real = jarvisApp.postMessage.bind(jarvisApp);
          window.service = { on: true, byName: true, state: "waiting", words: "Say “Jarvis” and what you want" };
          jarvisApp.postMessage = (text) => {
            const message = JSON.parse(text);
            if (message.do === "session") { told.push(message); setTimeout(() => jarvisApp.say({ type: "session", ...service }), 20); } else real(text);
          };
        }""")
        page.click("#listen")
        expect(page.locator("#call-mic-words")).to_have_text("Microphone on")
        page.evaluate("jarvisApp.say({ type: 'state', state: 'speaking' })")

        page.evaluate("wakeCall()")  # an app from before the question (0.9.8): the page keeps what it has
        page.wait_for_timeout(200)
        assert "session" not in page.evaluate(DID) and page.evaluate("call.state") == "speaking"

        page.evaluate("appCan = ['session', 'settings']; wakeCall()")  # the service says where it really is
        expect(page.locator("#call-state")).to_have_text("Say “Jarvis” and what you want")
        page.evaluate("jarvisApp.say({ type: 'dance', steps: 3 }); jarvisApp.say({ type: 'session', on: false })")  # nobody asked
        assert page.evaluate("call.on"), "a message from a newer app, or one nobody asked for, changes nothing"

        page.evaluate("service = { on: false }; wakeCall()")  # "Stop" in the notification while the page slept
        expect(page.locator("#call-screen")).to_be_hidden()
        assert not page.evaluate("call.on") and page.evaluate("localStorage.getItem('jarvis-listen')") is None
        page.wait_for_timeout(300)
        assert page.evaluate(DID).count("open") == 1, "nothing starts the microphone again by itself"

        page.evaluate("theApp.allowsMicrophone = false")
        page.click("#call")
        expect(page.locator("#call-settings")).to_be_visible()  # the app can open Android's page for it
        shown(page)
        page.click("#call-settings")
        assert page.evaluate("told.at(-1)") == {"do": "settings"}
        page.evaluate("appCan = []")
        page.click("#call-shape")
        expect(page.locator("#call-words")).to_contain_text("needs the microphone")
        assert page.is_hidden("#call-settings"), "an older app is never asked for what it doesn't know"

    await in_the_app(companion, go)
