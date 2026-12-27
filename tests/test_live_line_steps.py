"""Finding where a live line fails (round 3, brief 01B): the page can note each step of a try (off unless
asked for), a try whose offer the PC never answers ends with the call, and a failure the PC names (503,
private chat) is told apart from no answer at all."""
from playwright.sync_api import expect

from tests.test_companion import companion  # noqa: F401
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_phone_app import app  # noqa: F401
from tests.test_phone_page import FAKE_MICROPHONE, USUAL, use, wait_until

STEPS = {"microphone ready", "offer made", "addresses gathered", "addresses: time was up", "the PC answered 2xx",
         "the PC answered 4xx", "the PC answered 5xx", "the PC answered none", "answer taken", "joined", "messages open",
         "the PC's sound is joined", "heard", "closed", "another message", "state waiting", "state listening", "state hearing",
         "state thinking", "state speaking", "first sound", "ice new", "ice checking", "ice connected", "ice completed",
         "ice disconnected", "ice failed", "ice closed"}
WATCH = """() => {
  window.lines = [];
  window.offers = [];
  window.holdOffer = false;
  const Real = RTCPeerConnection;
  window.RTCPeerConnection = function () { const pc = new Real(); lines.push(pc); return pc; };
  const real = window.fetch.bind(window);
  window.fetch = (path, options) => {
    if (path !== "/api/call/offer" || !holdOffer) return real(path, options);
    return new Promise((_, failed) => {
      const offer = { aborted: false };
      options.signal.addEventListener("abort", () => { offer.aborted = true; failed(new DOMException("stopped", "AbortError")); });
      offers.push(offer);
    });
  };
}"""


async def test_a_try_is_traced_only_when_asked_and_a_hung_offer_ends_with_the_call(companion, app):  # noqa: F811
    def go(phone):
        page = phone.page
        page.evaluate(WATCH)
        page.click("#call")  # no engine here: the PC says 503, and an ordinary call may take turns
        expect(page.locator("#call-path")).to_have_text("Taking turns")
        assert page.evaluate("window.lineTrace") is None, "nothing is noted unless it was asked for"
        # ...but why it takes turns is always said, with the way to try again
        expect(page.locator("#call-why")).to_have_text("No live line: Jarvis on your PC can't take a live call right now.")
        expect(page.locator("#call-retry")).to_be_visible()
        page.click("#hang-up")
        wait_until(page, "!call.on")

        page.evaluate("localStorage.setItem('jarvis-trace', '1')")
        page.click("#call")
        expect(page.locator("#call-path")).to_have_text("Taking turns")
        first = [one["step"] for one in page.evaluate("lineTrace")]
        assert first[:2] == ["microphone ready", "offer made"] and first[-2:] == ["the PC answered 5xx", "closed"]
        page.click("#hang-up")
        wait_until(page, "!call.on")

        page.evaluate("holdOffer = true")  # a PC that takes the offer and never answers
        page.click("#call")
        wait_until(page, "offers.length === 1")
        assert page.is_visible("#hang-up") and page.inner_text("#call-path") == ""
        page.click("#hang-up")
        wait_until(page, "!call.on && lines.every((one) => one.connectionState === 'closed')")
        assert page.evaluate("offers[0].aborted"), "the offer is given up at once, not after its 45 seconds"
        page.wait_for_timeout(300)
        trace = page.evaluate("lineTrace")
        hung = [one["step"] for one in trace if one["try"] == 2]
        assert hung[:2] == ["microphone ready", "offer made"] and set(hung[-2:]) == {"the PC answered none", "closed"}
        assert {one["step"] for one in trace} <= STEPS, "only the names of steps: no address, offer, ticket or words"
        assert all(set(one) == {"try", "ms", "step"} and isinstance(one["ms"], int) for one in trace)
        assert page.evaluate("call.mode") == "" and page.evaluate("sending") == 0, "nothing was sent as a voice message"

        companion.manager.private = True  # the PC's own no is told apart from no answer, and nothing takes turns
        page.evaluate("holdOffer = false")
        page.click("#call")
        expect(page.locator("#toast")).to_contain_text("Private chat is on")
        assert not page.evaluate("call.on")
        assert [one["step"] for one in page.evaluate("lineTrace") if one["try"] == 3][-2:] == ["the PC answered 4xx", "closed"]

    await use(companion, USUAL, go, args=FAKE_MICROPHONE)


async def test_a_call_that_takes_turns_says_why_and_trying_again_says_the_new_reason(companion, app):  # noqa: F811
    def go(phone):
        page = phone.page
        page.route("**/api/call/offer", lambda route: route.abort())  # the PC is asleep or out of reach
        page.click("#call")
        expect(page.locator("#call-path")).to_have_text("Taking turns")
        expect(page.locator("#call-why")).to_have_text("No live line: your PC didn't answer.")
        expect(page.locator("#call-retry")).to_be_visible()
        page.unroute("**/api/call/offer")  # reachable again, but no voice engine runs in this test: 503
        page.click("#call-retry")
        expect(page.locator("#call-why")).to_have_text("No live line: Jarvis on your PC can't take a live call right now.")
        expect(page.locator("#call-path")).to_have_text("Taking turns")
        assert page.evaluate("call.mode") == "turns" and page.evaluate("call.on")
        page.click("#hang-up")
        wait_until(page, "!call.on")
        page.click("#call")  # a new call starts without the old reason
        assert page.evaluate("call.why") in ("", "pc_busy")
        page.click("#hang-up")

    await use(companion, USUAL, go, args=FAKE_MICROPHONE)
