"""The look of the window follows documentation/design.md: every name a stylesheet uses exists,
and text can be read on every surface it stands on."""

import re

import pytest

from core.paths import PROJECT_DIR

WEB = PROJECT_DIR / "ui" / "web"
SHEETS = ["style.css", "duo.css", "desk.css", "results.css", "appearance.css", "commands.css", "mini.css", "talk.css", "chat.css",
          "look.css", "prefs.css", "simple.css", "conversation.css", "updates.css", "accents.css", "glass.css", "growth.css", "growth_night.css", "voice_room.css", "focus.css", "scenes.css", "ink.css"]
ACCENTS = ["gold", "sky", "violet"]  # mint is the default, in tokens.css


def read(name: str) -> str:
    return re.sub(r"/\*.*?\*/", "", (WEB / name).read_text(encoding="utf-8"), flags=re.DOTALL)


def tokens(theme: str = "dark") -> dict[str, str]:
    dark, light = read("tokens.css").split("body.light")
    names = dict(re.findall(r"--([\w-]+):\s*([^;]+);", dark))
    return names if theme == "dark" else names | dict(re.findall(r"--([\w-]+):\s*([^;]+);", light))


def accent_tokens(accent: str, theme: str) -> dict[str, str]:
    names, sheet = tokens(theme), read("accents.css")
    for start in [f':root[data-accent="{accent}"] {{'] + [f':root[data-accent="{accent}"] body.light'] * (theme == "light"):
        rule = sheet[sheet.index(start):].split("}")[0]
        found = dict(re.findall(r"--([\w-]+):\s*([^;]+);", rule))
        # The light theme stands on the body, so it wins over what the accent says for the dark one
        names |= found if theme == "dark" or "body.light" in start else {}
    return names


def ink_tokens(theme: str) -> dict[str, str]:
    """The colours of Ink, the main window, and of the simple chat, which shares them."""
    look = read("scenes.css").split("body:is(.focus.ink, .simple.ink-simple) {")[1]
    start = "&:is(:not(.light), .waking) {" if theme == "dark" else ":root &.light:not(.waking) {"
    return tokens(theme) | dict(re.findall(r"--([\w-]+):\s*([^;]+);", look.split(start)[1].split("}")[0]))


def brightness(colour: str) -> float:
    parts = [int(colour[place:place + 2], 16) / 255 for place in (1, 3, 5)]
    red, green, blue = [part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4 for part in parts]
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(first: str, second: str) -> float:
    light, dark = sorted((brightness(first), brightness(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def test_every_name_in_the_stylesheets_exists():
    styles = {name: read(name) for name in SHEETS}
    scripts = "".join(path.read_text(encoding="utf-8") for path in WEB.glob("*.js"))
    known = set(tokens()) | set(re.findall(r"--([\w-]+)\s*:", "".join(styles.values())))
    known |= set(re.findall(r"[\"'`]--([\w-]+)[\"'`]", scripts))
    for name, text in styles.items():
        # var(--name, fallback) may be missing on purpose
        missing = set(re.findall(r"var\(--([\w-]+)\)", text)) - known
        assert not missing, f"{name} uses names that don't exist: {sorted(missing)}"


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("surface", ["bg", "surface-1", "surface-2", "surface-3"])
@pytest.mark.parametrize("text", ["text", "muted", "faint", "accent", "success", "warning", "danger"])
def test_text_is_readable_on_every_surface(text, surface, theme):
    names = tokens(theme)
    assert contrast(names[text], names[surface]) >= 4.5


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("filled", ["accent", "accent-hover", "success", "warning", "danger"])
def test_text_is_readable_on_filled_buttons(filled, theme):
    names = tokens(theme)
    assert contrast(names["ink"], names[filled]) >= 4.5


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_text_is_readable_in_the_main_look(theme):
    names = ink_tokens(theme)
    for text in ["text", "soft", "muted", "faint", "accent", "success", "warning", "danger"]:
        for surface in ["bg", "rail", "surface-1", "surface-2", "surface-3", "bubble-mine"]:
            assert contrast(names[text], names[surface]) >= 4.5, f"{text} on {surface}"
    for filled in ["accent", "accent-hover"]:
        assert contrast(names["ink"], names[filled]) >= 4.5, f"ink on {filled}"
    greys = [contrast(names[text], names["bg"]) for text in ["text", "soft", "muted", "faint"]]
    assert greys == sorted(greys, reverse=True), "each grey is quieter than the one before"


def test_the_hint_in_an_empty_box_has_our_grey_not_the_browsers():
    assert ":where(input, textarea)::placeholder { color: var(--faint); opacity: 1; }" in read("style.css")


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("accent", ACCENTS)
def test_text_is_readable_with_every_accent(accent, theme):
    names = accent_tokens(accent, theme)
    for text in ["text", "muted", "faint", "accent", "success", "warning", "danger"]:
        for surface in ["bg", "surface-1", "surface-2", "surface-3"]:
            assert contrast(names[text], names[surface]) >= 4.5, f"{text} on {surface}"
    for filled in ["accent", "accent-hover", "success", "warning", "danger"]:
        assert contrast(names["ink"], names[filled]) >= 4.5, f"ink on {filled}"


def test_two_scripts_of_the_window_never_use_the_same_name():
    """They share one space: the later script would quietly replace the other's function."""
    owner = {}
    for name in re.findall(r'<script src="([\w.]+)"', (WEB / "index.html").read_text(encoding="utf-8")):
        for found in re.findall(r"^(?:async )?(?:function|const|let) (\w+)", (WEB / name).read_text(encoding="utf-8"), re.MULTILINE):
            assert owner.setdefault(found, name) == name, f"{found} is in {owner[found]} and {name}"
