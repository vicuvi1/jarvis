"""Ticket 03: what is under the pointer at the centre of the hero Dot, and what a real mouse
click there does. Run from the repository root."""
import sys

sys.path.insert(0, ".")
from playwright.sync_api import sync_playwright

from tests.desktop_page import chromium, open_page

with sync_playwright() as playwright:
    browser = chromium(playwright)
    for width in (800, 1154, 1440):
        page, errors = open_page(browser, width=width, height=800)
        page.evaluate("chooseLook('ink')")
        page.wait_for_timeout(700)
        box = page.locator("#hero .ink-face").bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        top = page.evaluate("([x, y]) => { const n = document.elementFromPoint(x, y); return n.tagName.toLowerCase() + '#' + n.id + '.' + n.className; }", [x, y])
        page.evaluate("window.calls.length = 0")
        page.mouse.move(x, y)
        page.mouse.down()
        page.wait_for_timeout(60)
        page.mouse.up()
        page.wait_for_timeout(120)
        poked = page.evaluate("document.querySelector('#hero .ink-face').classList.contains('ink-poke')")
        calls = page.evaluate("window.calls.map(call => call[0]).filter(name => ['press', 'release'].includes(name))")
        focusable = page.evaluate("document.querySelector('#hero .ink-face').tabIndex")
        print(f"{width}x800: under the pointer {top}; Dot reacted: {poked}; microphone calls: {calls}; Dot tabIndex {focusable}; page errors {errors}")
        page.context.close()
    browser.close()
