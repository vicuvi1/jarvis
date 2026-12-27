"""The phone speaks in the right language, in the right place (round 3, brief 03). The voice for an answer on
the phone follows the answer's own language, both ways round; the words go only where the voice setting
allows; and when the PC sends no sound the phone shows the answer: it reads it out only with a voice that is
built into the phone, and only when the user allowed that at the PC."""
import pytest
from playwright.sync_api import expect

from brain.romanian import language_of
from tests.test_call_ownership import RIG
from tests.test_companion import companion, paired  # noqa: F401
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_phone_app import app  # noqa: F401
from tests.test_phone_page import FAKE_MICROPHONE, USUAL, use, wait_until
from voice import phone_tts, speech_plan

ANDREW, EMIL = "en-US-AndrewNeural", "ro-RO-EmilNeural"
ENGLISH = "The next train leaves in five minutes."
ROMANIAN = "Trenul pleacă în cinci minute."
MOSTLY_ROMANIAN = "Trenul spre Brașov pleacă în cinci minute, la linia nine."
MOSTLY_ENGLISH = "The meeting with Ioana is at five, la birou."
UNCLEAR = "15."
A_NAME = "Brașov."


def settings(language, both, **more):
    return {"language": language, "both_languages": both, "tts_engine": "edge", "edge_voice": ANDREW,
            "edge_voice_ro": EMIL, **more}


@pytest.mark.parametrize(("text", "language"), [
    (ENGLISH, "en"), (ROMANIAN, "ro"), (MOSTLY_ROMANIAN, "ro"), (MOSTLY_ENGLISH, "en"), (UNCLEAR, ""), (A_NAME, ""),
    ("OK.", ""), ("Take the train to Brașov.", "en"), ("Mâine plouă toată ziua.", "ro"),
])
def test_which_language_an_answer_is_in(text, language):
    assert language_of(text) == language


@pytest.mark.parametrize(("main", "both", "text", "known", "voice"), [
    ("ro", True, ENGLISH, "", ANDREW),  # the case that was wrong: Romanian first, an English answer
    ("ro", True, ROMANIAN, "", EMIL),
    ("en", True, ROMANIAN, "", EMIL),
    ("en", True, ENGLISH, "", ANDREW),
    ("ro", True, MOSTLY_ENGLISH, "", ANDREW),
    ("en", True, MOSTLY_ROMANIAN, "", EMIL),
    ("ro", True, UNCLEAR, "", EMIL),  # unclear: the main language
    ("en", True, UNCLEAR, "", ANDREW),
    ("ro", True, UNCLEAR, "en", ANDREW),  # unclear: the language of the answer before
    ("en", True, A_NAME, "ro", EMIL),
    ("ro", True, ROMANIAN, "en", EMIL),  # a clear answer never follows the one before
    ("en", False, ROMANIAN, "ro", ANDREW),  # one language: it stays
    ("ro", False, ENGLISH, "en", EMIL),
    ("en", False, UNCLEAR, "", ANDREW),
    ("ro", False, UNCLEAR, "", EMIL),
])
async def test_the_voice_follows_the_answer_both_ways_round(monkeypatch, main, both, text, known, voice):
    asked = []

    async def edge(text, voice, **tuned):
        asked.append(voice)
        return b"mp3"

    monkeypatch.delenv("TTS_ENGINE", raising=False)
    monkeypatch.setattr(phone_tts, "_edge_mp3", edge)
    assert phone_tts.pick_edge_voice(text, settings(main, both), known) == voice
    spoken = await phone_tts.speak_for_phone(text, settings(main, both), known)
    assert asked == [voice] and spoken.audio == b"mp3" and spoken.voice == "pc"
    assert spoken.language == ("ro" if voice == EMIL else "en")


@pytest.fixture
def providers(monkeypatch):
    """Every way out to a voice service, counted. fails: the names of those that are down."""
    calls, fails = [], set()

    async def edge(text, voice, **tuned):
        calls.append(("edge", voice, tuned))
        if "edge" in fails:
            raise OSError("down")
        return b"edge-mp3"

    async def openai(text, settings):
        calls.append(("openai",))
        if "openai" in fails:
            raise OSError("down")
        return b"openai-mp3"

    monkeypatch.delenv("TTS_ENGINE", raising=False)
    monkeypatch.setattr(phone_tts, "_edge_mp3", edge)
    monkeypatch.setattr(phone_tts, "_openai_mp3", openai)
    monkeypatch.setattr(speech_plan, "env_var", lambda name: "")
    return calls, fails


