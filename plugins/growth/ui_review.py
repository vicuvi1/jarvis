"""Walking through Jarvis's own screens for things worth a look (round 4, brief 03).

A journey is a short walk a user takes (find OpenRouter, recover a dropped call) on the real
markup and CSS, with a pretend bridge behind the page, invented states and no traffic to
anywhere. It never looks at the user's desktop. What it reports was tried by an interaction
(a key, a click that would land), never read off a picture alone.

This file has no browser in it. Whoever runs the journeys hands in `run`, which opens pages
(scripts/review_journeys.py does, with Playwright, at build time and in tests):

    run.desktop(width, height, reduced=False, state_settings=None, answers=None) -> page   the window (ui/web)
    run.phone(width, height, reduced=False) -> page                               the phone page, paired
    run.close(page)

The installed app has no browser to drive, so there review(scope) says what it could not check;
the journeys' results of the build come in through scope["journeys"] (the review manifest).
Run from source, the review walks them itself, in another process (walk_apart): the script that
this very checkout ships, with an invented profile, no keys in its environment and a time limit.
Only for the checkout Jarvis runs from: a folder the owner chose is read, never run. A walk is
kept by the content of the pages it showed, so the same pages are not walked twice, and a walk
that can't happen says which journeys were skipped and when this content was last walked.

A design idea ("design", an opinion) is kept apart from what failed, and names how it would be
measured instead of claiming a gain.
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

from plugins.growth import findings

DESKTOP = ((800, 720), (1440, 900))
PHONE = ((320, 568), (390, 844))
ROMANIAN = "Ascult în continuare și îți spun imediat ce cronometrul pentru paste a ajuns la cincisprezece minute"

# What is wrong on the screen right now, inside `root`: the page scrolls sideways, or a shown control has no name.
MEASURE = """(root) => {
  const wrong = [];
  if (document.documentElement.scrollWidth > innerWidth + 1) wrong.push("the page scrolls sideways");
  for (const node of document.querySelectorAll(`${root} :is(button, input, select, textarea, a[href])`)) {
    const box = node.getBoundingClientRect();
    if (!box.width || getComputedStyle(node).visibility === "hidden") continue;
    const name = node.getAttribute("aria-label") || node.textContent.trim() || node.labels?.[0]?.textContent.trim()
      || node.placeholder || node.title;
    if (!name) wrong.push(`${node.id || node.tagName.toLowerCase()} has no name`);
  }
  return wrong;
}"""
# The thing with the keyboard's focus can be seen: its middle is on the screen and nothing lies over it.
FOCUS_SEEN = """() => {
  const node = document.activeElement;
  const box = node.getBoundingClientRect();
  const [x, y] = [box.left + box.width / 2, box.top + box.height / 2];
  if (x < 0 || y < 0 || x > innerWidth || y > innerHeight) return false;
  const top = document.elementFromPoint(x, y);
  return Boolean(top) && (node.contains(top) || top.contains(node));
}"""
# The phone's parts, played: a live line that works or not, a microphone that is no microphone.
PRETEND_PHONE = """() => {
  window.pretend = { lineWorks: true, lines: [], tracks: [] };
  window.openLine = async (stream, on) => {
    if (!pretend.lineWorks) throw new Error("No live line to the PC.");
    const line = { on, closed: false, muted: () => false, unmute() {}, quiet() {}, close() { this.closed = true; } };
    pretend.lines.push(line);
    return line;
  };
  navigator.mediaDevices.getUserMedia = async () => {
    const stream = new AudioContext().createMediaStreamDestination().stream;
    pretend.tracks.push(...stream.getTracks());
    return stream;
  };
  window.level = () => 0;
}"""


def reachable(page, selector: str) -> bool:
    """A click on it would land: it can be scrolled to, is shown, and nothing covers it."""
    try:
        page.locator(selector).first.click(trial=True, timeout=1500)
        return True
    except Exception:  # noqa: BLE001 - whatever the browser says, the click didn't land
        return False


def tabs_to(page, selector: str, most: int = 80) -> int | None:
    """How many presses of Tab reach it from where the focus is; None when they never do."""
    for presses in range(1, most + 1):
        page.keyboard.press("Tab")
        if page.evaluate("(selector) => Boolean(document.activeElement?.matches(selector))", selector):
            return presses
    return None


def text_of(page, selector: str) -> str:
    return page.evaluate("(selector) => document.querySelector(selector)?.textContent.trim() ?? null", selector)


def at(size) -> str:
    return f"{size[0]}×{size[1]}"


# Journey 1: find OpenRouter from an empty profile


def find_openrouter(run, build: str, size, reduced=False) -> list[dict]:
    from core import providers

    services = {"providers": [], "presets": providers.PRESETS, "brain": "claude", "jobs_brain": "claude"}
    refusal = {"error": "Fill in a name and a model."}  # what the app answers to a form without a model
    page = run.desktop(*size, reduced=reduced, answers={"providers": services, "add_provider": refusal})
    found = []
    try:
        page.evaluate('openPanel("settings")')
        misses = []
        for words in ("OpenRouter", "add a provider", "API key"):
            page.fill("#settings-find", words)
            hits = page.locator("#settings-found .settings-hit:visible").all_inner_texts()
            if not any("provider" in hit.lower() or "model" in hit.lower() or "openrouter" in hit.lower() for hit in hits):
                misses.append(words)
        if misses:
            found.append(findings.make(
                "settings.search.misses_action", "Settings search", build, "ui", f"Settings, the search box ({at(size)})",
                "Searching the settings for " + ", ".join(f"“{one}”" for one in misses) + " shows nothing that leads to "
                "adding an AI service, though the form for it supports OpenRouter.",
                "Someone who wants to connect a model has to know that it is under AI, behind “Add a provider”.",
                "verified",
                "Give the search a result for the form and for each service it knows; Enter opens the form with that service chosen.",
                "Type OpenRouter and press Enter: the form is open, OpenRouter is chosen and Model has the focus.",
                scenario="provider-new", evidence=[f"typed {one!r}: no fitting result at {at(size)}" for one in misses]))
        else:
            page.fill("#settings-find", "OpenRouter")
            page.keyboard.press("Enter")
            page.wait_for_timeout(300)
            landed = page.evaluate("""() => ({ open: !document.getElementById("provider-form").hidden,
              service: document.getElementById("provider-preset").selectedOptions[0]?.textContent || "",
              focus: document.activeElement?.id || "" })""")
            if not (landed["open"] and "openrouter" in landed["service"].lower() and landed["focus"] == "provider-model"
                    and page.evaluate(FOCUS_SEEN)):
                found.append(findings.make(
                    "settings.search.opens_wrong_place", "Settings search", build, "ui", f"Settings, the search box ({at(size)})",
                    f"Enter on the result for OpenRouter left the form {'open' if landed['open'] else 'closed'}, with "
                    f"“{landed['service'] or 'no service'}” chosen and the focus on “{landed['focus'] or 'nothing'}”.",
                    "The search finds the form but the next step still has to be looked for.",
                    "verified", "Open the form, choose the service that was searched for and put the focus on Model.",
                    "Type OpenRouter and press Enter: the form is open, OpenRouter is chosen and Model has the focus.",
                    scenario="provider-new", evidence=[f"after Enter at {at(size)}: {landed}"]))
        found += provider_form(page, build, size)
        found += [named(build, "Settings", f"Settings ({at(size)})", wrong, at(size)) for wrong in page.evaluate(MEASURE, "#settings")]
        if size == DESKTOP[0] and not page.evaluate('Boolean(document.getElementById("growth-models-keys"))'):
            found.append(findings.make(
                "growth.models.far_from_status", "Growth room", build, "design", "Growth, the line about models",
                "From Growth, connecting a model takes five selections: More, Settings, AI, Add a provider, Service.",
                "The place that says no reviewer is connected has no way to connect one.",
                "opinion",
                "Put “Models & API keys” next to Growth's model status; it opens the same form. Two selections: that link, then the service.",
                "Count the selections and the Tab presses from Growth to a chosen service, before and after, at 800×720 and 1440×900. "
                "Nothing was measured for the proposal yet.",
                evidence=["counted on this build: 5 selections; the proposal is a draft, not a measurement"]))
    finally:
        run.close(page)
    return found


def provider_form(page, build: str, size) -> list[dict]:
    """With the form open by hand: Save can be reached by keyboard and by a click, and a mistake is said where it can be seen."""
    page.evaluate("""() => {
      showSettingsTab(document.getElementById("provider-new").closest("[data-tab]").dataset.tab);
      if (document.getElementById("provider-form").hidden) document.getElementById("provider-new").click();
    }""")
    page.wait_for_timeout(200)
    found = []
    save = "#provider-form button[type=submit]"
    page.focus("#provider-name")
    presses = tabs_to(page, save)
    if presses is None or not page.evaluate(FOCUS_SEEN) or not reachable(page, save):
        found.append(findings.make(
            "settings.provider_form.save_unreachable", "AI services", build, "ui", f"Settings, AI, Add a provider ({at(size)})",
            "“Save provider” can't be reached: " + ("Tab never gets there." if presses is None else "it has the focus but isn't on the screen, or a click would not land."),
            "A filled-in form can't be saved without a mouse, or at this window size at all.",
            "verified", "Keep the form's own button in its scrolling part and scroll it into view when it gets the focus.",
            "From Name, Tab reaches Save, it is on the screen, and Enter saves.", scenario="save",
            evidence=[f"{at(size)}: Tab presses {presses}, a click would land: {reachable(page, save)}"]))
    page.fill("#provider-name", "Invented")
    page.fill("#provider-model", "")
    page.click(save)
    page.wait_for_timeout(200)
    said = text_of(page, "#provider-error") or ""
    seen = page.evaluate("""() => {
      const box = document.getElementById("provider-error").getBoundingClientRect();
      const top = box.height ? document.elementFromPoint(box.left + 4, box.top + box.height / 2) : null;
      return Boolean(top) && (top.id === "provider-error" || document.getElementById("provider-error").contains(top));
    }""")
    if not said or not seen:
        found.append(findings.make(
            "settings.provider_form.error_hidden", "AI services", build, "ui", f"Settings, AI, Add a provider ({at(size)})",
            "Saving without a model " + ("says nothing." if not said else "says why, where it can't be seen: something lies over it or it is off the screen."),
            "The form seems to do nothing, and the reason has to be guessed.",
            "verified", "Show the form's error next to its button and scroll it into view.",
            "Save with an empty model: the sentence about it is on the screen.", scenario="error",
            evidence=[f"{at(size)}: said {said!r}, seen {seen}"]))
    return found


def named(build: str, component: str, where: str, wrong: str, size: str) -> dict:
    sideways = "sideways" in wrong
    return findings.make(
        "screen.sideways_scroll" if sideways else "screen.control_without_name", component, build, "ui", where,
        f"On this screen {wrong}.",
        "Part of the screen is cut off until it is dragged sideways." if sideways
        else "A screen reader says only “button” for it, and voice control can't name it.",
        "verified", "Let the row wrap or shorten." if sideways else "Give it a visible text or an aria-label.",
        "The screen has no sideways scroll at this size." if sideways else "Every shown control on the screen has a name.",
        scenario=wrong, evidence=[f"measured at {size}"])


# Journey 2: Growth after seven idle days. Written for the room's ids below; until they exist it only says so.

ROOM = {"review now": "#growth-review-now", "pause": "#growth-pause", "status": "#growth-status",
        "the last review": "#growth-last-scan", "a card": ".growth-card", "show evidence": '.growth-card [data-act="evidence"]',
        "the evidence": ".growth-card .growth-evidence", "copy": '.growth-card [data-act="copy"]',
        "later": '.growth-card [data-act="later"]', "never": '.growth-card [data-act="never"]',
        "undo": "#growth-undo", "nothing found": "#growth-empty", "said": "#growth-said"}


def growth_after_a_week(run, build: str, size, reduced=False) -> list[dict] | None:
    """None: this build's room has no "Review now" yet."""
    page = run.desktop(*size, reduced=reduced, answers=getattr(run, "growth_answers", None))
    try:
        page.evaluate('document.getElementById("growth-button").click()')
        page.wait_for_timeout(400)
        if not page.evaluate("(selector) => Boolean(document.querySelector(selector))", ROOM["review now"]):
            return None
        failed = []
        if not text_of(page, ROOM["the last review"]):
            failed.append("the room doesn't say when it last reviewed")
        if not page.locator(ROOM["a card"]).count():
            if not (text_of(page, ROOM["nothing found"]) or ""):
                failed.append("with nothing found the room is blank instead of saying what was checked")
        else:
            cards = page.locator(ROOM["a card"]).count()
            page.locator(ROOM["show evidence"]).first.click()
            if not page.locator(ROOM["the evidence"]).first.is_visible():
                failed.append("“Show evidence” shows nothing")
            page.locator(ROOM["copy"]).first.click()
            if "cop" not in (text_of(page, ROOM["said"]) or "").lower():
                failed.append("“Copy for Fable” doesn't say that it copied")
            page.locator(ROOM["later"]).first.click()
            page.wait_for_timeout(200)
            if page.locator(ROOM["a card"]).count() != cards - 1:
                failed.append("“Later” leaves the card where it was")
            elif not reachable(page, ROOM["undo"]):
                failed.append("a card that was put off can't be brought back: there is no Undo")
            else:
                page.click(ROOM["undo"])
                page.wait_for_timeout(200)
                if page.locator(ROOM["a card"]).count() != cards:
                    failed.append("Undo doesn't bring the card back")
        for control in ("review now", "pause"):
            if not reachable(page, ROOM[control]):
                failed.append(f"“{control}” can't be reached at this size")
        found = [findings.make(
            "growth.room.step_fails", "Growth room", build, "ui", f"Growth ({at(size)})", f"After seven idle days, in the room: {one}.",
            "The one-minute look at what Jarvis found stops there.", "verified", "Make that step work as the room's own text promises.",
            "The journey “Growth after seven idle days” ends without this step failing.", scenario=one,
            evidence=[f"tried at {at(size)}"]) for one in failed]
        return found + [named(build, "Growth room", f"Growth ({at(size)})", wrong, at(size)) for wrong in page.evaluate(MEASURE, "#growth")]
    finally:
        run.close(page)


