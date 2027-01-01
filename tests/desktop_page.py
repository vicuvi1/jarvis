"""The real desktop page (ui/web/index.html) in Chromium, with a stand-in for pywebview's API.

Used by tests/test_desktop_states.py and scripts/desktop_screens.py. Nothing here talks to an
engine, a microphone or the network: events are synthetic and go in through jarvis.onEvent,
exactly as ui/app.py sends them. The initial state comes from the real settings defaults.
"""
import glob
import json
import os
import sys
from types import SimpleNamespace

from core.paths import PROJECT_DIR
from core.settings import DEFAULTS

PAGE = (PROJECT_DIR / "ui" / "web" / "index.html").as_uri()

# Every API call the page makes is recorded in window.calls; unknown calls answer null.
# window.sampleAnswers (scripts/ui_tour.py) answers with sample data instead.
API_STUB = """(() => {
  window.calls = [];
  const answers = {
    async ready() { return window.initialState; },
    async dashboard() {
      return {timers: [], weather: null, google: null, todos: [], name: "", noticed: 0, routines: [],
              task: null, briefing: null, pins: [], today: {questions: 0, spent: null, limit: 3}, setup: []};
    },
    async conversations() { return []; },
    async open_conversation() { return []; },
    async providers() { return {providers: [], presets: {}, brain: "claude"}; },
    async player() { return null; },
    async timers() { return []; },
    async protocols() { return {protocols: []}; },
    async scheduled() { return []; },
    async automation() { return {jobs: [], quiet: {available: false, on: false, until: null}}; },
    async activity() { return {tool_calls: [], latency: [], average: {turns: 0}}; },
    async audio_profile() { return {pair: "", saved: false}; },
    async performance() { return {rows: [], cuts: [], gaps: [], weeks: []}; },
    async why_slow() { return window.whySlowLines || ["No timed answers yet."]; },
    async corrections() { return []; },
    async "prefs.room"() { return structuredClone(window.initialState.room); },
    async "talk.page"() {
      return {turns: [], more: false, found: 0, total: 0, menus: {by: [], how: [], plugin: [], problem: []},
              flags: {}, days: {}, open: 0, open_kinds: [], titles: {}, undo: null, look: {columns: null, grouped: false, views: []},
              week: {turns: 0, misheard: null, misheard_before: null, voice_ms: null}};
    },
    async plugins() { return []; },
    async mcp_servers() { return []; },
  };
  const api = new Proxy({}, {get(_, asked) {
    if (asked === "then") return undefined;
    return (...args) => {
      let name = asked;
      window.calls.push([name, ...args]);
      if (["talk", "prefs", "file"].includes(name)) name = `${name}.${args[0]}`;  // one method, many actions
      if (name === "growth" && `growth.${args[0]}` in (window.sampleAnswers || {})) name = `growth.${args[0]}`;
      if (name in (window.sampleAnswers || {})) return Promise.resolve(structuredClone(window.sampleAnswers[name]));
      return name in answers ? answers[name](...args) : Promise.resolve(null);
    };
  }});
  window.pywebview = {api};
})();"""


def chromium(playwright, *args: str):
    """The bundled Chromium; on a machine whose browser build doesn't match the installed
    Playwright, the newest one in PLAYWRIGHT_BROWSERS_PATH, or on Windows Microsoft Edge."""
    try:
        return playwright.chromium.launch(args=args)
    except Exception:
        folder = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")
        found = sorted(glob.glob(os.path.join(folder, "chromium-*", "chrome-linux*", "chrome")))
        if not found and sys.platform == "win32":
            return playwright.chromium.launch(channel="msedge", args=args)
        if not found:
            raise
        return playwright.chromium.launch(executable_path=found[-1], args=args)


