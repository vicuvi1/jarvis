"""A call owns its own sound (round 3, brief 01): whatever an ended call still had on its way (a ticket, a
recording, an upload, an answer, a voice, a screen lock) never reaches the next call. The real page in
Chromium; the PC's answers, the live line and the phone's parts are played by RIG, so each can be held back."""
from playwright.sync_api import expect

from tests.test_companion import companion  # noqa: F401
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_phone_app import app  # noqa: F401
from tests.test_phone_in_app import in_the_app
from tests.test_phone_page import FAKE_MICROPHONE, USUAL, use, wait_until

RIG = """() => {
  window.rig = { hold: {}, asked: { ticket: 0, voice: 0, speak: 0 }, tickets: [], voices: [], speaks: [], lineGates: [],
                 lineWorks: false, lines: [], sockets: [], contexts: 0, urls: new Set(), locks: [], lockGates: [],
                 recorders: [], tracks: [], spoken: [], said: [], listens: 0 };
  const kinds = { "/api/call/ticket": "ticket", "/api/voice": "voice", "/api/speak": "speak" };
  const usual = { ticket: () => ({ ticket: "t" + rig.asked.ticket }), voice: () => ({ text: "words " + rig.asked.voice, request_id: "v" + rig.asked.voice }), speak: () => null };
  const answer = (body) => new Response(body === null ? null : JSON.stringify(body), { status: body === null ? 204 : 200 });
  const realFetch = window.fetch.bind(window);
  window.fetch = (path, options) => {
    const kind = kinds[path];
    if (!kind) return realFetch(path, options);
    rig.asked[kind] += 1;
    const body = usual[kind]();
    if (!rig.hold[kind]) return Promise.resolve(answer(body));
    return new Promise((done, failed) => {
      const held = { aborted: false, done: (other) => done(answer(other === undefined ? body : other)), fail: () => failed(new TypeError("gone")) };
      options?.signal?.addEventListener("abort", () => { held.aborted = true; failed(new DOMException("stopped", "AbortError")); });
      rig[kind + "s"].push(held);
    });
  };
  window.WebSocket = class {
    static OPEN = 1;
    constructor(url) { this.url = url; this.readyState = 1; this.sent = []; rig.sockets.push(this); setTimeout(() => this.onopen?.(), 0); }
    send(data) { this.sent.push(data); }
    close() { this.readyState = 3; }
    say(message) { this.onmessage?.({ data: JSON.stringify(message) }); }
    drop() { this.readyState = 3; this.onclose?.(); }
  };
  window.openLine = async (stream, on) => {
    const works = rig.hold.line ? await new Promise((go) => rig.lineGates.push(go)) : rig.lineWorks;
    if (!works) throw new Error("No live line to the PC.");
    const line = { on, closed: false, muted: () => false, unmute() {}, quiet() {}, close() { this.closed = true; } };
    rig.lines.push(line);
    return line;
  };
  const realMedia = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
  navigator.mediaDevices.getUserMedia = async (wanted) => {
    if (rig.hold.microphone) await new Promise((go) => setTimeout(go, 300));
    if (rig.refuseMicrophone) throw new DOMException("no", "NotAllowedError");
    const stream = await realMedia(wanted);
    rig.tracks.push(...stream.getTracks());
    return stream;
  };
  const RealContext = window.AudioContext;
  window.AudioContext = class extends RealContext {
    constructor() { super(); rig.contexts += 1; }
    close() { rig.contexts -= 1; return super.close(); }
  };
  const [make, drop] = [URL.createObjectURL.bind(URL), URL.revokeObjectURL.bind(URL)];
  URL.createObjectURL = (blob) => { const url = make(blob); rig.urls.add(url); return url; };
  URL.revokeObjectURL = (url) => { rig.urls.delete(url); drop(url); };
  Object.defineProperty(navigator, "wakeLock", { value: { request: async () => {
    if (rig.hold.lock) await new Promise((go) => rig.lockGates.push(go));
    const lock = { released: false, release() { this.released = true; return Promise.resolve(); } };
    rig.locks.push(lock);
    return lock;
  } } });
  window.level = () => 0; // the pretend microphone beeps: no sentence ends by itself
  const [speak, listen] = [window.callSpeak, window.callListen];
  window.callSpeak = (text) => { rig.spoken.push(text); return speak(text); };
  window.callListen = () => { rig.listens += 1; return listen(); };
  speechSynthesis.speak = (line) => line.text && rig.said.push(line.text);
  rig.open = () => ({
    sockets: rig.sockets.filter((socket) => socket.readyState === 1).length,
    tracks: rig.tracks.filter((track) => track.readyState === "live").length,
    contexts: rig.contexts, urls: rig.urls.size, sending,
    locks: rig.locks.filter((lock) => !lock.released).length,
    lines: rig.lines.filter((line) => !line.closed).length,
  });
}"""
NOTHING_OPEN = {"sockets": 0, "tracks": 0, "contexts": 0, "urls": 0, "sending": 0, "locks": 0, "lines": 0}
HOLDING_RECORDER = """() => {
  window.MediaRecorder = class {
    constructor() { this.state = "inactive"; rig.recorders.push(this); }
    start() { this.state = "recording"; }
    stop() { this.state = "inactive"; }
  };
}"""


