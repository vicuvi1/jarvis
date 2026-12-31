"""Hearing and speaking English and Romanian as people really talk: which voice speaks an answer, yes, no and
stop in other words, names that stay the user's, and a phrase or a question that broke off in the middle."""
import asyncio
from types import SimpleNamespace

import aiohttp
import pytest

from brain.confirm import is_no, is_stop, is_yes
from brain.romanian import COMMANDS, is_romanian, language_of
from tests.test_reply_cache import Voice as CachedVoice
from tests.test_speech_recovery import Voice, audio
from voice import edge, phone_tts, speech
from voice.custom_words import fix_words
from voice.delivery import for_the_voice
from voice.dictation import spoken_commands
from voice.edge import EdgeVoice
from voice.live_call import LiveCall
from voice.name import says_name
from voice.reply_cache import allowed

# Which language an answer is in


@pytest.mark.parametrize("text", [
    "Am trimis emailul.", "Am trimis mesajul către Ana.", "Am găsit trei rezultate.", "Am pornit muzica.",
    "Am oprit sunetul.", "A fost trimis.", "A plouat toată ziua.", "Cronometrul a pornit.", "Am notat.",
    "Sigur, imediat.", "Următoarea.", "Pauză.", "Mai tare.", "Mai încet.", "Nu am găsit nimic.", "Deschid Spotify.",
    "Mulțumesc!", "Salut!", "Trenul are zece minute întârziere.", "I-am trimis mesajul.", "Ți-am pus o alarmă.",
    "Am rezolvat.", "Am deschis Chrome.", "Ok, am salvat.", "Ana are examen la cinci.", "Uite ce am găsit.",
    "Volumul e la 40.", "Este ora 14:05.", "Merge mai departe.", "Cea de dinainte.", "Bine, nu fac asta.",
])
def test_a_romanian_answer_gets_the_romanian_voice(text):
    assert language_of(text) == "ro" and is_romanian(text)


@pytest.mark.parametrize("text", [
    "Take the train to Brașov.", "I am in Paris right now.", "Set an alarm for 9 am.", "Are you at home?",
    "A new email from Mihai.", "A beautiful day is here.", "The AI model works.", "Rio de Janeiro is sunny.",
    "La La Land is a movie.", "Your flight to Cluj is on time.", "Playing Spotify.", "The follow-up is at nine.",
    "Chișinău, 5 degrees.",
])
def test_an_english_answer_keeps_the_english_voice(text):
    assert language_of(text) == "en"


@pytest.mark.parametrize("text", ["15.", "Brașov.", "OK.", "Ana.", "Spider-Man.", "Rio de Janeiro."])
def test_a_name_or_a_number_belongs_to_neither(text):
    assert language_of(text) == ""


# Yes, no and stop

SEND = "Send the email to Ana? Say yes or no."


@pytest.mark.parametrize("text", [
    "Sigur că da.", "Bineînțeles.", "Da, dă-i drumul.", "Da, mulțumesc.", "Da, poți.", "Da, trimite-l acum.",
    "Yes, go for it.", "Yes, that's correct.", "Yes, exactly.", "Yes, I’m sure.", "Uh, yes.", "Um, yeah.",
    "Yes, Jarvis.", "Jarvis, yes.",
])
def test_more_ways_to_say_yes(text):
    assert is_yes(text, SEND) and not is_no(text)


@pytest.mark.parametrize("text", [
    "Yes?", "Bine.", "Exact.", "Um.", "Jarvis.", "Uh, yes, but later.", "Da, șterge.", "Da, sună.", "Da, pornește.",
    "Da, nu.", "Yes, exactly what?", "Yes, I'm sure he left.", "Da, trimite-l mâine.", "Jarvis, yes or no?",
])
def test_what_is_no_clear_yes_never_approves(text):
    assert not is_yes(text, SEND)


def test_a_romanian_yes_with_its_verb_fits_a_romanian_question():
    assert is_yes("Da, pornește.", "Pornesc sunetul? Spune da sau nu.")
    assert not is_yes("Da, trimite.", "Pornesc sunetul? Spune da sau nu.")


@pytest.mark.parametrize("text", [
    "Uh, no.", "Um, no.", "Actually, no.", "Wait, no.", "Better not.", "I'd rather not.", "Please don't.",
    "Not yet.", "Leave it.", "Skip it.", "I changed my mind.", "Jarvis, no.", "Mai bine nu.", "Ba nu.", "Da, nu.",
])
def test_more_ways_to_say_no(text):
    assert is_no(text) and not is_yes(text, SEND)