async def test_the_words_go_only_where_the_voice_setting_allows(providers, monkeypatch):
    calls, fails = providers
    for engine in ("auto", "edge"):
        assert (await phone_tts.speak_for_phone(ENGLISH, settings("ro", True, tts_engine=engine))).audio == b"edge-mp3"
    assert [call[:2] for call in calls] == [("edge", ANDREW)] * 2
    calls.clear()

    local = await phone_tts.speak_for_phone(ENGLISH, settings("ro", True, tts_engine="kokoro"))
    assert local == phone_tts.Spoken(b"", "en", "text") and calls == [], "local only: nothing goes online"
    no_key = await phone_tts.speak_for_phone(ROMANIAN, settings("en", True, tts_engine="openai"))
    assert no_key == phone_tts.Spoken(b"", "ro", "text") and calls == [], "no key: no other online voice instead"

    monkeypatch.setattr(speech_plan, "env_var", lambda name: "key")
    assert (await phone_tts.speak_for_phone(ENGLISH, settings("en", False, tts_engine="openai"))).audio == b"openai-mp3"
    fails.add("openai")
    down = await phone_tts.speak_for_phone(ENGLISH, settings("en", False, tts_engine="openai"))
    assert down == phone_tts.Spoken(b"", "en", "text"), "a paid voice that is down: text, never another service"
    assert calls == [("openai",)] * 2

    calls.clear()
    monkeypatch.setenv("TTS_ENGINE", "kokoro")  # this PC narrows the choice
    assert (await phone_tts.speak_for_phone(ENGLISH, settings("en", False, tts_engine="auto"))).voice == "text"
    monkeypatch.setenv("TTS_ENGINE", "openai")  # and may never widen it
    assert (await phone_tts.speak_for_phone(ENGLISH, settings("en", False, tts_engine="kokoro"))).voice == "text"
    assert calls == []
    monkeypatch.delenv("TTS_ENGINE")

    fails.add("edge")
    assert await phone_tts.speak_for_phone(ENGLISH, settings("en", False)) == phone_tts.Spoken(b"", "en", "text")
    assert await phone_tts.speak_for_phone(ENGLISH, settings("de", False)) == phone_tts.Spoken(b"", "de", "text")
    assert len(calls) == 1, "a language without an online voice opens no connection"


async def test_a_saved_voice_that_is_none_of_ours_and_the_users_speed(providers):
    calls, _ = providers
    await phone_tts.speak_for_phone(ENGLISH, settings("ro", True, edge_voice="xx-Nobody", edge_rate="+10%", edge_pitch="-5Hz"))
    await phone_tts.speak_for_phone(ROMANIAN, settings("en", True, edge_voice_ro="", edge_rate="fast", edge_pitch="+0Hz"))
    assert calls == [("edge", "en-US-AndrewMultilingualNeural", {"rate": "+10%", "pitch": "-5Hz"}), ("edge", EMIL, {})]
    assert await phone_tts.speak_mp3("Hello there.\n---\n| a | table |", settings("en", False)) == b"edge-mp3"
    assert await phone_tts.speak_mp3("", settings("en", False)) == b""
    assert phone_tts.silent_mp3()[:3] in (b"ID3", b"\xff\xfb\x90", b"\xff\xf3\x84") or phone_tts.silent_mp3()[0] == 0xFF