# Journey 3: a dropped call on a narrow phone, with large text


def dropped_call(run, build: str, size, reduced=False) -> list[dict]:
    page = run.phone(*size, reduced=reduced)
    found = []

    def note(rule, observed, consequence, proposal, test, scenario, evidence):
        found.append(findings.make(rule, "Phone call", build, "ui", f"The phone's call screen ({at(size)})", observed,
                                   consequence, "verified", proposal, test, scenario=scenario, evidence=[f"{at(size)}: {evidence}"]))

    try:
        page.evaluate(PRETEND_PHONE)
        page.click("#call")
        page.wait_for_function("call.live !== null || call.mode === 'turns'", timeout=8000)
        if text_of(page, "#call-path") is None:
            note("phone.call.no_transport_label", "The call's screen has nothing that says how the call is connected.",
                 "A call that takes turns looks like a live one until the answer is slow.",
                 "Say Live, Reconnecting or Taking turns beside the call's state, in words.",
                 "With a live line the screen says Live; when it drops, Reconnecting.", "label", "no #call-path on the page")
            return found
        page.evaluate("pretend.lines[0].closed = true; void pretend.lines[0].on.lost()")
        during = text_of(page, "#call-path")
        page.wait_for_function("call.live !== null", timeout=8000)
        labels = {"during": during, "after": text_of(page, "#call-path"), "microphone": text_of(page, "#call-mic-words"),
                  "track": page.evaluate("pretend.tracks.some((track) => track.readyState === 'live')")}
        if labels["during"] != "Reconnecting" or labels["after"] != "Live" or (labels["microphone"] == "Microphone on") != labels["track"]:
            note("phone.call.label_disagrees", "The words on the call's screen and the pretend connection disagree: "
                 f"while the line was down “{labels['during']}”, once it was back “{labels['after']}”, "
                 f"“{labels['microphone']}” with the microphone {'on' if labels['track'] else 'off'}.",
                 "The screen can't be trusted about whether Jarvis hears you.",
                 "Take the label from the line's real state, and the microphone's words from what records.",
                 "Line down: Reconnecting. Line back: Live. The microphone's words follow the track.", "label", str(labels))
        page.click("#call-hide")
        page.wait_for_timeout(400)
        bar = page.evaluate("({ on: call.on, bar: !document.getElementById('call-bar').hidden, path: document.getElementById('bar-path')?.textContent })")
        if not (bar["on"] and bar["bar"] and bar["path"] == "Live"):
            note("phone.call.chat_loses_the_call", f"Going to the chat during a call leaves: {bar}.",
                 "From the chat nothing shows that the microphone is still on, or how to end it.",
                 "Keep the bar above the chat with the call's state, its way and End.",
                 "Back to the chat: the call is on, the bar shows Live and has End.", "bar", str(bar))
        page.click("#call-back")
        page.evaluate("""(words) => {
          document.documentElement.style.fontSize = "200%";
          callState("speaking", "Jarvis vorbește…");
          callHeard(words);
          callWords(words);
        }""", ROMANIAN)
        page.wait_for_timeout(200)
        box = page.locator("#hang-up").bounding_box()
        on_screen = bool(box) and box["y"] >= 0 and box["y"] + box["height"] <= size[1] + 1 and box["x"] + box["width"] <= size[0] + 1
        if not (on_screen and reachable(page, "#hang-up")):
            note("phone.call.end_unreachable", "With large text and a long Romanian answer, End call "
                 + ("is pushed off the screen." if not on_screen else "is on the screen but a tap would not land on it."),
                 "The microphone stays on and the way to stop it has to be scrolled for.",
                 "Keep the call's buttons in their own row at the bottom and let only the words above them scroll.",
                 "At 320×568 with 200 % text, End call is on the screen and a tap lands on it.", "end", f"box {box}")
        found += [named(build, "Phone call", f"The phone's call screen ({at(size)})", wrong, at(size))
                  for wrong in page.evaluate(MEASURE, "#call-screen")]
        if reachable(page, "#hang-up"):
            page.click("#hang-up")
            page.wait_for_timeout(300)
            ended = page.evaluate("({ on: call.on, live: pretend.tracks.some((track) => track.readyState === 'live') })")
            if ended["on"] or ended["live"]:
                note("phone.call.end_leaves_microphone", f"After End call: {ended}.", "The call looks over while the microphone is still on.",
                     "End call lets go of the microphone before anything else.", "After End call no track is live.", "after end", str(ended))
    finally:
        run.close(page)
    return found


