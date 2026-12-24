"""Windows notifications with buttons: a job that waits for a yes while Jarvis's window is hidden.

Windows' own toast API through the winrt packages (the ones the media plugin uses). The buttons
answer one approval by its id, the same way the buttons in the window do; an expired or answered
one does nothing. Where toasts don't work, show() returns False and the caller falls back to the
plain tray notification.
"""
import sys
from collections.abc import Callable
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from loguru import logger

APP_ID = "Jarvis.Desktop"
APP_KEY = rf"Software\Classes\AppUserModelId\{APP_ID}"
LONGEST = 300


def toast_xml(title: str, text: str, buttons: list[tuple[str, str]]) -> str:
    """buttons: (what it says, what it hands back)."""
    actions = "".join(f'<action content={quoteattr(label)} arguments={quoteattr(argument)} '
                      'activationType="foreground"/>' for label, argument in buttons)
    return (f'<toast scenario="reminder" launch="open"><visual><binding template="ToastGeneric">'
            f"<text>{escape(title)}</text><text>{escape(text[:LONGEST])}</text></binding></visual>"
            f'<audio silent="true"/><actions>{actions}</actions></toast>')


def answer_of(argument: str) -> tuple[str, bool] | None:
    """ "yes:a12" -> ("a12", True); None for a click beside the buttons."""
    word, _, approval = (argument or "").partition(":")
    return (approval, word == "yes") if approval and word in ("yes", "no") else None


class Toasts:
    """The open notifications, by approval id."""

    def __init__(self, icon: Path, answer: Callable[[str, bool], None], open_window: Callable[[], None]):
        self.icon, self.answer, self.open_window = icon, answer, open_window
        self.open: dict[str, object] = {}
        self.notifier = None

    def ready(self) -> bool:
        """Windows shows toasts only for an app it knows by name: one key of the user's own
        registry says who Jarvis is."""
        if self.notifier or sys.platform != "win32":
            return self.notifier is not None
        try:
            import winreg

            from winrt.windows.ui.notifications import ToastNotificationManager

            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, APP_KEY) as key:
                winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, "Jarvis")
                winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(self.icon))
            self.notifier = ToastNotificationManager.create_toast_notifier_with_id(APP_ID)
        except (ImportError, OSError) as error:
            logger.warning(f"Windows notifications with buttons don't work here: {type(error).__name__}")
        return self.notifier is not None

    def ask(self, approval: dict) -> bool:
        """Show one waiting yes. False when it couldn't be shown."""
        if approval["id"] in self.open:
            return True
        if not self.ready():
            return False
        try:
            self.open[approval["id"]] = self.make(approval)
            self.notifier.show(self.open[approval["id"]])
        except OSError as error:
            self.open.pop(approval["id"], None)
            logger.warning(f"A notification wasn't shown: {type(error).__name__}")
            return False
        return True

    def make(self, approval: dict):
        from winrt.windows.data.xml.dom import XmlDocument
        from winrt.windows.ui.notifications import ToastActivatedEventArgs, ToastNotification

        # The whole of what will happen may not fit: then the yes is given in the window.
        whole = not approval.get("preview") and len(approval["summary"]) <= LONGEST
        buttons = [("Yes", f"yes:{approval['id']}")] if whole else [("Look at it", "open")]
        document = XmlDocument()
        document.load_xml(toast_xml("Jarvis needs your yes", approval["summary"],
                                    [*buttons, ("No", f"no:{approval['id']}")]))
        toast = ToastNotification(document)
        toast.add_activated(lambda _, event: self.clicked(ToastActivatedEventArgs._from(event).arguments))
        return toast

    def clicked(self, argument: str):
        answer = answer_of(argument)
        if answer:
            self.answer(*answer)
        else:
            self.open_window()

    def keep_only(self, waiting: set[str]):
        """Take away the notifications of what was answered, expired or cancelled."""
        for approval_id in set(self.open) - waiting:
            toast = self.open.pop(approval_id)
            try:
                self.notifier.hide(toast)
            except OSError:
                pass
