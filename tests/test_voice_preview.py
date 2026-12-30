"""Natural voice 04: Preview speaks with the voice a reply would get (same plan, same factory),
says who really spoke, saves nothing, and sends the user's names to no online voice. Also: the
labels say what the default is, the benchmark uses the default voice, and a common reply's
clip is kept apart for everything that changes its sound."""
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from playwright import sync_api

from core.settings import DEFAULTS
from scripts import speech_bench as bench_script
from tests.desktop_page import chromium, open_page
from tests.test_edge_tts import Local, StandInEdge
from tests.test_reply_cache import Voice as CachedVoice
from ui.app import voice_draft
from voice import profiles, speech, speech_plan
from voice.edge import EdgeFirst
from voice.reply_cache import ReplyCache
from voice.speech import voice_for

ROOT = Path(__file__).parents[1]
DRAFT = DEFAULTS | {"language": "en", "tts_engine": "auto", "edge_voice": "en-GB-RyanNeural",
                    "edge_rate": "+10%", "edge_pitch": "-5Hz", "speech_chunking": "current"}
NAMES = "Brașov = Brashov, Ioana = Yo-ana"


class RecordingEdge(StandInEdge):
    def __init__(self, voice, rate, pitch):
        super().__init__()
        self.voice, self.rate, self.pitch = voice, rate, pitch
        self.texts = []

    async def stream(self, text):
        self.texts.append(text)
        async for piece in super().stream(text):
            yield piece


class Spoken(ReplyCache, EdgeFirst, Local):
    """What make_tts gives: an online voice first when it got one, the local one behind it."""

    def __init__(self, online, online_only):
        super().__init__()
        self.order, self.online_only = online, online_only
        self.edge = next((voice for voice in online if voice.place == "edge"), None)
        self.online = SimpleNamespace(reachable=lambda: True, check=lambda: None)


@pytest.fixture
def made(monkeypatch):
    """Every voice the preview builds: (arguments of make_tts, the voice)."""
    built = []

    def make_tts(language, name, voice, online, online_only, chunking):
        built.append(((language, name, voice, [one.sounds() for one in online], online_only, chunking),
                      Spoken(online, online_only)))
        return built[-1][1]

    monkeypatch.delenv("TTS_ENGINE", raising=False)
    monkeypatch.setattr(profiles, "make_tts", make_tts)
    monkeypatch.setattr(profiles, "EdgeVoice", RecordingEdge)
    return built


async def test_preview_builds_the_voice_exactly_as_a_reply_does(made):
    """Before: make_tts(language, mode, voice) without the online voice, so with Andrew
    chosen the preview played Kokoro."""
    pcm, _, heard = await profiles.preview(DRAFT)
    args, voice = made[0]
    plan = speech_plan.plan_speech(DRAFT)
    assert args == ("en", DRAFT["tts"], voice_for(DRAFT), [f"{plan.voice} +10% -5Hz"], False, "current")
    assert pcm == b"edge" and voice.spoken == []
    assert heard == "You heard Ryan (male, UK), one of Microsoft's online voices."


async def test_the_backup_preview_and_local_only_build_no_online_voice(made):
    for draft, backup in ((DRAFT, True), (DRAFT | {"tts_engine": "kokoro"}, False)):
        pcm, _, heard = await profiles.preview(draft, backup=backup)
        assert pcm == b"ko" and heard == "You heard the voice on this PC."
    assert [args[3:5] for args, _ in made] == [([], False), ([], False)]


async def test_when_the_online_voice_fails_the_preview_says_who_spoke(made, monkeypatch):
    class Silent(RecordingEdge):
        def __init__(self, *args):
            super().__init__(*args)
            self.fail = True

    monkeypatch.setattr(profiles, "EdgeVoice", Silent)
    pcm, _, heard = await profiles.preview(DRAFT)
    assert pcm == b"ko"
    assert heard.startswith("Microsoft's online voices didn't speak (") and heard.endswith("so you heard the voice on this PC.")


async def test_the_users_names_go_only_to_the_voice_on_this_pc(made):
    await profiles.preview(DRAFT, names=NAMES)
    online = made[0][1].edge.texts
    assert online == [profiles.SAMPLE]
    await profiles.preview(DRAFT, names=NAMES, backup=True)
    assert "Brashov" in made[1][1].spoken[0] or "Yo-ana" in made[1][1].spoken[0]