# Journey 4: which microphone, what happens without it, and where a spoken answer goes


def voice_and_microphone(run, build: str, size, reduced=False) -> list[dict]:
    from core.settings import DEFAULTS
    from voice.speech_plan import plan_speech

    settings = dict(DEFAULTS) | {"favourite_mic": "Desk microphone", "tts_engine": "kokoro"}
    goes = plan_speech(settings).lines()  # the words for these settings: nothing leaves this PC
    refused = {"result": "no_signal", "message": "No sound arrives from the microphone.",
               "next": "Check that Windows lets apps use the microphone."}
    page = run.desktop(*size, reduced=reduced, state_settings=settings,
                       answers={"prefs.voice_route": goes, "microphone_check": refused})
    found = []

    def note(rule, observed, consequence, proposal, test, scenario, evidence):
        found.append(findings.make(rule, "Voice settings", build, "ui", f"Settings, Voice ({at(size)})", observed, consequence,
                                   "verified", proposal, test, scenario=scenario, evidence=[f"{at(size)}: {evidence}"]))

    try:
        page.evaluate("""async () => {
          openPanel("settings");
          showSettingsTab(document.getElementById("voice-route").closest("[data-tab]").dataset.tab);
          await showVoiceRoute();
          jarvis.onEvent({ type: "audio_profile", pair: "Webcam microphone / Speakers", reason: "chosen_missing" });
        }""")
        shown = text_of(page, "#voice-route") or ""
        if shown.replace(" ", "") != "".join(goes).replace(" ", ""):
            note("voice.route.words_differ", f"With “local voice only” saved, the page says “{shown[:160]}”, the settings mean “{goes[0][:160]}”.",
                 "What the page says about where spoken words go isn't what happens.",
                 "Show the lines of the saved settings (voice_route) and nothing else.",
                 "For each voice setting the page's sentence equals the one worked out from the saved settings.", "route", findings.digest(shown))
        preferred, using = text_of(page, "#mic-preferred") or "", text_of(page, "#audio-route") or ""
        if "Desk microphone" not in preferred or "Webcam microphone" not in using or "isn't connected" not in using:
            note("voice.mic.fallback_not_explained", f"The favourite is unplugged and the webcam is used. The page says “{preferred}” and “{using[:200]}”.",
                 "It isn't clear which microphone Jarvis hears, or why it isn't the chosen one.",
                 "Say the preferred one and the one in use apart, with the reason for the difference.",
                 "Favourite unplugged: “Preferred: …” names it, “Using now” names the other and says why.", "fallback", findings.digest(preferred + using))
        if not reachable(page, "#mic-check"):
            note("voice.mic.check_unreachable", "“Check my microphone” can't be reached at this size.", "The one-tap check is there but can't be used.",
                 "Keep the row's button on the screen.", "A click on Check lands at 800×720 and 1440×900.", "check", "trial click failed")
        else:
            page.click("#mic-check")
            page.wait_for_timeout(400)
            said = text_of(page, "#mic-check-result") or ""
            if refused["message"] not in said or refused["next"] not in said or not page.locator("#mic-check-other").is_visible():
                note("voice.mic.no_next_step", f"With no sound from the microphone the check says “{said[:200]}”.",
                     "A blocked or dead microphone gives no hint what to do.",
                     "Say what was found, one next step, and offer another microphone.",
                     "No signal: the result, the next step and “Pick another microphone” are shown.", "no signal", findings.digest(said))
        found += [named(build, "Voice settings", f"Settings, Voice ({at(size)})", wrong, at(size)) for wrong in page.evaluate(MEASURE, "#settings")]
    finally:
        run.close(page)
    return found


