"""The "Everything I can do" page: every plugin with its commands and features."""
from tests.test_first_plugins import jarvis  # noqa: F401
from ui.everything import catalog, first_sentence, readable


def test_every_running_plugin_shows_its_commands_and_features(jarvis):  # noqa: F811
    plugins = {plugin["name"]: plugin for plugin in catalog(jarvis.manager)}
    assert set(plugins) == {name for name, info in jarvis.manager.plugins.items() if info.manifest}
    timers = plugins["timers"]
    assert timers["on"] and timers["title"] == "Timers"
    assert timers["commands"] and len(timers["commands"]) == len(set(timers["commands"]))
    assert all(feature["title"] and feature["text"] for feature in timers["features"])


def test_names_and_descriptions_are_made_readable():
    assert readable("second_opinion") == "Second opinion"
    assert first_sentence("Plays a song.  Use it when asked.") == "Plays a song."
    assert first_sentence("word " * 100).endswith("word…") and len(first_sentence("word " * 100)) <= 400
