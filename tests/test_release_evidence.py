"""Release 11: things a release rests on that can be checked without the PC. The Android app
that goes along is exactly one file of a fitting version; the inner parts of edge-tts that
voice/edge.py uses are there in the installed version; an engine that is started and stopped
again and again leaves no coroutine behind."""
import gc
import importlib.metadata
import tomllib
import warnings
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.bus import EventBus
from scripts.check_phone_app import check
from tests.test_engine import settle
from voice.edge import EdgeVoice
from voice.engine import VoiceEngine

ROOT = Path(__file__).parents[1]


def app(folder, name, size=200_000):
    folder.mkdir(exist_ok=True)
    (folder / name).write_bytes(b"a" * size)


def test_exactly_one_app_of_this_or_an_older_version_goes_along(tmp_path):
    phone = tmp_path / "phone"
    with pytest.raises(ValueError, match="No Android app"):
        check(phone, "0.9.8")
    app(phone, "Jarvis-0.9.8.apk")
    found, digest = check(phone, "0.9.8")
    assert found.name == "Jarvis-0.9.8.apk" and len(digest) == 64
    assert check(phone, "v0.9.9")[0] == found  # android/ did not change since
    with pytest.raises(ValueError, match="newer than this release"):
        check(phone, "0.9.7")
    app(phone, "Jarvis-0.9.7.apk")
    with pytest.raises(ValueError, match="More than one"):
        check(phone, "0.9.8")


@pytest.mark.parametrize("name, problem", [("jarvis.apk", "not named"), ("Jarvis-0.9.apk", "not named"),
                                           ("Jarvis-0.9.8-debug.apk", "not named")])
def test_a_file_with_another_name_is_not_the_app(tmp_path, name, problem):
    app(tmp_path / "phone", name)
    with pytest.raises(ValueError, match=problem):
        check(tmp_path / "phone", "0.9.8")


def test_an_empty_file_is_not_the_app(tmp_path):
    app(tmp_path / "phone", "Jarvis-0.9.8.apk", size=10)
    with pytest.raises(ValueError, match="too small"):
        check(tmp_path / "phone", "0.9.8")


def test_the_release_workflow_uses_the_check():
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "scripts\\check_phone_app.py $env:GITHUB_REF_NAME" in workflow


def test_the_installed_package_says_the_version_of_the_checkout():
    """An unpacked source tree without the package's metadata fails the update tests: this is
    the check to run first in a new environment."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert importlib.metadata.version("jarvis") == project["version"]


# edge-tts

INNER = ["WSS_URL", "WSS_HEADERS", "SEC_MS_GEC_VERSION", "SSL_CTX", "DRM", "TTSConfig", "connect_id",
         "date_to_string", "escape", "remove_incompatible_characters", "mkssml", "ssml_headers_plus_data",
         "get_headers_and_data", "ws_receive_timeout"]


def test_the_inner_parts_of_edge_tts_that_the_voice_uses_are_there():
    """voice/edge.py opens the socket itself to have it ready before the words. pyproject keeps
    edge-tts below 7.4.3, which took these away: an upgrade must fail here, not at the first reply."""
    from edge_tts import communicate

    version = tuple(int(part) for part in importlib.metadata.version("edge-tts").split(".")[:3])
    assert (7, 2) <= version[:2] and version < (7, 4, 3)
    assert [name for name in INNER if not hasattr(communicate, name)] == []
    assert callable(communicate.DRM.generate_sec_ms_gec) and callable(communicate.DRM.headers_with_muid)
    config = communicate.TTSConfig("en-US-AndrewMultilingualNeural", "+0%", "+0%", "+0Hz", "SentenceBoundary")
    request = communicate.ssml_headers_plus_data("id", communicate.date_to_string(),
                                                 communicate.mkssml(config, communicate.escape("Ten & two.")))
    assert "Path:ssml" in request and "AndrewMultilingualNeural" in request and "Ten &amp; two." in request
    raw = b"Path:audio\r\nContent-Type:audio/mpeg\r\n\r\nabc"
    headers, _ = communicate.get_headers_and_data(raw, raw.find(b"\r\n\r\n"))
    assert headers[b"Path"] == b"audio" and headers[b"Content-Type"] == b"audio/mpeg"


async def test_without_a_socket_ready_the_ordinary_way_still_speaks(monkeypatch):
    """Preparing the socket failed (offline at that moment, or a changed library): the words
    go the ordinary way and nothing is raised by prepare."""
    voice = EdgeVoice("en-US-AndrewMultilingualNeural")

    async def no_socket():
        raise OSError("no network")

    class Ordinary:
        def __init__(self, text, *args, **kwargs):
            self.text = text

        async def stream(self):
            yield {"type": "audio", "data": b""}

    fed = []
    monkeypatch.setattr(voice, "_open_configured_ws", no_socket)
    monkeypatch.setattr("voice.edge.edge_tts.Communicate", Ordinary)
    monkeypatch.setattr("voice.edge.Mp3Decoder", lambda: SimpleNamespace(feed=lambda data: fed.append(data) or (b"pcm" if data is None else b"")))
    voice.prepare()
    assert [pcm async for pcm in voice.stream("Hello.")] == [b"pcm"]
    assert fed == [b"", None]


# Start and stop

def test_an_engine_started_and_stopped_ten_times_leaves_no_coroutine_behind():
    """The warnings "coroutine 'VoiceEngine._publish_reply' was never awaited" and
    "'EventBus.publish' was never awaited" came from tests that closed the engine's loop while a
    reply was still on its way to the bus: the fixture now ends what is scheduled first."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        for number in range(10):
            voice = VoiceEngine(lambda event: None, SimpleNamespace(bus=EventBus(), db=None, app_settings={}), mcp=None)
            voice.loop.call_soon_threadsafe(
                lambda voice=voice, number=number: voice.loop.create_task(
                    voice._publish_reply("Done.", {"request_id": f"r{number}", "channel": "phone"})))
            settle(voice)
            voice.loop.call_soon_threadsafe(voice.loop.stop)
            while voice.loop.is_running():
                pass
            voice.loop.close()
        gc.collect()
    assert [str(warning.message) for warning in caught if "never awaited" in str(warning.message)] == []


def test_release_gate_covers_push_suite_and_screen_walks():
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    gate, installer = workflow.split("  installer:\n")
    assert 'not slow and not needs_models and not needs_hardware and not network' in gate
    assert "tests/test_growth_screens.py -m slow" in gate
    assert "continue-on-error" not in gate and "contents: write" not in gate
    assert "needs: [test-gate]" in installer and "always()" not in installer