# Journey 5: Dot, the Ink look's face on the start. It lies under the talk button, so it can only answer the
# owner through that button's own gesture. Pressed where it is drawn: does the press reach the talk
# button, and does Dot show that it noticed?
DOT_SIZES = ((800, 800), (1154, 800), (1440, 800))


def ink_dot(run, build: str, size, reduced=False) -> list[dict]:
    page = run.desktop(*size, reduced=reduced)
    found = []
    try:
        page.evaluate("chooseLook('ink')")
        page.wait_for_timeout(50 if reduced else 750)  # Dot has arrived
        box = page.locator("#hero .ink-face").bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        under = page.evaluate("([x, y]) => document.elementFromPoint(x, y)?.id || 'nothing with an id'", [x, y])
        page.evaluate("window.calls.length = 0")
        page.mouse.move(x, y)
        page.mouse.down()
        page.wait_for_timeout(60)
        noticed = page.evaluate("document.querySelector('#hero .ink-face').classList.contains('ink-held')")
        page.mouse.up()
        noticed = noticed or page.evaluate("document.querySelector('#hero .ink-face').classList.contains('ink-poke')")
        pressed = page.evaluate("window.calls.some(call => call[0] === 'press')")
        if not pressed:
            found.append(findings.make(
                "ink.dot.blocks_talk", "Ink start", build, "ui", "ui/web/focus.js",
                f"A press in the middle of Dot didn't start the talk button (under the pointer: {under}).",
                "The largest thing on the start looks like the place to press, and talking doesn't start there.",
                "verified", "Let Dot take no pointer, so that the talk button under it is pressed.",
                "A mouse press at Dot's centre calls press once.", scenario="press", evidence=[f"pressed at {at(size)}"]))
        if not noticed:
            found.append(findings.make(
                "ink.dot.no_reaction", "Ink start", build, "ui", "ui/web/focus.js",
                f"A press in the middle of Dot changed nothing about Dot (under the pointer: {under}).",
                "Dot looks alive but doesn't answer its owner's touch.",
                "verified", "Let Dot follow the talk button's own gesture: lean in while held, blink after a tap.",
                "A mouse press at Dot's centre gives Dot the class ink-held or ink-poke.", scenario="reaction",
                evidence=[f"pressed at {at(size)}"]))
    finally:
        run.close(page)
    return found