def taking_turns(page):
    page.click("#call")
    expect(page.locator("#call-path")).to_have_text("Taking turns")


def hang_up(page):
    page.click("#hang-up")
    expect(page.locator("#call-screen")).to_be_hidden()
    wait_until(page, "!call.on")


async def test_a_ticket_that_comes_after_its_call_opens_nothing(companion, app):  # noqa: F811
    """A takes turns and its ticket is slow; B is live, then B takes turns: A's ticket never makes a socket."""
    def go(phone):
        page = phone.page
        page.evaluate(RIG)
        for b_is_live in (True, False):
            before = page.evaluate("rig.sockets.length")
            page.evaluate("rig.hold.ticket = true; rig.lineWorks = false")
            taking_turns(page)  # A
            wait_until(page, "rig.tickets.length === 1")
            of_a = page.evaluate("rig.asked.ticket")
            hang_up(page)
            page.evaluate(f"rig.hold.ticket = false; rig.lineWorks = {str(b_is_live).lower()}")
            page.click("#call")  # B
            expect(page.locator("#call-path")).to_have_text("Live" if b_is_live else "Taking turns")
            page.evaluate("rig.tickets.shift().done()")  # A's ticket, late
            page.wait_for_timeout(300)
            made = page.evaluate(f"rig.sockets.slice({before}).map((socket) => socket.url.split('ticket=')[1])")
            assert made == ([] if b_is_live else [f"t{of_a + 1}"]), "no socket with A's ticket"
            assert page.evaluate("call.ws === null") is b_is_live
            hang_up(page)
            assert page.evaluate("rig.open()") == NOTHING_OPEN

    await use(companion, USUAL, go, args=FAKE_MICROPHONE)


async def test_of_two_tickets_for_one_call_only_the_newest_counts(companion, app):  # noqa: F811
    def go(phone):
        page = phone.page
        page.evaluate(RIG)
        page.evaluate("rig.hold.ticket = true")
        taking_turns(page)
        page.evaluate("void openCallSocket()")  # the page came back from the lock screen: a second try
        wait_until(page, "rig.tickets.length === 2")
        page.evaluate("rig.tickets[1].done(); rig.tickets[0].done()")  # the answers come the other way round
        wait_until(page, "rig.sockets.length >= 1")
        page.wait_for_timeout(300)
        assert page.evaluate("rig.sockets.map((socket) => socket.url.split('ticket=')[1])") == ["t2"]
        page.evaluate("rig.hold.ticket = false; rig.tickets.length = 0; void openCallSocket(); rig.hold.ticket = true; void openCallSocket()")
        wait_until(page, "rig.tickets.length === 1")
        page.evaluate("rig.tickets[0].fail()")  # the newest try fails: the older one's ticket still opens nothing
        page.wait_for_timeout(300)
        assert page.evaluate("rig.open().sockets") == 0 and page.evaluate("call.ws") is None
        hang_up(page)
        assert page.evaluate("rig.open()") == NOTHING_OPEN

    await use(companion, USUAL, go, args=FAKE_MICROPHONE)