async def test_the_pc_decides_what_the_phone_may_do_with_an_answer(companion, monkeypatch):  # noqa: F811
    one, other = await paired(companion, "1111"), await paired(companion, "2222")
    app_settings = companion.ctx.settings.app_settings
    for key, value in settings("en", True).items():
        app_settings.set(key, value)
    sound, spoke = [b"mp3"], []

    async def speak(text, language=""):
        spoke.append(language)
        return sound[0]

    monkeypatch.setattr(companion, "speak", speak)

    async def read(text, headers, **body):
        answer = await companion.client.post("/api/speak", json={"text": text, **body}, headers=headers)
        return answer.status, answer.headers.get("X-Jarvis-Voice"), answer.headers.get("X-Jarvis-Language"), await answer.read()

    assert await read(ROMANIAN, one, v=2) == (200, "pc", "ro", b"mp3")
    assert await read(UNCLEAR, one, v=2) == (200, "pc", "ro", b"mp3"), "unclear: this phone's answer before"
    assert await read(UNCLEAR, other, v=2) == (200, "pc", "en", b"mp3"), "the other phone has its own"
    assert spoke == ["ro", "ro", "en"]

    sound[0] = b""
    assert await read(ENGLISH, one, v=2) == (204, "text", "en", b"")
    status, voice, _, quiet = await read(ENGLISH, one)  # a page from before the rules: it would read it out itself
    assert (status, voice) == (200, None) and quiet == phone_tts.silent_mp3() and quiet
    app_settings.set("phone_own_voice", True)
    assert await read(ROMANIAN, one, v=2) == (204, "phone", "ro", b"")
    assert (await read(ROMANIAN, one))[0] == 200, "an old page still gets silence, never the leave to speak"
    companion.manager.private = True
    assert (await read(ROMANIAN, one, v=2))[:2] == (204, "text"), "nothing in private chat"


VOICES = """(voices) => {
  window.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } };
  rig.with = [];
  speechSynthesis.speak = (line) => { if (line.text) { rig.said.push(line.text); rig.with.push(line.voice?.name || "the browser's own"); } };
  speechSynthesis.getVoices = () => rig.voices;
  rig.voices = voices;
  rig.speak = { status: 204, voice: "text", language: "en", sound: null };
  const real = window.fetch;
  window.fetch = (path, options) => {
    if (path !== "/api/speak") return real(path, options);
    rig.asked.speak += 1;
    rig.sentV = JSON.parse(options.body).v;
    if (rig.speak.fails) return Promise.reject(new TypeError("gone"));
    const headers = { "X-Jarvis-Voice": rig.speak.voice, "X-Jarvis-Language": rig.speak.language };
    return Promise.resolve(new Response(rig.speak.sound, { status: rig.speak.status, headers }));
  };
}"""
ON_THE_PHONE = {"name": "Built in", "lang": "ro-RO", "localService": True}
FROM_THE_NET = {"name": "Online", "lang": "ro-RO", "localService": False}
DOES_NOT_SAY = {"name": "Unknown", "lang": "ro-RO"}
ENGLISH_ONLY = {"name": "English built in", "lang": "en-US", "localService": True}


def an_answer(page, text="Trenul pleacă în cinci minute."):
    page.evaluate(f"addActs(addMessage('jarvis', {text!r}), {text!r})")
    return page.locator("#chat .acts button[aria-label='Read aloud']").last


async def test_read_aloud_never_uses_a_voice_the_pc_did_not_allow(companion, app):  # noqa: F811
    def go(phone):
        page = phone.page
        page.evaluate(RIG)
        page.evaluate(VOICES, [ON_THE_PHONE])
        read, note = an_answer(page), page.locator("#chat .voice-kind").last

        def tap(voice="text", language="ro", voices=(ON_THE_PHONE,), **more):
            page.evaluate("([speak, voices]) => { Object.assign(rig.speak, { fails: false }, speak); rig.voices = voices; }",
                          [{"voice": voice, "language": language, **more}, list(voices)])
            read.click()
            page.wait_for_timeout(250)

        tap("text")  # the PC's voice can't come, and the user allowed no other
        expect(note).to_have_text("Text only")
        expect(page.locator("#toast")).to_contain_text("Local voice unavailable")
        assert page.evaluate("rig.sentV") == 2
        tap("phone")  # allowed, and the phone has a voice of its own for Romanian
        expect(note).to_have_text("Phone voice · Romanian")
        assert page.evaluate("[rig.said, rig.with]") == [["Trenul pleacă în cinci minute."], ["Built in"]]
        page.evaluate("stopReading()")
        for voices in ([FROM_THE_NET], [DOES_NOT_SAY], [ENGLISH_ONLY], []):  # allowed, but no such voice on the phone
            tap("phone", voices=voices)
            expect(note).to_have_text("Text only")
        tap("phone", language="")  # the PC didn't say which language
        tap(fails=True)  # no connection
        expect(page.locator("#toast")).to_contain_text("didn't come through")
        tap("pc", status=200, sound="not a sound")  # a sound the phone can't play
        expect(note).to_have_text("Text only")
        assert page.evaluate("rig.said.length") == 1, "only the allowed voice ever spoke the answer"

        page.evaluate("rig.voices = []; rig.speak.voice = 'phone'; rig.speak.status = 204; rig.speak.sound = null")
        read.click()  # the phone lists its voices a moment later
        page.evaluate("setTimeout(() => { rig.voices = [{ name: 'Late', lang: 'ro-RO', localService: true }]; speechSynthesis.dispatchEvent(new Event('voiceschanged')); }, 200)")
        expect(note).to_have_text("Phone voice · Romanian")
        assert page.evaluate("rig.with.at(-1)") == "Late"
        page.evaluate("stopReading(); rig.voices = []")
        read.click()
        read.click()  # stopped before the voices came: nothing is said afterwards
        page.evaluate("rig.voices = [{ name: 'Too late', lang: 'ro-RO', localService: true }]; speechSynthesis.dispatchEvent(new Event('voiceschanged'))")
        page.wait_for_timeout(300)
        assert page.evaluate("rig.said.length") == 2

    await use(companion, USUAL, go)