JOURNEYS = [
    {"id": "journey.find_openrouter", "area": "setup", "sizes": DESKTOP, "walk": find_openrouter,
     "what": "find OpenRouter from an empty profile by search and keyboard, reach Save, see a mistake"},
    {"id": "journey.growth_after_a_week", "area": "growth", "sizes": DESKTOP, "walk": growth_after_a_week,
     "what": "open Growth after seven idle days: the last review, one suggestion, copy, put off, undo"},
    {"id": "journey.dropped_call", "area": "phone calls", "sizes": PHONE, "walk": dropped_call,
     "what": "a narrow phone: a call drops and comes back, the chat and back, End call with large text and long Romanian words"},
    {"id": "journey.voice_and_microphone", "area": "voice", "sizes": DESKTOP, "walk": voice_and_microphone,
     "what": "which microphone is used and why, what a dead one says, where a spoken answer goes"},
    {"id": "journey.ink_dot", "area": "voice", "sizes": DOT_SIZES, "walk": ink_dot,
     "what": "press Dot on the Ink start with a real mouse: the talk button starts and Dot shows it noticed"},
]


def journeys(run, build: str = "unknown", area: str = "all", stop=lambda: False) -> dict:
    """Walks every journey of the area at each of its sizes, the first size also with reduced
    motion. One cause is one finding: seen at two sizes it has both in its evidence. A walk that
    can't go on (the page isn't built as it expects) says "not finished" and claims nothing."""
    by_mark, checked = {}, []
    for journey in JOURNEYS:
        if area not in ("all", journey["area"]):
            continue
        walked = []
        for number, size in enumerate(journey["sizes"]):
            if stop():
                break
            for reduced in ((False, True) if number == 0 else (False,)):
                try:
                    found = journey["walk"](run, build, size, reduced=reduced)
                except Exception as error:  # noqa: BLE001 - a page that isn't as the walk expects is no finding
                    walked.append(f"{at(size)} not finished ({type(error).__name__})")
                    continue
                if found is None:
                    break
                walked.append(at(size) + (" with reduced motion" if reduced else ""))
                for finding in found:
                    seen = by_mark.setdefault(finding["fingerprint"], finding)
                    seen["evidence"] = list(dict.fromkeys(seen["evidence"] + finding["evidence"]))[:findings.MOST_EVIDENCE]
        what = f"{journey['what']} ({', '.join(walked)})" if walked else f"not walked, it needs the new room: {journey['what']}"
        unfinished = not walked or any("not finished" in one for one in walked)
        checked.append({"check": journey["id"], "what": what, "reused": False,
                        "state": "skipped" if not walked else "incomplete" if unfinished else "checked"})
    return {"findings": list(by_mark.values()), "checked": checked,
            "journeys": sum(state_of(one) == "checked" for one in checked)}