async def test_a_voice_that_is_billed_is_not_previewed(made, monkeypatch):
    monkeypatch.setattr(speech_plan, "env_var", lambda name: "key")
    with pytest.raises(ValueError, match="would be billed"):
        await profiles.preview(DRAFT | {"tts_engine": "openai"})
    assert made == []
    await profiles.preview(DRAFT | {"tts_engine": "openai"}, backup=True)
    assert made[0][0][3:5] == ([], False)
    # Behind another voice it isn't reached either
    await profiles.preview(DRAFT | {"voice_order": ["edge", "openai", "local"]})
    assert made[1][0][3] == ["en-GB-RyanNeural +10% -5Hz"]


def test_only_values_the_page_offers_reach_the_preview():
    draft = voice_draft({"tts_engine": "auto", "edge_voice": "en-GB-RyanNeural", "edge_rate": " +10% ",
                         "edge_pitch": "loud", "speech_chunking": "everything", "language": "xx",
                         "edge_voice_ro": "https://example.invalid", "voice_order": ["cartesia", "x", "local", "edge"],
                         "cartesia_voice": "https://example.invalid", "cartesia_voice_ro": ""})
    assert draft == {"voice_order": ["cartesia", "local"], "cartesia_voice_ro": "", "edge_voice": "en-GB-RyanNeural", "edge_rate": "+10%"}
    assert voice_draft(None) == {} and voice_draft("x") == {}


async def test_mute_ends_a_preview(monkeypatch):
    writes = []
    gate = SimpleNamespace(held=False, muted=False, talking_secs=None, recent=[])

    async def write(frame):
        writes.append(frame)
        engine.muted = True
        return True

    async def some_sound(*args):
        return bytes(96000), 24000, "You heard the voice on this PC."

    output = SimpleNamespace(sample_rate=24000, write_audio_frame=write, echo=SimpleNamespace(measurements=None))
    engine = SimpleNamespace(gate=gate, output=output, status="idle", checking=False, muted=False, pair="Mic / Speakers",
                             cancel_check=False, on_event=lambda event: None,
                             manager=SimpleNamespace(app_settings=dict(DRAFT)))
    monkeypatch.setattr(profiles, "preview", some_sound)
    result = await profiles.check_sound(engine, "en", "natural", "af_heart", False)
    assert result == {"error": "Sound check stopped."} and len(writes) == 1
    assert not engine.checking


# The page

def test_a_preview_saves_nothing_and_sends_what_the_fields_show():
    with sync_api.sync_playwright() as playwright:
        browser = chromium(playwright)
        try:
            preview_in_the_page(browser)
        finally:
            browser.close()


def preview_in_the_page(browser):
    answers = {"sound_check": {"message": "You heard the voice on this PC. Nothing was changed by this preview."}}
    page, errors = open_page(browser, width=1440, height=900, reduced=True, answers=answers)
    page.evaluate("openSettings('voice')")
    page.evaluate("$('edge-rate').value = 15")
    for button, backup in (("preview-voice", False), ("preview-backup", True)):
        page.evaluate(f"document.getElementById('{button}').click()")
        page.wait_for_function("document.getElementById('sound-check').textContent.startsWith('You heard')")
        page.evaluate("document.getElementById('sound-check').textContent = ''")
        call = [call for call in page.evaluate("window.calls") if call[0] == "sound_check"][-1]
        assert call[4] is False and call[6] is False and call[8] is backup
        assert call[7]["edge_rate"] == "+15%" and set(call[7]) == {
            "voice_order", "edge_voice", "edge_voice_ro", "edge_rate", "edge_pitch", "speech_chunking", "cartesia_voice", "cartesia_voice_ro"}
    assert [call for call in page.evaluate("window.calls") if call[0] == "save_settings"] == []
    assert page.inner_text("#preview-voice") == "Preview selected voice"
    assert page.inner_text("#preview-backup") == "Preview backup voice"
    assert errors == []


# Labels and the benchmark say what the app does

