"""The explain key (Ctrl+3): one press asks Jarvis to explain the selected text, or the
screen when nothing is selected. This module picks the question."""
from plugins.selection.plugin import copy_selection, front_window
from plugins.system.plugin import open_windows

EXPLAIN_SCREEN = "Explain what is on my screen."
EXPLAIN_SELECTION = "Explain the selected text."
TERMINALS = ("windowsterminal", "cmd", "powershell", "pwsh", "conhost", "wezterm-gui",
             "alacritty", "mintty")


def explain_request(can_read_selection: bool) -> str:
    """The question to ask. Finding out whether text is selected presses Ctrl+C in the app
    in front, so it is never tried in a terminal: there Ctrl+C without a selection stops
    the running program."""
    window = front_window()
    if not can_read_selection or not window:
        return EXPLAIN_SCREEN
    program = next((name for handle, _, name in open_windows() if handle == window), "")
    if program in TERMINALS:
        return EXPLAIN_SCREEN
    return EXPLAIN_SELECTION if copy_selection() else EXPLAIN_SCREEN