def state_of(entry: dict) -> str:
    return entry.get("state", "checked")


def review(scope: dict) -> dict:
    """The journeys' results for the review queue. With scope["run"] they are walked now; with
    scope["journeys"] (what a build walked, from its manifest) those are handed on as the
    build's evidence; with neither, nothing is claimed."""
    area, build = scope.get("area") or "all", scope.get("build") or "unknown"
    if scope.get("run"):
        return journeys(scope["run"], build, area, scope.get("stop") or (lambda: False)) | {"evidence": "runtime"}
    handed = scope.get("journeys")
    if handed:
        mine = {journey["id"] for journey in JOURNEYS if area in ("all", journey["area"])}
        return {"findings": [one for one in handed.get("findings", []) if not findings.problems(one)],
                "checked": [dict(one, reused=True, state="build") for one in handed.get("checked", []) if one.get("check") in mine],
                "evidence": "build"}
    why, last = "this app has no browser to drive", ""
    if scope.get("root") and not running_checkout(scope["root"]):
        why = "a folder you chose is read, never run; only the checkout Jarvis runs from is walked"
    if running_checkout(scope.get("root")):
        root, cache = Path(scope["root"]), scope.get("cache")
        mark = content_mark(root)
        kept = cache.get(f"journeys:{area}:{mark}") if cache is not None else None
        if kept:  # the same pages as at that walk: nothing new to see
            when = f"{datetime.fromtimestamp(kept['at']):%Y-%m-%d %H:%M}"
            return {"findings": kept["findings"], "evidence": "runtime", "journeys": 0,
                    "checked": [dict(one, reused=True, state="reused", what=f"{one['what']} (walked {when}, the pages are the same)")
                                for one in kept["checked"]]}
        try:
            walked = walk_apart(root, area, scope)
        except NotWalked as problem:
            why = str(problem)
            before = cache.get("journeys:last") if cache is not None else None
            last = (f" These pages were never walked as they are now; the last walk was {datetime.fromtimestamp(before['at']):%Y-%m-%d %H:%M}, "
                    "of other content." if before else " These pages were never walked.")
        else:
            if cache is not None and not any(state_of(one) != "checked" for one in walked["checked"]):
                cache[f"journeys:{area}:{mark}"] = {"at": time.time(), "findings": walked["findings"], "checked": walked["checked"]}
                cache["journeys:last"] = {"at": time.time(), "mark": mark}
            return walked | {"evidence": "runtime"}
    return {"findings": [], "evidence": "runtime",
            "checked": [{"check": journey["id"], "what": f"not walked: {why} ({journey['what']}).{last}", "reused": False,
                         "state": "skipped"}
                        for journey in JOURNEYS if area in ("all", journey["area"])]}


