"""The "Everything" page: every plugin with the sentences it answers at once and what Claude
can do with its tools. Made from the plugins themselves, so a new plugin shows up by itself."""

import re

MAX_FEATURE_TEXT = 400


def readable(name: str) -> str:
    """"second_opinion" -> "Second opinion"."""
    words = name.replace("__", " ").replace("_", " ").strip()
    return words[:1].upper() + words[1:]


def first_sentence(text: str) -> str:
    sentence = re.split(r"(?<=[.!?])\s", " ".join(text.split()), maxsplit=1)[0]
    return sentence if len(sentence) <= MAX_FEATURE_TEXT else sentence[:MAX_FEATURE_TEXT - 1].rsplit(" ", 1)[0] + "…"


def catalog(manager) -> list[dict]:
    """Every plugin, on or off. Commands and features are known only for plugins that run."""
    plugins = []
    for info in sorted(manager.plugins.values(), key=lambda each: each.name):
        if not info.manifest:
            continue
        commands = []
        for intent in info.intents:
            for example in intent.examples:
                if example not in commands:
                    commands.append(example)
        features = [{"title": readable(tool.name), "text": first_sentence(tool.description),
                     "asks": tool.risk == "confirm"} for tool in info.tools]
        plugins.append({
            "name": info.name,
            "title": readable(info.name),
            "description": info.manifest["description"],
            "on": info.status == "loaded",
            "enabled": manager.is_enabled(info.name),
            "commands": commands,
            "features": features,
        })
    return plugins
