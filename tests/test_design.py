"""The look of the window follows documentation/design.md: every name a stylesheet uses exists,
and text can be read on every surface it stands on."""

import re

import pytest

from core.paths import PROJECT_DIR

WEB = PROJECT_DIR / "ui" / "web"
SHEETS = ["style.css", "signal.css", "results.css", "appearance.css", "motion.css", "commands.css", "mini.css", "desk.css", "talk.css", "chat.css", "look.css"]


def read(name: str) -> str:
    return re.sub(r"/\*.*?\*/", "", (WEB / name).read_text(encoding="utf-8"), flags=re.DOTALL)


def tokens(theme: str = "dark") -> dict[str, str]:
    dark, light = read("tokens.css").split("body.light")
    names = dict(re.findall(r"--([\w-]+):\s*([^;]+);", dark))
    return names if theme == "dark" else names | dict(re.findall(r"--([\w-]+):\s*([^;]+);", light))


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
    known |= set(re.findall(r"[\"'`]--([\w-]+)[\"'`]", scripts)) | set(re.findall(r"@property --([\w-]+)", styles["style.css"]))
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


def test_two_scripts_of_the_window_never_use_the_same_name():
    """They share one space: the later script would quietly replace the other's function."""
    owner = {}
    for name in re.findall(r'<script src="([\w.]+)"', (WEB / "index.html").read_text(encoding="utf-8")):
        for found in re.findall(r"^(?:async )?(?:function|const|let) (\w+)", (WEB / name).read_text(encoding="utf-8"), re.MULTILINE):
            assert owner.setdefault(found, name) == name, f"{found} is in {owner[found]} and {name}"