# Walking in another process

WALK_SECS = 100  # the whole walk; a review's source has two minutes (reviews.SOURCE_SECS)
SCRIPT = ("scripts", "review_journeys.py")
SHOWN = ("ui/web", "plugins/companion/web")  # the pages a walk shows
WALKERS = ("plugins/growth/ui_review.py", "scripts/review_journeys.py", "tests/desktop_page.py")
SECRET_NAME = ("KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL")
PROFILE = ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME")


class NotWalked(Exception):
    """Why the journeys couldn't be walked now, in a few words for the room."""


def running_checkout(root) -> bool:
    """Is this the checkout Jarvis itself runs from? Only its own code is ever run for a walk."""
    from plugins.growth import manifest

    try:
        return bool(root and manifest.RUNNING_FROM) and Path(root).resolve() == Path(manifest.RUNNING_FROM).resolve()
    except OSError:
        return False


def content_mark(root: Path) -> str:
    """A mark of everything a walk shows and is walked with: the same mark, the same walk."""
    mark = hashlib.sha256()
    files = [file for folder in SHOWN for file in sorted((root / folder).rglob("*")) if file.is_file()]
    for file in files + [root / name for name in WALKERS]:
        try:
            mark.update(file.relative_to(root).as_posix().encode() + b"\0" + file.read_bytes())
        except OSError:
            continue
    return mark.hexdigest()[:16]