def test_the_labels_name_the_real_default():
    assert "default" in speech.SPEECH_CHUNKING[DEFAULTS["speech_chunking"]]
    assert not any("Test" in label or "default" in label for key, label in speech.SPEECH_CHUNKING.items()
                   if key != DEFAULTS["speech_chunking"])
    page = (ROOT / "ui" / "web" / "index.html").read_text(encoding="utf-8")
    assert "tested default" not in page and "undo the test" not in page


@pytest.mark.parametrize("language, key", [("en", "edge_voice"), ("ro", "edge_voice_ro")])
def test_the_benchmark_speaks_with_the_default_online_voice(monkeypatch, language, key):
    seen = []
    monkeypatch.setattr(speech, "make_tts", lambda *args: seen.append(args) or "voice")
    assert bench_script.make_voice("edge", language, True) == "voice"
    edge, = seen[0][3]
    assert (edge.voice, edge.rate) == (DEFAULTS[key], DEFAULTS["edge_rate"])
    with pytest.raises(SystemExit):
        bench_script.make_voice("edge", language, False)


# One common reply, one thing changed at a time

# The first four change the voice on this PC; an online voice's clip depends only on that voice.
LOCAL_CHANGES = ("voice", "language", "engine", "speed")
CHANGES = {
    "voice": lambda voice: setattr(voice._settings, "voice", "second"),
    "language": lambda voice: setattr(voice._settings, "language", "ro"),
    "engine": lambda voice: setattr(voice, "voice_engine", "piper"),
    "speed": lambda voice: setattr(voice, "style", lambda: "calm"),
    "online voice": lambda voice: setattr(voice, "speaker", lambda context, text="": "edge:en-GB-RyanNeural +0% +0Hz"),
    "online rate": lambda voice: setattr(voice, "speaker", lambda context, text="": "edge:en-US-AndrewMultilingualNeural +10% +0Hz"),
    "online pitch": lambda voice: setattr(voice, "speaker", lambda context, text="": "edge:en-US-AndrewMultilingualNeural +0% +5Hz"),
}


@pytest.mark.parametrize("what", list(CHANGES))
async def test_a_changed_voice_never_plays_the_clip_of_another(tmp_path, what):
    def fresh():
        voice = CachedVoice()
        voice.cache_dir = tmp_path
        voice.voice_engine = "kokoro"
        voice.style = lambda: "friendly"
        online = "edge:en-US-AndrewMultilingualNeural +0% +0Hz"
        voice.speaker = lambda context, text="": "local" if what in LOCAL_CHANGES else online
        voice.why_local = lambda context: ""
        return voice

    first = fresh()
    await first.speak("Done.")
    await first.speak("Done.")
    assert first.calls == 1
    changed = fresh()
    CHANGES[what](changed)
    await changed.speak("Done.")
    assert changed.calls == 1 and changed.from_cache is False, what
    same = fresh()
    await same.speak("Done.")
    assert same.calls == 0 and same.from_cache is True
    assert len(re.findall("wav", " ".join(path.name for path in tmp_path.iterdir()))) == 2


# The listening test's sentences are spoken in whole, sensible pieces

SENTENCES = {
    "The timer has 15 minutes left.": ["The timer has 15 minutes left."],
    "At 10:05, take the train to Brașov.": ["At 10:05, take the train to Brașov."],
    "Mai sunt două minute până la alarmă.": ["Mai sunt două minute până la alarmă."],
    "Your draft is ready. I haven't sent it.": ["Your draft is ready.", "I haven't sent it."],
    "Sure. First, open https://example.com/a,b?c=1 and click Save, then wait 1,500 ms for it.":
        ["Sure. First, open https://example.com/a,b?c=1 and click Save,", "then wait 1,500 ms for it."],
}


@pytest.mark.parametrize("text", list(SENTENCES))
async def test_times_names_links_and_a_not_stay_whole(text):
    from voice.speech_bench import chunk_reply

    words = text.split(" ")
    parts = [word + " " for word in words[:-1]] + [words[-1]]
    spoken = [piece for _, piece in await chunk_reply(text, speech.PhraseAggregator(), parts)]
    assert spoken == SENTENCES[text] and " ".join(spoken) == text