async def test_a_line_that_comes_after_its_try_is_closed(companion, app):  # noqa: F811
    """Two tries for a live line in one call, and one from a call that ended: only the newest try is kept."""
    def go(phone):
        page = phone.page
        page.evaluate(RIG)
        page.evaluate("rig.hold.line = true")
        page.click("#call")  # A
        wait_until(page, "rig.lineGates.length === 1")
        assert page.inner_text("#call-path") == "", "no badge before it is connected"
        expect(page.locator("#hang-up")).to_be_visible()
        hang_up(page)
        page.click("#call")  # B
        wait_until(page, "rig.lineGates.length === 2")
        page.evaluate("rig.lineGates[0](true)")  # A's line, late
        wait_until(page, "rig.lines.length === 1")
        assert page.evaluate("rig.lines[0].closed && call.live === null")
        page.evaluate("rig.lineGates[1](true)")
        expect(page.locator("#call-path")).to_have_text("Live")
        expect(page.locator("#bar-path")).to_have_text("Live")
        page.evaluate("rig.lines[1].closed = true; void rig.lines[1].on.lost()")  # the line drops (live.js closes it): the page calls back
        expect(page.locator("#call-path")).to_have_text("Reconnecting")
        wait_until(page, "rig.lineGates.length === 3")
        page.evaluate("rig.lines[1].on.state('speaking')")  # the dropped line still talks
        assert page.evaluate("call.state") == "calling"
        page.evaluate("rig.lineGates[2](false)")
        wait_until(page, "rig.lineGates.length === 4")
        page.evaluate("void takeTurns()")  # the page gave up on the line while try four was on its way
        expect(page.locator("#call-path")).to_have_text("Taking turns")
        page.evaluate("rig.lineGates[3](true)")
        wait_until(page, "rig.lines.length === 3")
        assert page.evaluate("rig.lines[2].closed && call.live === null && call.mode") == "turns"
        hang_up(page)
        assert page.evaluate("rig.open()") == NOTHING_OPEN

    await use(companion, USUAL, go, args=FAKE_MICROPHONE)


async def test_a_sentence_recorded_in_one_call_is_never_sent_in_the_next(companion, app):  # noqa: F811
    def go(phone):
        page = phone.page
        page.evaluate(RIG)
        page.evaluate(HOLDING_RECORDER)
        taking_turns(page)  # A
        wait_until(page, "rig.sockets.length === 1")
        page.evaluate("callState('thinking', ''); endRecording(true)")  # the sentence is over, the recorder still stops
        hang_up(page)
        taking_turns(page)  # B
        wait_until(page, "rig.sockets.length === 2")
        page.evaluate("rig.recorders[0].onstop()")  # A's recorder is done only now
        page.wait_for_timeout(200)
        assert page.evaluate("rig.sockets[1].sent.length + rig.asked.voice") == 0, "A's sentence went nowhere"
        assert page.locator("#chat .msg.waiting").count() == 0
        hang_up(page)

    await use(companion, USUAL, go, args=FAKE_MICROPHONE)


async def test_an_upload_and_its_answer_stay_out_of_the_next_call(companion, app):  # noqa: F811
    """A's voice message is on its way when A ends. One the PC never took is stopped; one it took is answered in
    the chat only: not on B's screen, not in B's ear, and never sent again."""
    def go(phone):
        page = phone.page
        page.evaluate(RIG)
        page.evaluate("rig.hold.ticket = true; rig.hold.voice = true")  # no socket: sentences go as voice messages
        taking_turns(page)  # A
        page.evaluate("callState('thinking', ''); void sendCallSentence(new Blob(['one']))")
        expect(page.locator("#call-path")).to_have_text("Sending a voice message")
        hang_up(page)
        assert page.evaluate("rig.voices[0].aborted"), "an upload still on its way is stopped"
        taking_turns(page)  # B
        page.evaluate("callWords('B is listening')")
        page.wait_for_timeout(200)
        assert page.evaluate("sending") == 0 and page.locator("#chat .msg.waiting").count() == 0
        assert page.evaluate("rig.asked.voice") == 1, "never sent a second time"

        page.evaluate("callState('thinking', ''); void sendCallSentence(new Blob(['two']))")  # B's own, taken by the PC
        wait_until(page, "rig.voices.length === 2")
        page.evaluate("rig.voices[1].done()")
        expect(page.locator("#chat .msg.you")).to_have_text("words 2")
        hang_up(page)
        page.evaluate("rig.hold.voice = false")
        taking_turns(page)  # C
        page.evaluate("callWords('C is listening'); rig.listens = 0")
        page.evaluate("onEvent({ type: 'reply', request_id: 'v2', text: 'The answer to B.' })")
        page.evaluate("onEvent({ type: 'reply', request_id: 'v2', text: 'The answer to B.' })")  # and once more
        page.wait_for_timeout(300)
        assert page.locator("#chat .msg.jarvis:not(.waiting)").all_inner_texts() == ["The answer to B."], "shown once"
        assert page.evaluate("rig.spoken") == [] and page.evaluate("rig.said") == [], "not read out in C"
        assert page.inner_text("#call-words") == "C is listening" and page.evaluate("call.state") == "listening"
        hang_up(page)
        assert page.evaluate("rig.open()") == NOTHING_OPEN

    await use(companion, USUAL, go, args=FAKE_MICROPHONE)