async def test_a_call_shows_an_answer_it_may_not_speak_and_plays_a_lost_sound_once_more(companion, app):  # noqa: F811
    def go(phone):
        page = phone.page
        page.evaluate(RIG)
        page.evaluate(VOICES, [ON_THE_PHONE])
        page.click("#call")
        expect(page.locator("#call-path")).to_have_text("Taking turns")
        wait_until(page, "rig.sockets.length === 1")
        assert "v=2" in page.evaluate("rig.sockets[0].url")
        voice, again = page.locator("#call-voice"), page.locator("#call-again")

        def answered(text, **end):
            page.evaluate("""([text, end]) => {
              callState('thinking', ''); void sendCallSentence(new Blob(['x']));
              rig.sockets[0].say({ type: 'asked', request_id: text });
              rig.sockets[0].say({ type: 'reply_text', request_id: text, text });
              rig.sockets[0].say({ type: 'audio_end', request_id: text, ...end });
            }""", [text, end])
            page.wait_for_timeout(200)

        answered("Unu.", has_audio=False, voice="text", language="ro")
        expect(voice).to_have_text("Text only")
        expect(page.locator("#call-words")).to_have_text("Unu.")
        assert page.evaluate("[rig.said.length, call.state]") == [0, "listening"] and again.is_hidden()
        answered("Doi.", has_audio=False)  # a PC from before the rules says nothing about it
        assert page.evaluate("rig.said.length") == 0
        answered("Trei.", has_audio=False, voice="phone", language="ro")
        expect(voice).to_have_text("Phone voice · Romanian")
        assert page.evaluate("[rig.said, rig.with, call.state]") == [["Trei."], ["Built in"], "speaking"]
        page.click("#call-shape")  # a tap stops it
        assert page.evaluate("call.state") == "listening"
        answered("Patru.", has_audio=True, voice="pc", language="ro")
        expect(voice).to_have_text("PC voice · Romanian")

        page.evaluate("rig.speak = { status: 200, voice: 'pc', language: 'ro', sound: 'not a sound' }; void callSpeak('Cinci.')")
        expect(again).to_be_visible()  # the sound came but didn't play: once more, without asking Jarvis again
        expect(voice).to_have_text("Text only")
        before = page.evaluate("rig.asked")
        page.evaluate("rig.speak = { status: 204, voice: 'phone', language: 'ro', sound: null }")
        again.click()
        expect(voice).to_have_text("Phone voice · Romanian")
        after = page.evaluate("rig.asked")
        assert (after["speak"], after["voice"]) == (before["speak"] + 1, before["voice"]) and again.is_hidden()
        assert page.evaluate("rig.said") == ["Trei.", "Cinci."]

        page.evaluate("rig.voices = []; void speakOrListen('Șase.', { voice: 'phone', language: 'ro' })")
        page.click("#hang-up")  # ended while the phone looked for its voice
        page.evaluate("rig.voices = [{ name: 'Too late', lang: 'ro-RO', localService: true }]; speechSynthesis.dispatchEvent(new Event('voiceschanged'))")
        page.wait_for_timeout(300)
        assert page.evaluate("rig.said") == ["Trei.", "Cinci."] and voice.is_hidden() and not page.evaluate("call.on")

    await use(companion, USUAL, go, args=FAKE_MICROPHONE)
