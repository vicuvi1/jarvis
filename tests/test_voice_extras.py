"""Voice extras: words while you speak, names learned after a yes, dictation taken back, the
favourite microphone, only your voice, doubtful words before a risky step, two languages."""
import asyncio
import math
from types import SimpleNamespace

import numpy as np
import pytest

from brain.confirm import ConfirmGate
from brain.romanian import is_romanian
from plugins.mistakes import names
from tests.test_first_plugins import jarvis, say  # noqa: F401
from ui import dictated, hotkey
from voice import live_words, my_voice
from voice.audio import microphone_to_use
from voice.dictation import edit_command, spoken_commands
from voice.edge import EdgeFirst
from voice.parakeet import unsure_words
from voice.profiles import same_microphone
from voice.speech import in_pieces, voice_prompt


async def test_words_appear_while_talking_and_stop_with_the_turn(monkeypatch):
    monkeypatch.setattr(live_words, "FIRST_LOOK_SECS", 0.01)
    monkeypatch.setattr(live_words, "SHORTEST_WAIT_SECS", 0.01)
    heard = iter(["what", "what", "what time", "what time is it"])
    length, shown, going = [100], [], [True]

    def recording():
        length[0] += 100
        return np.zeros(length[0], dtype=np.int16)

    def show(text):
        shown.append(text)
        going[0] = text != "what time is it"

    await asyncio.wait_for(live_words.show_words(recording, lambda samples: next(heard), lambda: going[0], show), 5)
    assert shown == ["what", "what time", "what time is it"]


async def test_a_long_recording_is_not_transcribed_again_and_again(monkeypatch):
    monkeypatch.setattr(live_words, "FIRST_LOOK_SECS", 0)
    calls = []
    await live_words.show_words(lambda: np.zeros(20 * 16000, dtype=np.int16), calls.append, lambda: True, calls.append)
    assert calls == []


def test_dictation_commands():
    assert edit_command("Delete that.") == edit_command("scratch that") == "delete"
    assert edit_command("Undo that.") == "undo"
    assert edit_command("Please delete that file.") is None
    assert spoken_commands("capital letter b and all caps nasa, capital anna") == "B and NASA, Anna"
    assert spoken_commands("Paris is the capital of France") == "Paris is the capital of France"


class Keys:
    def __init__(self):
        self.taps = 0

    def tap(self, key):
        self.taps += 1


def test_the_last_piece_is_taken_back_once_and_only_where_it_was_typed(monkeypatch):
    window, keys = [7], Keys()
    monkeypatch.setattr(dictated, "type_text", lambda text, held: True)
    monkeypatch.setattr(dictated.keyboard, "Controller", lambda: keys)
    typed = dictated.Dictated(lambda: window[0])
    assert typed.type("Hello Ana", lambda: False)
    window[0] = 8
    assert typed.delete_last(lambda: False) and keys.taps == 0
    window[0] = 7
    assert typed.delete_last(lambda: False) == "" and keys.taps == len("Hello Ana ")
    assert typed.delete_last(lambda: False)
    assert [piece["text"] for piece in typed.recent()] == ["Hello Ana"]


def test_the_favourite_microphone_wins_while_it_is_there():
    devices = [{"index": 1, "name": "Webcam"}, {"index": 4, "name": "Headset (Galaxy Buds Hands-Fr"}]
    assert microphone_to_use(1, "Headset (Galaxy Buds Hands-Fr", devices) == 4
    assert microphone_to_use(1, "Headset (Galaxy Buds Hands-Fr", devices[:1]) == 1
    assert microphone_to_use(9, "", devices) is None
    assert same_microphone("Headset (Galaxy Buds Hands-Fr", "Headset (Galaxy Buds Hands-Free AG Audio)")
    assert not same_microphone("", "Webcam")


def test_the_words_the_recogniser_doubted():
    sure, unsure = math.log(0.95), math.log(0.2)
    assert unsure_words([" send", " it", " to", " Da", "na", "."], [sure, sure, sure, sure, unsure, sure]) == ["Dana"]
    assert unsure_words(["▁send", "▁it"], [sure, unsure]) == []


def test_a_doubtful_word_is_said_before_the_question():
    gate = ConfirmGate()
    gate.unsure = ["Dana", "today"]
    assert gate.with_doubt("Send the email to Dana?") == "I'm not sure I heard “Dana” right. Send the email to Dana?"
    assert gate.with_doubt("Delete the note?") == "Delete the note?"


def test_two_languages():
    assert is_romanian("Cât este ceasul acum?") and is_romanian("Alarma este gata")
    assert not is_romanian("The train to Brașov is late") and not is_romanian("Okay.")
    assert "English or Romanian" in voice_prompt("en", both=True) and "English or Romanian" not in voice_prompt("en")


