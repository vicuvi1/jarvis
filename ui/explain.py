"""The explain key (Ctrl+3): one press asks Jarvis to explain the selected text, or the
screen when nothing is selected. This module picks the question."""
from plugins.selection.plugin import copy_selection, front_window, in_terminal

EXPLAIN_SCREEN = "Explain what is on my screen."
EXPLAIN_SELECTION = "Explain the selected text."


def selected_text() -> str:
    """What is selected in the app in front; "" for nothing, and never in a terminal."""
    window = front_window()
    return (copy_selection() or "") if window and not in_terminal(window) else ""


def explain_request(can_read_selection: bool) -> str:
    """The question to ask. Finding out whether text is selected presses Ctrl+C in the app
    in front, so it is never tried in a terminal: there Ctrl+C without a selection stops
    the running program."""
    window = front_window()
    if not can_read_selection or not window:
        return EXPLAIN_SCREEN
    if in_terminal(window):
        return EXPLAIN_SCREEN
    return EXPLAIN_SELECTION if copy_selection() else EXPLAIN_SCREEN