@pytest.mark.parametrize("text", [
    "Please don't forget to buy milk.", "Actually, no problem.", "Leave it open.", "Skip it to the next song.",
    "I changed my mind about the movie.", "Not yet, what time is it?", "Da, nu știu.", "Oprește muzica.",
])
def test_a_sentence_about_something_else_is_no_no(text):
    assert not is_no(text)


@pytest.mark.parametrize("text", [
    "Taci din gură.", "Termină.", "Stai puțin.", "Stai un pic.", "Bine, gata.", "Așteaptă puțin.",
    "That's enough, thanks.", "Okay, stop, thank you.",
])
def test_more_ways_to_say_stop(text):
    assert is_stop(text)


@pytest.mark.parametrize("text", ["Termină lista.", "Stai puțin cu mine.", "Thanks.", "Bine.", "Bine, mersi."])
def test_these_are_no_stop(text):
    assert not is_stop(text)


# Words that stay what the user said


@pytest.mark.parametrize("text, custom", [
    ("Daniel called", ["Daniela"]), ("Gabriela called", ["Gabriel"]), ("Cristian is here", ["Cristina"]),
    ("Alexandra wrote", ["Alexandru"]), ("Marian called", ["Maria"]), ("Eugen called", ["Eugenia"]),
    ("Call dana now", ["Diana"]), ("Open the code", ["Codex"]),
])
def test_another_persons_name_is_never_put_in(text, custom):
    assert fix_words(text, custom) == text


def test_a_near_miss_is_still_fixed_and_eats_no_other_word():
    assert fix_words("Andre is here", ["Andrei"]) == "Andrei is here"
    assert fix_words("Open sportify", ["Spotify"]) == "Open Spotify"
    assert fix_words("Kishino weather", ["Chișinău"]) == "Chișinău weather"
    assert fix_words("Call anna maria", ["Ana-Maria"]) == "Call Ana-Maria"


@pytest.mark.parametrize("text", [
    "We launched a new line of shoes.", "The new line is great.", "Our brand new line opens Monday.",
    "It's in a new paragraph.", "They have new lines of shoes.",
])
def test_a_new_line_of_shoes_is_dictated_as_words(text):
    assert spoken_commands(text) == text


def test_new_line_is_still_a_command():
    assert spoken_commands("Hi Ana, new line, how are you?") == "Hi Ana,\nhow are you?"
    assert spoken_commands("Done. New paragraph. Next") == "Done.\n\nNext"


def test_a_greeting_before_the_name_wakes_jarvis():
    for text in ("Good morning Jarvis", "Hey there Jarvis", "Bună dimineața, Jarvis", "Bună Jarvis, ce faci?"):
        assert says_name(text), text
    for text in ("Good morning everyone", "Bună dimineața", "I told Jarvis about it"):
        assert not says_name(text), text


# What is written is not always what is said


@pytest.mark.parametrize("written, said", [
    ("See https://www.kayak.com/flights?a=1&b=2.", "See kayak.com."),
    ("Read [the article](https://bbc.co.uk/x_y) today.", "Read the article today."),
    ("**Bold** and `code`.", "Bold and code."), ("Done! 🎉", "Done!"), ("- milk\n- eggs", "milk\neggs"),
    ("Uite https://digi24.ro/stiri.", "Uite digi24.ro."),
    ("It's -5 degrees - cold, 5 * 3 is 15.", "It's -5 degrees - cold, 5 * 3 is 15."),
])
def test_signs_and_addresses_are_not_read_out(written, said):
    assert for_the_voice(written) == said


async def test_the_phone_hears_the_words_without_the_signs(monkeypatch):
    asked = []

    async def place(_place, text, _settings, _language):
        asked.append(text)
        return b"mp3"

    monkeypatch.setattr(phone_tts, "_place_mp3", place)
    await phone_tts.speak_for_phone("**Done.** See https://www.kayak.com/a/b?c=1.", {"tts_engine": "edge"})
    await phone_tts.speak_for_phone("This is a sentence. " * 100, {"tts_engine": "edge"})
    assert asked[0] == "Done. See kayak.com."
    assert len(asked[1]) <= phone_tts.MAX_SPEAK_CHARS and asked[1].endswith("sentence.")


# A phrase that breaks off