async def test_a_voice_that_loads_or_plays_when_the_call_ends_is_never_heard_in_the_next(companion, app):  # noqa: F811
    def go(phone):
        page = phone.page
        page.evaluate(RIG)
        page.evaluate("rig.hold.speak = true")
        taking_turns(page)  # A: the PC's voice for a late answer is still loading
        page.evaluate("void callSpeak('A is answered late.')")
        wait_until(page, "rig.speaks.length === 1")
        hang_up(page)
        assert page.evaluate("rig.speaks[0].aborted")
        taking_turns(page)  # B
        page.evaluate("rig.listens = 0; rig.speaks[0].done(null)")
        page.wait_for_timeout(300)
        assert page.evaluate("rig.said") == [] and page.evaluate("call.state") == "listening"

        page.evaluate("""() => {
          window.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } };
          speechSynthesis.getVoices = () => [{ name: "Built in", lang: "en-US", localService: true }];
          return speakOrListen('B is spoken by the phone.', { voice: 'phone', language: 'en' });
        }""")  # the phone's own voice, in the middle of it
        assert page.evaluate("rig.said") == ["B is spoken by the phone."]
        hang_up(page)
        taking_turns(page)  # C
        page.evaluate("rig.listens = 0; rig.recorderBefore = call.recorder")
        page.wait_for_timeout(700)  # B's "it is over, listen again" would come now
        assert page.evaluate("rig.listens") == 0 and page.evaluate("call.recorder === rig.recorderBefore")
        hang_up(page)
        assert page.evaluate("rig.open()") == NOTHING_OPEN

    await use(companion, USUAL, go, args=FAKE_MICROPHONE)


async def test_a_screen_lock_that_comes_late_is_let_go(companion, app):  # noqa: F811
    def go(phone):
        page = phone.page
        page.evaluate(RIG)
        page.evaluate("rig.hold.lock = true")
        taking_turns(page)  # A asks for the lock
        hang_up(page)
        page.evaluate("rig.hold.lock = false")
        taking_turns(page)  # B has its own
        wait_until(page, "rig.locks.length === 1 && call.lock === rig.locks[0]")
        page.evaluate("rig.lockGates[0]()")  # A's, late
        wait_until(page, "rig.locks.length === 2")
        assert page.evaluate("rig.locks[1].released && !rig.locks[0].released && call.lock === rig.locks[0]")
        hang_up(page)
        assert page.evaluate("rig.open()") == NOTHING_OPEN

    await use(companion, USUAL, go, args=FAKE_MICROPHONE)