async def test_the_other_voice_speaks_the_other_language():
    spoken = []

    class Voice:
        rate = pitch = ""

        def __init__(self, name):
            self.voice = name

        async def stream(self, text):
            spoken.append((self.voice, text))
            yield b"\0\0"

        def resting(self):
            return False

        def answered(self):
            pass

    class Service(EdgeFirst):
        async def stop_ttfb_metrics(self):
            pass

    service = Service()
    service.online = SimpleNamespace(reachable=lambda: True, check=lambda: None)
    service.edge, service.second, service.second_for = Voice("en"), Voice("ro"), is_romanian
    for text in ("It is five.", "Este ora cinci."):
        async for _ in service.run_tts(text, "c"):
            pass
    assert spoken == [("en", "It is five."), ("ro", "Este ora cinci.")]


def voices(monkeypatch):
    """A pretend model: the first sample says who speaks."""
    directions = {1: np.array([1.0, 0.1]), 2: np.array([0.0, 1.0])}
    monkeypatch.setattr(my_voice, "load_model", lambda: SimpleNamespace(
        embedding=lambda samples, sample_rate: directions[round(float(samples[0]) * 32768)]))


def said(who, secs=2):
    samples = np.zeros(secs * 16000, dtype=np.int16)
    samples[0] = who
    return samples


def test_only_my_voice(monkeypatch, tmp_path):
    voices(monkeypatch)
    file = tmp_path / "me.npy"
    assert my_voice.MyVoice(file).is_me(said(2))
    with pytest.raises(ValueError, match="at least 5"):
        my_voice.learn([said(1)] * 4, file)
    assert my_voice.learn([said(1)] * 6, file)["used"] == 6
    me = my_voice.MyVoice(file)
    assert me.is_me(said(1)) and not me.is_me(said(2))
    assert me.is_me(said(2)[:8000]), "too short to tell: never ignored"
    my_voice.forget(file)
    assert not file.exists()


def test_a_voice_print_that_would_ignore_the_user_is_refused(monkeypatch, tmp_path):
    voices(monkeypatch)
    with pytest.raises(ValueError, match="didn't recognise you"):
        my_voice.learn([said(1)] * 5 + [said(2)] * 2, tmp_path / "me.npy")
    assert not (tmp_path / "me.npy").exists()


def test_the_talk_button_counts_once_and_is_kept_from_other_apps(monkeypatch):
    class Listener:
        def __init__(self, **kwargs):
            self.suppressed = 0

        def suppress_event(self):
            self.suppressed += 1

    monkeypatch.setattr(hotkey.mouse, "Listener", Listener)
    monkeypatch.setattr(hotkey.keyboard, "Listener", Listener)
    calls = []
    button = hotkey.HoldButton("mouse_back", lambda: calls.append("down"), lambda: calls.append("up"))
    button._mouse(0x020B, SimpleNamespace(mouseData=2 << 16))
    assert calls == [] and button.listener.suppressed == 0
    button._mouse(0x020B, SimpleNamespace(mouseData=1 << 16))
    button._mouse(0x020C, SimpleNamespace(mouseData=1 << 16))
    key = hotkey.HoldButton("f8", lambda: calls.append("down"), lambda: calls.append("up"))
    for message in (0x0100, 0x0100, 0x0101):
        key._key(message, SimpleNamespace(vkCode=0x77))
    assert calls == ["down", "up", "down", "up"] and key.listener.suppressed == 3
    assert set(hotkey.TALK_BUTTONS) - {"off"} == set(hotkey.MOUSE_BUTTONS) | set(hotkey.TALK_KEYS)


def test_names_worth_learning():
    sent = "[id 1]\nFrom: me\nTo: Radu Haliga <r@x.ro>, info@shop.com\nSubject: x"
    assert names.people_written_to(sent) == ["Radu", "Haliga"]
    assert names.people_in_calendar("18:00 Dinner with Ilinca Buzatu\n19:00 Call the bank") == ["Ilinca", "Buzatu"]
    assert names.words_in_files(["Endocrin_1", "Endocrin 2", "Endocrin notes", "Bill"]) == ["Endocrin"]
    assert names.new_names(["Radu", "Haliga", "Ana", "haliga"], ["Call Radu"], {"buzatu"}) == ["Haliga"]


async def test_names_are_only_added_after_one_yes(jarvis):  # noqa: F811
    plugin = jarvis.manager.plugins["mistakes"].plugin
    asked, learned = [], []
    jarvis.manager.bus.subscribe("ask_yes", lambda question: later(asked.append(question)))
    jarvis.manager.bus.subscribe("learn_words", lambda event: later(learned.append(event["words"])))

    async def run_tool(name, args):
        text = "To: Radu Haliga <r@x.ro>" if name == "google__gmail_search" else ""
        return SimpleNamespace(is_error=not text, content=text)

    plugin.ctx.run_tool = run_tool
    await plugin.offer_names(1e9)
    await plugin.offer_names(1e9 + 60)
    assert len(asked) == 1 and "Haliga" in asked[0]["prompt"] and learned == []
    await asked[0]["run"]()
    assert learned == [["Radu", "Haliga"]]
    await plugin.offer_names(1e9 + 8 * 86400)
    assert len(asked) == 1


async def later(_):
    pass


def test_a_long_text_is_read_in_whole_sentences():
    pieces = in_pieces("One is here. " * 100)
    assert len(pieces) > 1 and all(piece.endswith(".") and len(piece) <= 620 for piece in pieces)