def walk_environment(profile: str) -> dict:
    """What the walking process is given: no name that looks like a key or a login, and an empty,
    invented profile in place of the owner's folders."""
    kept = {name: value for name, value in os.environ.items() if not any(word in name.upper() for word in SECRET_NAME)}
    return kept | dict.fromkeys(PROFILE, profile) | {"PYTHONDONTWRITEBYTECODE": "1"}


def end_process(process):
    """Ends the walk with every browser it started, and waits for them, so nothing is left behind."""
    import psutil

    try:
        family = [*psutil.Process(process.pid).children(recursive=True), psutil.Process(process.pid)]
    except psutil.Error:
        family = []
    for one in family:
        try:
            one.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(family, timeout=5)
    process.wait(timeout=5)


def walk_apart(root: Path, area: str, scope: dict) -> dict:
    """The journeys, walked by this checkout's own script in a process of its own. Returns its answer
    after checking its shape; raises NotWalked with the reason."""
    script = root.joinpath(*SCRIPT)
    if not script.is_file():
        raise NotWalked("this checkout has no script that walks them")
    stop = scope.get("stop") or (lambda: False)
    until = min(time.monotonic() + WALK_SECS, scope.get("deadline") or float("inf"))
    with tempfile.TemporaryDirectory(prefix="jarvis-walk-") as profile:
        answer = Path(profile) / "answer.json"
        process = subprocess.Popen([sys.executable, str(script), "--area", area, "--out", str(answer)], cwd=str(root),
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                   env=walk_environment(profile))
        try:
            while process.poll() is None:
                if stop():
                    raise NotWalked("the review had to stop")
                if time.monotonic() >= until:
                    raise NotWalked("the walk took too long")
                time.sleep(0.2)
        finally:
            if process.poll() is None:
                end_process(process)
        if process.returncode:
            raise NotWalked("no browser could be started here")
        try:
            walked = json.loads(answer.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise NotWalked("the walk gave no answer that can be read") from None
    mine = {journey["id"] for journey in JOURNEYS if area in ("all", journey["area"])}
    checked = [one for one in walked.get("checked", []) if isinstance(one, dict) and one.get("check") in mine
               and isinstance(one.get("what"), str)] if isinstance(walked, dict) else []
    if {one["check"] for one in checked} != mine:
        raise NotWalked("the walk's answer doesn't cover the journeys")
    return {"findings": [one for one in walked.get("findings", []) if not findings.problems(one)],
            "checked": [{"check": one["check"], "what": one["what"][:400], "reused": False, "state": state_of(one)} for one in checked],
            "journeys": sum(state_of(one) == "checked" for one in checked)}