async def test_fifty_calls_leave_nothing_behind(companion, app):  # noqa: F811
    """Ended at another moment each time: while the phone asks for the microphone, while it connects, live,
    taking turns, and with a sentence on its way. After every one the phone holds what it held before."""
    def go(phone):
        page = phone.page
        page.evaluate(RIG)
        for round_ in range(50):
            kind = round_ % 5
            page.evaluate(f"rig.hold.microphone = {str(kind == 0).lower()}; rig.hold.line = {str(kind == 1).lower()};"
                          f"rig.lineWorks = {str(kind == 2).lower()}; rig.hold.voice = {str(kind == 4).lower()};"
                          f"rig.hold.ticket = {str(kind == 4).lower()}")
            page.click("#call")
            if kind == 1:
                wait_until(page, f"rig.lineGates.length === {round_ // 5 + 1}")
            elif kind == 2:
                expect(page.locator("#call-path")).to_have_text("Live")
            elif kind >= 3:
                expect(page.locator("#call-path")).to_have_text("Taking turns")
            if kind == 4:
                page.evaluate("callState('thinking', ''); void sendCallSentence(new Blob(['x']))")
            page.click("#hang-up")
            wait_until(page, "!call.on")
            if kind == 0:
                page.wait_for_timeout(350)  # the microphone the phone was still opening
            if kind == 1:
                page.evaluate("rig.lineGates.at(-1)(true)")
                page.wait_for_timeout(50)
            assert page.evaluate("rig.open()") == NOTHING_OPEN, (round_, kind)
            expect(page.locator("#call-screen")).to_be_hidden()
        assert page.locator("#chat .msg.waiting").count() == 0

    await use(companion, USUAL, go, args=FAKE_MICROPHONE)


async def test_a_refused_microphone_or_a_forgotten_phone_ends_the_call_and_sends_nothing(companion, app):  # noqa: F811
    def go(phone):
        page = phone.page
        page.evaluate(RIG)
        page.evaluate("rig.refuseMicrophone = true")
        page.click("#call")
        expect(page.locator("#toast")).to_contain_text("Allow the microphone")
        assert page.evaluate("!call.on") and page.evaluate("rig.asked") == {"ticket": 0, "voice": 0, "speak": 0}
        page.evaluate("rig.refuseMicrophone = false")
        page.keyboard.press("Escape")
        taking_turns(page)
        wait_until(page, "rig.sockets.length === 1")
        page.evaluate("callState('thinking', ''); void sendCallSentence(new Blob(['one'])); rig.sockets[0].say({ type: 'asked', request_id: 'r1' })")
        page.evaluate("rig.sockets[0].say({ type: 'reply_text', request_id: 'r1', text: 'Once.' }); onEvent({ type: 'reply', request_id: 'r1', text: 'Once.' })")
        assert page.locator("#chat .msg.jarvis:not(.waiting)").all_inner_texts() == ["Once."], "one id, one message"
        page.evaluate("rig.sockets[0].say({ type: 'audio_end', has_audio: true })")
        page.evaluate("forget()")  # the PC no longer knows this phone
        assert page.evaluate("!call.on") and page.evaluate("rig.open()") == NOTHING_OPEN

    await use(companion, USUAL, go, args=FAKE_MICROPHONE)


async def test_the_apps_answer_to_an_earlier_call_is_not_taken_for_the_newest(companion, app):  # noqa: F811
    """Inside the Android app: the answer says which "open" it answers; an older one opens no line."""
    def go(phone):
        page = phone.page
        page.evaluate("theApp.connects = false")
        page.click("#call")  # A
        wait_until(page, "told.some((message) => message.do === 'open')")
        first = page.evaluate("told.find((message) => message.do === 'open').n")
        assert first, "every open has a number"
        page.click("#hang-up")
        wait_until(page, "!call.on")
        page.click("#call")  # B
        wait_until(page, "told.filter((message) => message.do === 'open').length === 2")
        page.evaluate(f"jarvisApp.say({{ type: 'open', ok: true, n: {first} }})")  # A's answer, late
        page.wait_for_timeout(200)
        assert page.evaluate("call.live") is None and page.inner_text("#call-path") == ""
        page.evaluate(f"jarvisApp.say({{ type: 'open', ok: true, n: {first + 1} }})")
        expect(page.locator("#call-path")).to_have_text("Live")
        page.click("#hang-up")
        wait_until(page, "!call.on")
        page.click("#call")  # C, with an app from before the numbers
        wait_until(page, "told.filter((message) => message.do === 'open').length === 3")
        page.evaluate("jarvisApp.say({ type: 'open', ok: true })")
        expect(page.locator("#call-path")).to_have_text("Live")
        page.click("#hang-up")

    await in_the_app(companion, go)