def initial_state(**changes) -> dict:
    from ui.hotkey import DICTATION_KEYS
    from voice import cartesia, edge, speech, speech_plan
    from voice.room_card import room_card

    try:
        from ui.app import GAIN_OPTIONS, LISTEN_MODES
    except ImportError:  # Outside pytest on Linux: ui.app needs Windows-only packages.
        GAIN_OPTIONS = {"auto": "Auto (recommended)"}
        LISTEN_MODES = {"push_to_talk": "Push-to-talk (hold Ctrl+1)"}
    settings = dict(DEFAULTS) | changes.pop("settings", {})
    state = {
        "settings": settings, "appearance": settings.get("signal_appearance"), "private": False,
        "devices": [{"index": 1, "name": "Webcam microphone"}], "stt_options": ["parakeet", "whisper"],
        "english_only": ["moonshine"], "languages": {"en": "English", "ro": "Română"},
        "cloud_sample": False, "tts_options": speech.TTS_OPTIONS,
        "english_only_tts": sorted(speech.ENGLISH_ONLY_TTS),
        "kokoro_voices": speech.KOKORO_VOICES, "piper_voices": speech.PIPER_VOICES,
        "voice_places": speech_plan.voice_places(), "voice_order": list(speech_plan.order_of(settings)), "cartesia_voices": cartesia.RECOMMENDED,
        "speech_chunkings": speech.SPEECH_CHUNKING,
        "edge_voices": edge.EDGE_VOICES, "edge_voices_ro": edge.EDGE_VOICES_RO,
        "gain_options": GAIN_OPTIONS, "listen_modes": LISTEN_MODES,
        "dictation_keys": DICTATION_KEYS, "start_with_windows": False, "muted": False,
        "room": room_card(settings) | {"takes": [], "error": ""},
        "history": [], "conversation": 1, "error": None, "approvals": [], "jobs": [],
    }
    return state | changes


def open_page(browser, *, width=1280, height=820, scale=1.0, reduced=False, state=None,
              clock=False, answers=None, classic=False, offline_route=None, room="details"):
    """A new page with the app started (status idle). Returns (page, errors).
    room: which side of Growth opens ("details" is everything beside the night shift).
    clock: the page's timers only move with page.clock.run_for (to test the page resting)."""
    if classic:
        state = state or initial_state()
        settings = state["settings"]
        state = state | {"settings": settings | {"layout": settings.get("layout", {}) | {"classic": True}}}
    context = browser.new_context(viewport={"width": width, "height": height},
                                  device_scale_factor=scale,
                                  reduced_motion="reduce" if reduced else "no-preference")
    if offline_route:
        context.route("**/*", offline_route)
        context.set_offline(True)
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script(f"window.initialState = {json.dumps(state or initial_state())};")
    page.add_init_script(f"window.sampleAnswers = {json.dumps(answers or {})};")
    page.add_init_script(API_STUB)
    if room:
        page.add_init_script(f"localStorage.setItem('jarvis-growth-room', '{room}')")
    if clock:
        page.clock.install()
    page.goto("https://desktop.invalid/index.html" if offline_route else PAGE)
    page.evaluate("window.dispatchEvent(new Event('pywebviewready'))")
    if clock:
        page.clock.run_for(100)
    page.wait_for_function("window.calls.some(call => call[0] === 'ready') && state !== null",
                           polling=50 if not clock else "raf")
    send(page, {"type": "status", "value": "idle"})
    return page, errors


def press(page, selector):
    """Clicks something that may stand in the menu behind "More"."""
    if not page.locator(selector).is_visible():
        page.click("#more-button")
    page.click(selector)


def send(page, *events):
    """Events as ui/app.py hands them to the window."""
    for event in events:
        page.evaluate("event => jarvis.onEvent(event)", event)


def facts(page) -> SimpleNamespace:
    """What a user can read on screen right now (text only, no colours or motion)."""
    return SimpleNamespace(**page.evaluate("""() => ({
        state: document.getElementById('stage-state').textContent,
        headline: document.getElementById('headline').textContent,
    })"""))
