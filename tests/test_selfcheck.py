import sys
from collections import namedtuple

import pytest

from core.plugin import ToolResult
from tests.test_first_plugins import jarvis, say  # noqa: F401

shutil_usage = namedtuple("usage", "total used free")


@pytest.fixture
def checked(jarvis, monkeypatch, tmp_path):  # noqa: F811
    """The self-check with everything it looks at faked as working."""
    plugin = jarvis.manager.plugins["selfcheck"].plugin
    module = sys.modules[type(plugin).__module__]

    async def online():
        return True

    async def run_tool(name, args):
        return ToolResult("09:00 Standup")

    monkeypatch.setattr(module, "online", online)
    monkeypatch.setattr(module, "env_var", lambda name: "sk-test")
    monkeypatch.setattr(module, "input_devices", lambda: [{"index": 1, "name": "Webcam"}])
    monkeypatch.setattr(module, "HUGGING_FACE_MODELS", tmp_path / "hf")
    monkeypatch.setattr(module, "SPEECH_CACHE_DIR", tmp_path / "pipecat")
    monkeypatch.setattr(module.shutil, "disk_usage", lambda folder: shutil_usage(total=1e12, used=0, free=100e9))
    monkeypatch.setattr(module, "loop_health", list)
    (tmp_path / "hf" / module.PARAKEET_FOLDER).mkdir(parents=True)
    (tmp_path / "pipecat" / "kokoro-onnx").mkdir(parents=True)
    (tmp_path / "pipecat" / "kokoro-onnx" / "kokoro-v1.0.onnx").write_bytes(b"")
    plugin.ctx.run_tool = run_tool
    jarvis.manager.app_settings.set("plugin.weather.city", "Berlin")
    return jarvis, plugin, module


async def test_all_fine_is_said_in_two_sentences(checked):
    app, _, _ = checked
    loaded = len(app.manager.plugins)
    assert await say(app, "Run a check.") == (
        f"Everything is fine. I checked 11 things: the internet works, the Claude key is set, "
        f"{loaded} plugins are loaded, Google is connected, a weather city is set, "
        "a microphone is there, the speech recognition model is here, "
        "the voice model is here, the database is fine, 100 GB free on the disk, "
        "and the background loops are running.")
    assert (await say(app, "Check yourself")).startswith("Everything is fine.")


async def test_problems_are_named_first_and_the_tool_gives_the_reasons(checked, tmp_path):
    app, plugin, module = checked

    async def not_signed_in(name, args):
        assert (name, args) == ("google__calendar_today", {"background": True})
        return ToolResult("Not signed in to Google.", is_error=True)

    plugin.ctx.run_tool = not_signed_in
    app.manager.app_settings.set("plugin.weather.city", "")
    module.input_devices = list
    (tmp_path / "pipecat" / "kokoro-onnx" / "kokoro-v1.0.onnx").unlink()
    assert await say(app, "Is everything working?") == (
        "I found 4 problems: Google is not connected, no weather city is set, "
        "no microphone is plugged in, and the voice model is not downloaded yet. "
        "Everything else is fine.")
    result = await app.manager.run_tool("selfcheck__run", {})
    assert result.untrusted and not result.is_error
    assert "PROBLEM: Google is not connected (Not signed in to Google.)" in result.content
    assert "OK: the internet works" in result.content


async def test_offline_and_no_key_skip_the_google_call(checked):
    app, plugin, module = checked

    async def offline():
        return False

    async def never(name, args):
        raise AssertionError("Google must not be asked while offline")

    module.online, module.env_var, plugin.ctx.run_tool = offline, lambda name: None, never
    said = await say(app, "self-check")
    assert said == ("I found 2 problems: I can't reach Claude's server, so the internet may "
                    "be down, and the Claude key is missing. Everything else is fine.")


async def test_switched_off_and_broken_plugins(checked):
    app, _, _ = checked
    await app.manager.set_enabled("phone", False)
    app.manager.plugins["media"].status = "failed"
    app.manager.plugins["media"].error = "disabled after 3 failures: boom"
    result = await app.manager.run_tool("selfcheck__run", {})
    assert "OK: the phone plugin is switched off" in result.content
    assert ("PROBLEM: the media plugin is broken (failed: disabled after 3 failures: boom)"
            in result.content)
    assert "I found one problem: the media plugin is broken." in await say(app, "run a check")
    app.manager.plugins["media"].status = "loaded"


def test_speech_model_folders():
    from plugins.selfcheck.plugin import HUGGING_FACE_MODELS, stt_folder

    assert stt_folder("parakeet", "en").name == "models--istupakov--parakeet-tdt-0.6b-v2-onnx"
    assert stt_folder("whisper-small.en", "en") == (
        HUGGING_FACE_MODELS / "models--Systran--faster-whisper-small.en")
    assert stt_folder("parakeet", "de").name == "models--Systran--faster-whisper-small"
    assert stt_folder("whisper-base.en", "de").name == "models--Systran--faster-whisper-base"
    assert stt_folder("moonshine-base", "en") is None and stt_folder("deepgram", "de") is None


async def test_only_plugins_with_the_permission_see_plugin_states(jarvis):  # noqa: F811
    plugins = jarvis.manager.plugins
    assert plugins["clock"].plugin.ctx.plugin_status is None
    states = plugins["selfcheck"].plugin.ctx.plugin_status()
    assert ("clock", "loaded", None) in states