def edge_line(*messages):
    header = b"X-RequestId:1\r\nContent-Type:audio/mpeg\r\nPath:audio\r\n"
    steps = {"sound": SimpleNamespace(type=aiohttp.WSMsgType.BINARY,
                                      data=len(header).to_bytes(2, "big") + header + b"PCM!"),
             "end": SimpleNamespace(type=aiohttp.WSMsgType.TEXT, data="Path:turn.end\r\n\r\n"),
             "closed": SimpleNamespace(type=aiohttp.WSMsgType.CLOSED, data=None)}
    waiting = iter([steps[one] for one in messages])

    async def nothing(*_):
        pass

    async def receive():
        return next(waiting)

    return SimpleNamespace(closed=False, send_str=nothing, receive=receive, close=nothing)


async def test_a_line_that_closes_in_the_middle_of_a_phrase_is_no_whole_phrase(monkeypatch):
    monkeypatch.setattr(edge, "Mp3Decoder", lambda: SimpleNamespace(feed=lambda data: data or b""))
    voice = Voice()
    voice.edge = EdgeVoice("en-US-BrianNeural")

    async def opened():
        return edge_line("sound", "closed"), edge.time.monotonic()

    monkeypatch.setattr(voice.edge, "_open_configured_ws", opened)
    voice.edge.prepare()
    await asyncio.sleep(0)
    assert audio(await voice.say("Done.")) == b"PCM!"
    assert not voice.phrase_complete and not voice._replies  # half a phrase is never kept
    assert voice.failures and voice.failures[0][1] == "Done." and voice.failures[0][3]  # "Say it again"


# The phone's live line


class Line:
    def __init__(self):
        self.asked, self.cuts = [], 0
        self.call = LiveCall(self.ask, self.cut)
        self.call.gate = SimpleNamespace(held=False, always_open=True, listen=lambda *_: None,
                                         open_while_speaking=lambda: None, guard_after_speaking=lambda _: None)
        self.call.tell = lambda _: None

    async def ask(self, text, _request_id):
        self.asked.append(text)

    async def cut(self):
        self.cuts += 1

    async def half(self, text):
        self.call.gate.held = True
        await self.call.heard(text)
        self.call.gate.held = False


@pytest.mark.parametrize("what_followed", ["noise", "too short", "mm-hmm"])
async def test_half_a_question_is_asked_when_only_a_noise_followed(what_followed):
    line = Line()
    line.call.asked = "before" if what_followed == "mm-hmm" else ""
    await line.half("What's the weather in Cluj")
    assert line.asked == []
    if what_followed == "noise":
        line.call.nothing_heard()
    elif what_followed == "too short":
        line.call.user_stopped(False)
    else:
        await line.call.heard("Mm-hmm.")
    await asyncio.sleep(0.01)
    assert line.asked == ["What's the weather in Cluj"] and line.call.said_before == ""
    line.call.nothing_heard()
    await asyncio.sleep(0.01)
    assert len(line.asked) == 1


async def test_two_halves_are_still_one_question_and_a_stop_asks_nothing():
    line = Line()
    await line.half("What's the weather")
    await line.call.heard("in Cluj tomorrow?")
    assert line.asked == ["What's the weather in Cluj tomorrow?"]
    await line.half("And what about")
    await line.call.heard("Stop.")
    line.call.nothing_heard()
    await asyncio.sleep(0.01)
    assert len(line.asked) == 1


# Romanian answers that are ready as sound


def test_the_fixed_romanian_answers_are_kept_and_made_ahead():
    fixed = {command.reply for command in COMMANDS if command.reply and "{" not in command.reply}
    assert fixed and all(allowed(one) for one in fixed), fixed
    assert all(allowed(one) for one in speech.WARM_PHRASES_RO)
    assert allowed("Volumul e la 40.") and allowed("Este ora 14:05.")
    assert not allowed("Am trimis mesajul către Ana.") and not allowed("Volumul e la 40 pentru Ana.")
    assert speech.phrases_to_warm("ro", False) == speech.WARM_PHRASES_RO
    assert speech.phrases_to_warm("en", False) == speech.WARM_PHRASES
    assert set(speech.phrases_to_warm("ro", True)) == {*speech.WARM_PHRASES, *speech.WARM_PHRASES_RO}
    assert speech.phrases_to_warm("de", False) == ()


async def test_a_warm_romanian_answer_is_not_made_again():
    voice = CachedVoice()
    assert await speech.warm_phrases(voice, lambda: True, speech.WARM_PHRASES_RO, pause=0) == len(speech.WARM_PHRASES_RO)
    made = voice.calls
    assert [frame async for frame in voice.run_tts("Am oprit sunetul.", "reply")]
    assert voice.calls == made
