"""System tray icon (pystray): show/hide the window, mute the microphone, quit."""
from collections.abc import Callable
from pathlib import Path

import pystray
from PIL import Image

LONGEST_NOTICE = 255  # Windows' limit, in UTF-16 units; pystray raises above it


def fit_notice(message: str) -> str:
    """The message, shortened to what Windows shows."""
    units = message.encode("utf-16-le")
    if len(units) <= LONGEST_NOTICE * 2:
        return message
    return units[:(LONGEST_NOTICE - 1) * 2].decode("utf-16-le", "ignore").rstrip() + "…"


LONGEST_LINE = 60


def one_line(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= LONGEST_LINE else text[:LONGEST_LINE - 1].rstrip() + "…"


class Tray:
    """The tray icon and its menu. Clicking the icon shows or hides the window.
    facts() is asked each time the menu is drawn: {"private", "answer" (the last one, spoken
    part), "protocols" (names), "growth": {"line", "change" (one is switched on)}}."""

    def __init__(
        self,
        icon_path: Path,
        on_toggle_window: Callable,
        on_toggle_mute: Callable,
        is_muted: Callable[[], bool],
        on_quit: Callable,
        facts: Callable[[], dict] = dict,
        on_private: Callable = lambda: None,
        on_protocol: Callable[[str], None] = lambda name: None,
        on_growth: Callable[[str], None] = lambda action: None,
    ):
        def growth():
            return facts().get("growth") or {}

        def protocols():
            return [pystray.MenuItem(name, lambda icon, item: on_protocol(item.text))
                    for name in facts().get("protocols", [])]

        menu = pystray.Menu(
            pystray.MenuItem("Show / hide Jarvis", lambda: on_toggle_window(), default=True),
            pystray.MenuItem(lambda item: one_line(f"Last: {facts().get('answer', '')}"),
                             lambda: on_toggle_window(), visible=lambda item: bool(facts().get("answer"))),
            pystray.MenuItem("Protocols", pystray.Menu(protocols),
                             visible=lambda item: bool(facts().get("protocols"))),
            pystray.MenuItem(
                "Mute microphone", lambda: on_toggle_mute(), checked=lambda item: is_muted()
            ),
            pystray.MenuItem("Growth", pystray.Menu(
                pystray.MenuItem(lambda item: one_line(growth().get("line") or "Growth"), lambda: on_growth("open"),
                                 enabled=False),
                pystray.MenuItem("Open the last run", lambda: on_growth("open")),
                pystray.MenuItem("Pause until tomorrow", lambda: on_growth("pause_until_tomorrow")),
                pystray.MenuItem("Stop now", lambda: on_growth("stop")),
                pystray.MenuItem("Undo Growth's last change", lambda: on_growth("undo"),
                                 visible=lambda item: bool(growth().get("change")))),
                visible=lambda item: bool(growth().get("line") or growth().get("change"))),
            pystray.MenuItem("Private chat", lambda: on_private(),
                             checked=lambda item: bool(facts().get("private"))),
            pystray.MenuItem("Quit Jarvis", lambda: on_quit()),
        )
        self.icon = pystray.Icon("jarvis", Image.open(icon_path), "Jarvis", menu)

    def start(self):
        self.icon.run_detached()

    def stop(self):
        self.icon.stop()

    def refresh(self):
        """Redraw the menu (after the mute state changed)."""
        self.icon.update_menu()

    def notify(self, message: str):
        self.icon.notify(fit_notice(message), "Jarvis")
