"""Ask about part of the screen: Windows' own snipping box, then the picture goes to Jarvis.

Windows puts what was boxed on the clipboard; we wait until the clipboard changes and take the picture.
"""
import os
import time

from core.clipboard import clipboard_changes

SNIP = "ms-screenclip:?clippingMode=Rectangle"
WAIT_SECS = 45
LOOK_EVERY_SECS = 0.2


def boxed_picture(start=lambda: os.startfile(SNIP), changes=clipboard_changes, grab=None, wait=time.sleep):
    """The picture the user drew a box around, or None when they pressed Esc or took too long."""
    from PIL import Image, ImageGrab

    grab = grab or ImageGrab.grabclipboard
    before = changes()
    start()
    for _ in range(round(WAIT_SECS / LOOK_EVERY_SECS)):
        wait(LOOK_EVERY_SECS)
        if changes() != before:
            picture = grab()
            return picture if isinstance(picture, Image.Image) else None
    return None
