"""Pictures of every screen of the desktop window, filled with made-up data (no engine, no
account, no microphone). Run: python scripts/ui_tour.py <folder> [1920x1080 ...] [--only name]
Sizes run side by side. It also says when text sticks out of the window or a page has an error."""
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
os.environ["PYTHON_KEYRING_BACKEND"] = "keyring.backends.null.Keyring"  # never the user's own keys

NOW = time.time()
SIZES = ["1920x1080", "1440x900", "1024x768"]
LONG = "Compare the three apartments near the university by rent, commute, noise and what the contract says about leaving early"


def job(number, goal, status, **more):
    return {"id": f"task-{number}", "kind": "background", "goal": goal, "status": status, "started": NOW - 340,
            "secs": 340, "priority": 0, "result": "", "receipts": [], "sources": [], "step": "",
            "steps": [], "plan": [], "counts": {}, "done": 0, "total": 0, "reviewed": False, "spent": 0.12, "worked": 372, "estimate": None} | more


WORKING = job(12, "Find a quiet weekend trip under 300 euro", "working", step="Comparing trains to Brașov",
              plan=[{"text": "Find places within four hours", "done": True},
                    {"text": "Compare trains and hotels", "done": False},
                    {"text": "Write a one-page plan", "done": False}],
              counts={"steps": 7, "sources": 4},
              steps=[{"id": "1", "title": "Web search", "detail": "Four hours from Bucharest by train",
                      "status": "ok", "secs": 1.8},
                     {"id": "2", "title": "Read a page", "detail": "Timetable, Bucharest to Brașov",
                      "status": "running"}])
WORKING |= {"done": 1, "total": 3}
JOBS = [WORKING, job(13, "Email Dana the lab numbers", "needs_you", done=2, total=3), job(11, LONG, "queued"),
        job(10, "Summarise the operating systems lecture", "done", result="Saved Lecture 9.docx in Documents\\Jarvis.",
            board=True),
        job(9, "Find a cheaper phone plan", "done", result="Saved the comparison.", reviewed=True)]
SCHEDULED = [{"title": "Morning", "when": "every day at 07:30", "kind": "protocol", "run": "Start the morning protocol"},
             {"title": "What's new in my inbox?", "when": "weekdays at 18:00", "kind": "ask", "run": "What's new in my inbox?"}]
FILE = {"kind": "text", "name": "Lecture 9.docx", "can_undo": False, "changes": [
    {"id": 1, "line": 5, "old": "Aging means that a waiting process gets more important.",
     "new": "Aging raises the priority of a process the longer it waits.", "why": "The slides say it this way."}],
    "lines": [{"kind": kind, "text": text} for kind, text in [
        ("h1", "Lecture 9: scheduling"), ("p", "The scheduler chooses which process runs next, and for how long."),
        ("h2", "Round robin"), ("p", "Every process gets the same short slice of time, one after the other."),
        ("h2", "Priorities"), ("p", "Aging means that a waiting process gets more important."),
        ("li", "High priority runs first"), ("li", "Without aging, the others can starve"),
        ("h2", "For the exam"), ("p", "Know how to draw the timeline for three processes.")]]}
THREAD = {"id": "task-10", "goal": JOBS[3]["goal"], "files": [{"id": "1", "name": "Lecture 9.docx"}, {"id": "2", "name": "Cards.xlsx"}], "sources": [{"title": "Scheduling notes", "url": "https://example.org/a"}],
          "steps": [{"title": "Read a file", "detail": "Lecture 9.pptx", "status": "ok", "secs": 1.2},
                    {"title": "The slides repeat each example twice, so I keep only the clearer one.", "status": "thought"},
                    {"title": "Make a Word document", "detail": "", "status": "ok", "secs": 4.1}], "messages": [
    {"who": "user", "text": JOBS[3]["goal"], "ts": NOW - 900},
    {"who": "jarvis", "text": "The lecture is about scheduling: round robin, priorities and starvation.\n---\n"
                              "## Main points\n- **Round robin** gives each process a slice\n- **Aging** prevents starvation",
     "ts": NOW - 600},
    {"who": "user", "text": "Add three exam questions", "ts": NOW - 300},
    {"who": "jarvis", "text": "Added three questions at the end of Lecture 9.docx.", "ts": NOW - 100}]}


def memories(*texts):
    return [{"id": number, "text": text, "pinned": number == 1} for number, text in enumerate(texts, 1)]


THINGS = {
    "message": "", "has_todos": True,
    "files": [{"id": "1", "name": "Lecture 9.docx", "made": NOW - 3000}, {"id": "2", "name": "A cat on the moon.png", "made": NOW - 90000}],
    "notes": [{"id": 1, "text": "Ask the landlord about the heating before Friday", "ts": NOW - 4000},
              {"id": 2, "text": "Book idea: Thinking in Systems", "ts": NOW - 90000}],
    "pins": [{"id": 1, "title": "Exam dates", "text": "Algebra on 14 January, Databases on 21 January."}],
    "has_clipboard": True, "clipboard_on": True,
    "clips": [{"id": 3, "ts": NOW - 90, "text": "https://library.example.edu/room/204", "pinned": False},
              {"id": 1, "ts": NOW - 9000, "text": "12 Garden Street, apartment 4", "pinned": True}],
    "goals": [{"id": 1, "text": "Finish the thesis", "due": "2027-06-01", "per_week": 3, "this_week": 2, "progress": "2 of 3 sessions this week, 159 days left"}],
    "habits": [{"id": 1, "name": "gym", "per_week": 3, "today": False, "this_week": 2, "streak": 4, "week": [True, False, True, False, False, False, False], "progress": "2 of 3 this week, 4 weeks in a row"}],
    "has_goals": True, "has_habits": True,
    "timers": [{"id": 1, "label": "Pasta", "due": NOW + 540}, {"id": 2, "label": "Call the dentist", "due": NOW + 9000}],
    "projects": [{"id": 1, "name": "Apartment search", "open": True, "items": [], "pins": []},
                 {"id": 2, "name": "Rome trip", "open": False, "items": [
                     {"id": 5, "kind": "task", "text": "Book the train to the airport", "title": "", "done": 0}], "pins": []}],
    "routines": [{"name": "study", "steps": ["Open Notion", "Play lo-fi", "Set a 50-minute timer"]},
                 {"name": "good night", "steps": ["Pause the music", "Turn the PC to sleep"]}],
}
PROTOCOLS = {
    "error": "", "message": "", "running": False, "tools": {}, "sources": {},
    "templates": [{"key": key, "title": key, "description": ""} for key in
                  ("Morning", "End of day", "Meeting prep", "Important university email")],
    "protocols": [
        {"id": 1, "name": "study", "words": ["Open Notion", "Play lo-fi", "Set a timer for 50 minutes"],
         "when": ["every weekday at 17:00"], "next": NOW + 4000,
         "runs": [{"started": NOW - 80000, "status": "done", "test": False, "report": "all three steps done"},
                  {"started": NOW - 180000, "status": "failed", "test": False, "report": "Notion didn't open"}], "steps": [{"do": "open_app", "name": "Notion"}, {"do": "say", "text": "Good luck"},
                                                      {"do": "wait", "seconds": 5}],
         "triggers": [], "last_run": NOW - 80000, "last_result": "all three steps done"},
        {"id": 2, "name": "good night", "words": ["Pause the music", "Dim the screen"], "when": [], "steps": [],
         "triggers": [], "last_run": None, "last_result": ""}],
}


def turn(number, text, reply, problems=(), **more):
    return {"id": 1000 - number, "ts": NOW - number * 1900, "how": "key", "text": text, "heard": text, "reply": reply,
            "problems": [{"kind": kind, "text": why} for kind, why in problems], "actions": [], "answered_by": "Claude Haiku",
            "text_kept": 1, "recording": number % 3 == 1, "stt_ms": 210, "llm_ms": 640, "audio_ms": 910, "error": None,
            "conversation": 99 - number // 5, "dollars": 0.0021, "mic": "Webcam", "stt": "parakeet", "starred": None,
            "rating": None, "note": None, "reviewed": None, "next": None} | more


SAID = [
    turn(1, "What's the weather tomorrow?", "Light rain, nine degrees."),
    turn(2, "Set a chimer for ten minutes", "I can't set a chimer.",
         [("You corrected it", "Next you said: “No, I said timer”")], audio_ms=1100,
         next={"kind": "teach", "text": "Teach “a chimer” → “a timer”"}),
    turn(3, "Next song", "Skipped.", answered_by="instant: media", llm_ms=None, audio_ms=260, dollars=None, stt_ms=190),
    turn(4, "Compare the two phones we looked at yesterday", "The second one is cheaper and lasts longer.",
         [("Slow", "3.1 s until the first sound")], answered_by="Claude Sonnet", llm_ms=2500, audio_ms=3100, dollars=0.021,
         starred=1),
    turn(5, "Add milk to my list", "Added milk.", how="typed", recording=False, mic=None,
         actions=[{"id": "a", "name": "todo__add", "args": {}, "status": "ok"}]),
    turn(6, "Play some jazz", "Playing Jazz Radio.", rating=-1, note="should have used my playlist", mic="Buds"),
]
MORE_SAID = ["What's on my calendar?", "Open Notion", "Volume to 30", "How long is left on the timer?", "Read my new email",
             "What is an eigenvector?", "Remind me to call the dentist at six"]
SAID += [turn(n, MORE_SAID[n % 7], "Here you go: a short answer to that.", mic="Buds" if n % 2 else "Webcam") for n in range(7, 160)]
TALK_LOG = {"keep_recordings": True, "recordings_asked": True, "recordings_count": 31, "keep_history": True}


def talk_answers():
    from core import talk_log

    look = {"columns": None, "grouped": False, "views": [{"name": "Slow answers", "query": {"flags": ["slow"]}, "columns": ["time", "you", "speed"]}]}
    return {
        "talk.page": talk_log.page(SAID, {}, 60) | {
            "titles": {number: title for number, title in enumerate(["Dinner ideas", "Weekend trip", "Exam plan", "Music"] * 25)}, "look": look,
            "undo": {"turn": 995, "what": "milk is off your list"}, "week": talk_log.week(SAID, NOW)},
        "talk.words": [{"heard": "chimer", "meant": "timer", "times": 6, "sentence": "Set a chimer", "said": "Set a timer",
                        "taught": False, "known": False},
                       {"heard": "brush off", "meant": "Brașov", "times": 3, "sentence": "", "said": "", "taught": True, "known": False}],
        "talk.insights": {"asked": talk_log.asked_most(SAID), "mics": talk_log.by_microphone(SAID), "hours": talk_log.by_hour(SAID),
                          "speeds": [{"name": "Claude Haiku", "ms": 910, "turns": 48}, {"name": "Claude Sonnet", "ms": 1700, "turns": 6}]},
    }


def cost(name, dollars, calls):
    return {"name": name, "dollars": dollars, "calls": calls, "tokens_in": calls * 2100, "tokens_out": calls * 160,
            "unpriced": 0}


SPENDING = {
    "total": cost("", 1.84, 412),
    "by_source": [cost("Voice", 0.92, 350), cost("Background jobs", 0.81, 40), cost("Titles", 0.11, 22)],
    "by_model": [cost("Claude Haiku", 1.03, 372), cost("Claude Opus", 0.81, 40)],
    "by_day": [cost(f"2026-12-{day}", 0.1 + day % 4 * 0.12, 30) for day in range(16, 23)],
    "recent": [{"ts": NOW - 60 * n, "source": "Voice", "model": "Claude Haiku", "tokens_in": 2140, "tokens_out": 96,
                "dollars": 0.0021} for n in range(4)],
}
ACTIVITY = {
    "average": {"turns": 48, "stt": 210, "llm": 640, "audio": 910},
    "latency": [{"ts": NOW - 60 * n, "stt": "parakeet", "stt_ms": 200 + n * 9, "llm_ms": 610, "audio_ms": 890}
                for n in range(4)],
    "tool_calls": [{"ts": NOW - 90, "plugin": "weather", "tool": "forecast", "status": "ok", "reason": ""},
                   {"ts": NOW - 400, "plugin": "google", "tool": "calendar_today", "status": "error", "reason": "timeout"}],
}
ABOUT = {
    "name": "Alex", "facts": memories("Studies computer science, second year", "Prefers trains to flying",
                                      "Works best in the evening, with quiet music"),
    "suggestions": [{"id": 9, "text": "Your parents live in Cluj"}], "tidied": [],
    "lessons": [{"id": 1, "text": "“The usual” means the study protocol"}],
}
DASHBOARD = {
    "timers": [{"id": 1, "label": "Pasta", "kind": "timer", "due": NOW + 540}],
    "weather": {"temp": 4, "now": "light rain", "city": "Bucharest", "high": 6, "low": 1, "tomorrow": "cloudy"},
    "google": {"emails": [{"sender": "Dana"}, {"sender": "University library"}], "events": [
        {"time": "23:58", "title": "Study group"}]},
    "todos": ["Call the bank", "Finish the algebra sheet"], "name": "Alex", "noticed": 1,
    "routines": ["study", "good night"], "task": None, "briefing": None, "pins": THINGS["pins"],
    "today": {"questions": 1, "spent": cost("", 0.42, 61), "limit": 3}, "setup": [],
    "since": [{"text": "2 jobs finished: Compare three hotels in Rome, Find a used road bike", "ask": "What did my jobs find?"},
              {"text": "1 promise due: send Alex the slides", "ask": "What am I forgetting?"},
              {"text": "Yesterday: 34 questions, $0.61", "ask": ""}],
    "usual": {"kind": "mode", "name": "study", "days": 5},
}
CONVERSATIONS = [{"id": n, "title": title, "ts": NOW - age * 3600, "asked": 3} for n, (title, age) in enumerate([
    ("Weekend trip under 300 euro", 1), ("Explain page replacement", 3), ("Email to the library", 5),
    ("Dinner with what's in the fridge", 27), ("Algebra: eigenvalues", 30), (LONG, 52)], 2)]
BOARD = {"title": "Three quiet weekend trips under 300 euro", "sources": [
    {"title": "CFR timetable", "url": "https://example.org/a"}, {"title": "Brașov guide", "url": "https://example.org/b"}],
    "cards": [{"kind": "number", "value": "214 €", "title": "Cheapest whole trip", "text": "Brașov, two nights"},
              {"kind": "bars", "title": "Total cost", "bars": [{"label": "Brașov", "value": 214},
                                                               {"label": "Sinaia", "value": 251}, {"label": "Sibiu", "value": 288}]},
              {"kind": "list", "title": "Why Brașov", "points": ["2 h 40 min by train, no changes",
                                                                 "Hotel with breakfast in the old town", "Trails start in the city"]},
              {"kind": "text", "title": "What to watch", "text": "The 18:10 train sells out on Fridays. Book by Wednesday."}]}
ANSWER = """Brașov is the best fit: 214 euro for two nights.
---
| Place | Train | Two nights | Total |
|---|---|---|---|
| **Brașov** | 2 h 40 | 142 € | **214 €** |
| Sinaia | 1 h 50 | 189 € | 251 € |
| Sibiu | 5 h 10 | 168 € | 288 € |

1. Book the 18:10 train by Wednesday.
2. Pick the hotel with free cancelling.
"""
APPROVAL = {"id": "a1", "summary": "Send the email to Dana Example about the budget?",
            "preview": "To: dana@example.org\nSubject: Budget\n\nHi Dana, the numbers are attached.\n\nAlex",
            "source": "voice", "job_id": None, "tool": "google__gmail_send", "target": "dana@example.org",
            "expires": NOW + 3000}


def plugins():
    found = []
    for path in sorted((ROOT / "plugins").glob("*/plugin.json")):
        manifest = json.loads(path.read_text(encoding="utf-8"))
        fields = [{"key": key, "value": field.get("default"), **field} for key, field in
                  manifest.get("settings", {}).items()]
        found.append({"name": manifest["name"], "version": manifest["version"], "status": "loaded", "enabled": True,
                      "description": manifest["description"], "permissions": manifest.get("permissions", []),
                      "settings": fields, "error": None})
    return found


def measured(turns, ms):
    return {"turns": turns, "ms": ms, "instant": 41, "missed": 3, "cuts": 1, "errors": 2, "background": 1, "success": 94}


PERFORMANCE = {"rows": [{"endpoint": 210, "stt": 96 + n * 4, "model": 640 + n * 30, "tts": 380, "output": 45, "total": 1370 + n * 34,
                         "cpu": 9.5, "basis": "speech_end_to_write"} for n in range(6)], "cuts": 1, "gaps": 0,
               "weeks": [measured(181, 1420), measured(96, 1810)], "endings": {"key": 6, "smart_turn": 31, "silence": 4},
               "start": {"window": 1.4, "ready": 6.2, "plugins": 1.9, "ears": 2.8, "voice": 2.1}}
PHONE = {"step": "ready", "text": "", "url": "https://desk.example.ts.net:8443", "phones": [
    {"id": 1, "name": "Galaxy", "seen": NOW - 5000, "push": True}]}


def providers():
    from core.providers import PRESETS

    model = {"id": "m1", "name": "OpenRouter", "base_url": "https://openrouter.ai/api/v1", "model": "vendor/text-model",
             "price_in": 0.1, "price_out": 0.4}
    return {"providers": [model], "presets": PRESETS, "brain": "claude", "jobs_brain": "m1", "accounts": [
        {"id": "m1", "name": "OpenRouter", "base_url": model["base_url"], "has_key": True, "tested": None,
         "models": [model | {"used_for": ["does background jobs"]}]}]}


def answers(empty=False):
    given = {"plugins": plugins()}
    if empty:
        return given
    everything = [{"name": one["name"], "title": one["name"].replace("_", " ").capitalize(), "on": number != 3,
                   "enabled": number != 3, "description": one["description"],
                   "commands": ["Set a timer for ten minutes", "Next song"][: number % 3],
                   "features": [{"title": "Send an email", "text": "Writes it and sends it after your yes.", "asks": True}]}
                  for number, one in enumerate(plugins()[:10])]
    return given | {
        "tasks_list": JOBS, "task_thread": THREAD, "message_task": {"error": ""}, "scheduled": SCHEDULED, "file.read": FILE,
        "dashboard": DASHBOARD, "conversations": CONVERSATIONS, "things": THINGS, "protocols": PROTOCOLS,
        "open_conversation": [
            {"ts": NOW - 3600, "role": "user", "text": "Find a quiet weekend trip under 300 euro", "channel": ""},
            {"ts": NOW - 3500, "role": "assistant", "text": "Brașov is the quietest trip under 300 euro: two nights, train both ways.", "channel": ""},
        ],
        "change_thing": THINGS, "todo_list": {"tasks": [{"id": 1, "text": "Call the bank", "due": "2026-12-22"}], "error": ""},
        "talk_log": TALK_LOG, "questions": [{"key": "q", "kind": "misheard", "heard": "chimer", "meant": "timer"}],
        "spending": SPENDING, "activity": ACTIVITY, "about_you": ABOUT, "everything": everything,
        "automation": {"jobs": JOBS, "quiet": {"available": True, "on": False, "until": None}},
        "player": {"title": "Weightless", "artist": "Marconi Union", "paused": False, "volume": 40},
        "performance": PERFORMANCE, "phone": PHONE, "providers": providers(),
        **talk_answers(), **prefs_answers(), "talk.teach": {"learned": {"heard": "a chimer", "meant": "a timer", "whole": False}, "error": None},
        "corrections": [{"heard": "chimer", "meant": "timer", "whole": False}],
    }


def updates_state(**changes):
    """What plugins/updates state() gives, as version 0.7.6 with newer ones out."""
    from plugins.updates.changes import from_git
    from plugins.updates.notes import NOTES, version_numbers

    own, changed = (0, 7, 6), from_git()
    changed = changed or {note["version"]: [{"id": "f07c8e6", "when": "2026-12-20", "title": "Read the calendar back after adding an event",
                                             "where": "google, tests", "files": 3, "plus": 64, "minus": 12, "more": ""}] for note in NOTES}
    versions = [note | {"changes": changed.get(note["version"], []), "installed": NOW - 90000 if note["version"] == "0.6.2" else 0,
                        "state": "newer" if (one := version_numbers(note["version"])) > own else "current" if one == own else "older"}
                for note in NOTES]
    return {"version": "0.7.6", "build": "f07c8e6", "why_not": "", "checked": NOW - 600, "latest": NOTES[0]["version"], "newer": True,
            "has_installer": True, "size_mb": 214, "stage": "idle", "busy": False, "message": "", "reply": "", "done_mb": 0, "percent": 0,
            "speed_mb": 0, "left_secs": 0, "target": "", "in_the_way": "", "log": "", "back": "0.6.2", "unseen": [], "versions": versions,
            "history": [{"version": "0.7.7", "from": "0.7.6", "at": NOW - 4000, "how": "put back"},
                        {"version": "0.7.6", "from": "0.6.2", "at": NOW - 9000, "how": "updated"},
                        {"version": "0.6.2", "from": "0.5.1", "at": NOW - 90000, "how": "updated"}]} | changes


def updates_screen(**changes):
    def act(page):
        page.evaluate("async update => { window.sampleAnswers.updates = update; await openUpdates(); }", updates_state(**changes))
    return act


def prefs_answers():
    from core import modes
    from ui.hotkey import DICTATION_KEYS, TALK_BUTTONS

    class Nothing:
        get = staticmethod(lambda key: {})

    return {
        "prefs.sentences": {"timers": ["Set a timer for 5 minutes", "10 minute timer"], "clock": ["What time is it?"]},
        "prefs.voice": {"values": {"live_words": True, "favourite_mic": "Headset (Galaxy Buds)", "talk_button": "off", "read_key": "5", "box_key": "6",
                                   "only_my_voice": False, "both_languages": False}, "buttons": TALK_BUTTONS, "keys": DICTATION_KEYS,
                        "microphones": ["Webcam", "Headset (Galaxy Buds)"], "knows_me": False, "other_language": False,
                        "dictated": [{"text": "Dear Ana, thanks for the notes.", "ts": 1.7664e9}]},
        "prefs.modes": {"modes": modes.all_modes(Nothing), "now": "study"},
        "prefs.changed": [{"plugin": "", "key": "graphics", "title": "Graphics", "value": "minimal", "default": "balanced"},
                          {"plugin": "tasks", "key": "max_steps", "title": "Most steps per task", "value": 60, "default": 40}],
        "prefs.connections": [
            {"key": "claude", "name": "Claude", "note": "Answers you and does background tasks", "state": "works", "text": "Worked today at 14:05", "test": True},
            {"key": "google", "name": "Google Calendar and Gmail", "note": "Your events and email", "state": "missing", "text": "Connect Google for your calendar and email", "test": False},
            {"key": "weather", "name": "Weather", "note": "Your city", "state": "works", "text": "Worked yesterday at 09:10", "test": True},
            {"key": "telegram", "name": "Telegram", "note": "Ask Jarvis from your phone", "state": "trouble", "text": "Failed yesterday at 21:30. Telegram took too long to answer.", "test": True},
            {"key": "media", "name": "Music", "note": "Plays songs, pauses and skips", "state": "works", "text": "Tested today at 08:15", "test": True},
            {"key": "calls", "name": "Calls", "note": "Rings people on Viber, WhatsApp or by phone", "state": "trouble", "text": "Failed on 25 December", "test": True},
            {"key": "documents", "name": "New files", "note": "PDF, Word, Excel and slides", "state": "untried", "text": "Ready, not used yet", "test": False},
            {"key": "lights", "name": "Home Assistant", "note": "Your lights and plugs", "state": "off", "text": "Switched off", "test": False}],
        "prefs.test": {"ok": True, "text": "Claude answers."},
        "broken_report": "# Jarvis: the voice part stopped\n\nError: OSError: [Errno -9999] Unanticipated host error",
        "prefs.care": {"backup": {"on": True, "copy": "", "last": None, "suggested": ["G:\\My Drive\\Jarvis backups"]},
                       "sync": {"folder": "G:\\My Drive\\Jarvis sync", "suggested": [], "pc": "Laptop",
                                "others": [{"pc": "Desktop", "when": 1.7664e9}]},
                       "keys": {"on": True, "others": [{"pc": "Desktop", "when": 1.7664e9, "opens": True}], "last": 1.7664e9,
                                "error": "", "suggested": "", "count": 7}},
    }


FINDS = [
    {"id": 2, "path": "voice/edge.py", "line": 212, "kind": "bug", "title": "A voice without sound is never put to rest", "commit_": "a1b2c3d",
     "why": "The counter goes back to zero before it is looked at, so a broken online voice is asked again for every sentence.",
     "before": "        self.misses = 0\n        if self.misses >= 2:\n            self.rests_until = now + REST_SECS\n        return None",
     "after": "        self.misses += 1\n        if self.misses >= 2:\n            self.misses = 0\n            self.rests_until = now + REST_SECS\n        return None",
     "state": "open", "decided": None},
    {"id": 1, "path": "core/knowledge.py", "line": 88, "kind": "speed", "title": "The index is read once for every word", "commit_": "",
     "why": "One question with all words asks the database once.", "state": "open", "decided": None,
     "before": "    for word in words:\n        rows += db.execute(FIND, (word,)).fetchall()",
     "after": "    rows = db.execute(FIND, (\" OR \".join(words),)).fetchall()"}]
NIGHT = {"on": True, "start": 1, "until": 6, "parts": 60, "dollars": 1.0, "fix": True, "checkout": True, "branch": "growth/night",
         "ai": {"name": "Kimi (Moonshot)", "model": "kimi-k3", "local": False, "priced": True}, "cannot": "", "now": None,
         "services": [{"name": name, "page": "https://example.org", "connected": name.startswith(("Claude", "Kimi")), "local": "this PC" in name}
                      for name in ("Claude", "OpenAI", "Google Gemini", "Groq", "OpenRouter", "Mistral", "DeepSeek", "Grok (xAI)",
                                   "Kimi (Moonshot)", "Qwen (Alibaba)", "NVIDIA (Nemotron)", "Ollama (this PC)")],
         "read": 412, "all": 1240, "areas": [
             {"name": "Core", "read": 130, "all": 210, "open": 1, "done": 4}, {"name": "Brain", "read": 60, "all": 74, "open": 0, "done": 2},
             {"name": "Voice", "read": 82, "all": 160, "open": 1, "done": 3}, {"name": "Window", "read": 90, "all": 380, "open": 0, "done": 0},
             {"name": "Plugins", "read": 50, "all": 380, "open": 0, "done": 1}, {"name": "Phone app", "read": 0, "all": 36, "open": 0, "done": 0}],
         "nights": [{"id": 3, "started": NOW - 30000, "parts": 60, "found": 2, "fixed": 1, "dollars": 0.31, "requests": 71, "why": "The 60 parts for one night are read."},
                    {"id": 2, "started": NOW - 116000, "parts": 41, "found": 5, "fixed": 4, "dollars": 0.22, "requests": 50, "why": "The night was over."}],
         "words": "I read 60 parts of my own code and found 2 things to fix. 1 fix is ready on the branch growth/night.",
         "finds": FINDS, "changed": [FINDS[1] | {"id": 7, "state": "done", "decided": NOW - 90000, "title": "Two timers with the same name were mixed up", "path": "plugins/timers/plugin.py"}],
         "counts": {"open": 2, "done": 10, "no": 1}}
NIGHT_NOW = {"reading": "plugins/telegram/plugin.py", "waits": "", "parts": 12, "found": 1, "requests": 15, "dollars": 0.06, "started": NOW - 900, "by": "you",
             "trail": [{"path": "plugins/timers/plugin.py", "line": 1, "lines": 240, "found": 1}, {"path": "core/db.py", "line": 241, "lines": 220, "found": 0},
                       {"path": "core/db.py", "line": 1, "lines": 240, "found": 0}]}


def say(page, words, reply, send):
    send(page, {"type": "status", "value": "listening"}, {"type": "status", "value": "thinking"},
         {"type": "user", "text": words, "spoken": True})
    if reply:
        send(page, {"type": "status", "value": "speaking"}, {"type": "assistant", "text": reply},
             {"type": "assistant_end"}, {"type": "status", "value": "idle"})


def screens(send):
    """name -> (stage?, empty data?, what to do)"""
    def click(selector):
        return lambda page: page.evaluate("one => document.querySelector(one).click()", selector)

    def run(code):
        return lambda page: page.evaluate(code)

    def answer(page):
        say(page, "Find me a quiet weekend trip under 300 euro", ANSWER, send)

    def approval(page):
        say(page, "Email Dana that the numbers are attached", "", send)
        send(page, {"type": "approvals", "approvals": [APPROVAL]},
             {"type": "confirm", "prompt": APPROVAL["summary"] + " Say yes or no.", "preview": APPROVAL["preview"]},
             {"type": "status", "value": "idle"})

    def working(page):
        say(page, "Plan a quiet weekend trip in the background", "I'm on it. I'll tell you when it's done.", send)
        send(page, {"type": "work", "work": WORKING})
        page.evaluate("openTask('task-12')")

    def conversation(page):
        """The main view: two tasks that belong to the conversation, one waiting for a yes."""
        answer(page)
        say(page, "And send Dana the lab numbers", "", send)
        send(page, {"type": "work", "work": JOBS[1]},
             {"type": "assistant", "text": "The email is written. Run one was cut short, so I used run two."},
             {"type": "assistant_end"})
        say(page, "Find me a weekend trip in the background", "", send)
        send(page, {"type": "work", "work": WORKING}, {"type": "status", "value": "speaking"},
             {"type": "assistant", "text": "I'm on it. You'll see each step as I go."})
        page.evaluate("if (document.getElementById('desk').hidden) toggleDesk(true)")

    def thread(page):
        conversation(page)
        page.evaluate("openTask('task-10').then(() => { deskTab = 'steps'; renderThread(); })")

    def file(page):
        conversation(page)
        page.evaluate("openTask('task-10')")

    def failed(page):
        say(page, "What's on my calendar tomorrow?", "", send)
        step = {"id": "c1", "title": "Calendar", "detail": "Google Calendar took too long to answer.",
                "status": "error", "reason": "timeout", "secs": 2.0}
        send(page, {"type": "work", "work": job(0, "What's on my calendar tomorrow?", "failed", steps=[step])
                    | {"id": 7, "kind": "now"}},
             {"type": "assistant", "text": "Google Calendar took too long to answer."}, {"type": "assistant_end"},
             {"type": "status", "value": "idle"})

    def listening(page):
        send(page, {"type": "status", "value": "listening"}, {"type": "level", "value": -22})

    def speaking(page):
        say(page, "What's the weather like tomorrow?", "", send)
        send(page, {"type": "status", "value": "speaking"},
             {"type": "assistant", "text": "Tomorrow in Bucharest: light rain and nine degrees, so take a jacket."})

    def edit_protocol(page):
        page.evaluate("openProtocols()")
        page.wait_for_timeout(200)
        page.evaluate("editProtocol(window.sampleAnswers.protocols.protocols[0])")

    nothing = run("0")
    found = {
        "home": (False, False, nothing), "home-empty": (False, True, nothing),
        "chat-answer": (False, False, answer), "chat-approval": (False, False, approval),
        "chat-working": (False, False, working), "chat-failed": (False, False, failed),
        "home-listening": (False, False, listening),
        "loading": (False, True, lambda page: send(page, {"type": "status", "value": "loading"})),
        "things": (False, False, click("#things-button")),
        "things-empty": (False, True, run("document.body.classList.remove('at-home'); document.body.classList.add('at-things');"
                                          "renderThings({message:'',has_todos:false,notes:[],pins:[],timers:[],projects:[],routines:[]})")),
        "protocols": (False, False, click("#protocols-button")), "protocol-edit": (False, False, edit_protocol),
        "everything": (False, False, click("#everything-button")),
        "about": (False, False, click("#about-button")), "activity": (False, False, click("#activity-button")),
        "talk-log": (False, False, run("openTalkLog()")),
        "talk-detail": (False, False, run("openTalkLog().then(() => { chooseTurn(998); pickTurn(998); pickTurn(996) })")),
        "talk-grouped": (False, False, run("openTalkLog().then(() => document.getElementById('talk-group').click())")),
        "talk-words": (False, False, run("openTalkLog().then(() => showTalkTab('words'))")),
        "talk-insights": (False, False, run("openTalkLog().then(() => showTalkTab('insights'))")),
        "talk-mistakes": (False, False, run("openTalkLog().then(() => showTalkTab('mistakes'))")),
        "talk-kept": (False, False, run("openTalkLog().then(() => showTalkTab('kept'))")),
        "spending": (False, False, run("openSpending()")),
        "history": (False, False, run("openHistoryPage()")),
        "connect": (False, False, run("renderSetup(['weather','todo','google'].map(plugin=>({plugin}))); openConnect()")),
        "commands": (False, False, click("[data-commands]")),
        "stage-idle": (True, False, nothing), "stage-listening": (True, False, listening),
        "stage-speaking": (True, False, speaking), "stage-answer": (True, False, answer),
        "stage-approval": (True, False, approval), "stage-working": (True, False, working),
        "tasks": (False, False, conversation), "task-steps": (False, False, thread), "task-file": (False, False, file),
        "stage-tasks": (True, False, conversation), "stage-file": (True, False, file),
        "more": (False, False, click("#more-button")), "make": (False, False, run("showMakes(true)")),
        "stage-appearance": (True, False, run("document.getElementById('signal-panel').showPopover()")),
        "stage-ambient": (True, False, run("document.querySelector('[data-view=ambient]').click()")),
        "board": (True, False, lambda page: page.evaluate("board => showBoard(board)", BOARD)),
        "sunrise": (True, False, run("showWakeup({ringing:true,time:'07:30'})")),
        "stage-error": (True, False, lambda page: send(page, {"type": "error", "reason": "offline",
            "message": "I'm offline. Timers, volume, protocols and other instant commands still work."},
            {"type": "status", "value": "idle"})),
    }
    light = "layout = {...layout, theme: 'light'}; showTheme();"
    found |= {
        "light-home": (False, False, run(light)), "light-chat": (False, False, lambda page: (page.evaluate(light), answer(page))),
        "light-approval": (False, False, lambda page: (page.evaluate(light), approval(page))),
        "light-tasks": (False, False, lambda page: (page.evaluate(light), file(page))),
        "light-talk": (False, False, run(light + "openTalkLog().then(() => chooseTurn(998))")),
        "light-things": (False, False, run(light + "openThings()")), "light-settings": (False, False, run(light + "openSettings()")),
        "light-stage": (True, False, run(light)), "no-menu": (False, False, run("hideRail(true)")),
        "keys": (False, False, run("showKeys()")),
    }
    found["found-files"] = (False, False, lambda page: (answer(page), page.evaluate("""() => {
        foundFiles = [{name: 'Rental contract 2026.pdf', folder: 'Documents', path: 'C:/a.pdf', changed: 1766000000},
                      {name: 'Rental contract, old and signed by both of us, scanned.pdf', folder: 'Downloads', path: 'C:/b.pdf', changed: 1736000000}];
        showFoundFiles();
        carry({files: [{name: 'Biology notes.pdf', path: 'C:/c.pdf', picture: false}]});
    }""")))
    simple = "chooseSimple(true);"
    found |= {
        "simple-home": (False, False, run(simple)), "simple-chat": (False, False, lambda page: (page.evaluate(simple), answer(page))),
        "simple-approval": (False, False, lambda page: (page.evaluate(simple), approval(page))),
        "simple-tasks": (False, False, lambda page: (page.evaluate(simple), conversation(page))),
        "simple-things": (False, False, run(simple + "openThings()")),
        "simple-light": (False, False, lambda page: (page.evaluate(light + simple), answer(page))),
        "simple-to-stage": (True, False, lambda page: (page.evaluate(simple + "setStage(true)"), answer(page))),
    }
    busy = {"busy": True, "target": "0.8.0"}
    found |= {
        "updates-new": (False, False, updates_screen()),
        "updates-loading": (False, False, updates_screen(**busy, stage="downloading", done_mb=86, percent=40, speed_mb=11.4, left_secs=11)),
        "updates-waiting": (False, False, updates_screen(**busy, stage="waiting", in_the_way="a phone call")),
        "updates-failed": (False, False, updates_screen(stage="failed", log="Setup version: 6.4\nCopying file\nError 5: Access is denied.",
            message="The update to Jarvis 0.8.0 didn't finish: a file couldn't be replaced (code 4). You still have 0.7.6.")),
        "updates-changes": (False, False, lambda page: (updates_screen()(page), page.locator(".every-change > summary").first.click(),
                                                        page.locator(".every-change").first.scroll_into_view_if_needed())),
        "updates-find": (False, False, lambda page: (updates_screen()(page), page.fill("#update-find", "telegram"),
                                                     page.evaluate("document.querySelector('#update-find').scrollIntoView()"))),
        "updates-button": (False, False, lambda page: (updates_screen()(page), page.evaluate("closePanels()"))),
        "updates-end": (False, False, lambda page: (updates_screen()(page), page.locator("#update-force").scroll_into_view_if_needed())),
        "light-updates": (False, False, lambda page: (page.evaluate(light), updates_screen()(page))),
        "simple-updates": (False, False, lambda page: (page.evaluate(simple), updates_screen()(page), page.evaluate("closePanels()"))),
    }
    night = "localStorage.setItem('jarvis-growth-room', 'night'); sampleAnswers['growth.night'] = {night: %s}; document.getElementById('growth-button').click()"
    found |= {
        "growth-night": (False, False, run(night % json.dumps(NIGHT))),
        "growth-working": (False, False, run(night % json.dumps(NIGHT | {"now": NIGHT_NOW}))),
        "growth-new": (False, True, run(night % json.dumps(NIGHT | {"ai": None, "on": False, "cannot": "Connect an AI first.", "read": 0, "finds": [], "changed": [], "nights": [],
            "counts": {}, "words": "", "services": [one | {"connected": False} for one in NIGHT["services"]]}))),
        "light-growth": (False, False, run(light + night % json.dumps(NIGHT))),
    }
    found["broken"] = (False, False, run("showBroken('Windows didn\\'t give Jarvis the microphone or the speakers. Another app may be holding them, or one was unplugged.')"))
    found["broken-stage"] = (True, False, found["broken"][2])
    found["first-start"] = (False, True, run("openGuide()"))
    found["settings-find"] = (False, False, run("openSettings('voice').then(() => { document.getElementById('settings-find').value = 'micro'; findSettings(); })"))
    for tab in ("basics", "general", "look", "keys", "voice", "alerts", "modes", "ai", "models", "connections", "plugins", "data", "speed"):
        found[f"settings-{tab}"] = (False, False, run(f"openSettings('{tab}')"))
    found["settings-plugin-open"] = (False, False, run("openPlugins.add('morning'); openSettings('plugins').then(() => document.getElementById('plugin-morning').scrollIntoView())"))
    found["settings-fine-tuning"] = (False, False, run("openSettings('voice').then(() => { for (const part of document.querySelectorAll('.settings-more')) part.open = true; document.querySelector('.settings-more').scrollIntoView(); })"))
    return found


# Text wider than its own box without an ellipsis or a scrollbar, and things outside the window.
CUT_OFF = """() => [...document.querySelectorAll('button, h1, h2, h3, p, b, small, span, label, li, td')].filter(node => {
  if (!node.checkVisibility({visibilityProperty: true, opacityProperty: true}) || node.closest('.only-read-aloud')) return false;
  const box = node.getBoundingClientRect(), style = getComputedStyle(node);
  if (!box.width || !node.textContent.trim()) return false;
  const sideways = box.right > innerWidth + 1 && box.left < innerWidth && box.width > 1;
  const cut = node.scrollWidth > node.clientWidth + 2 && style.overflowX === 'hidden' && style.textOverflow !== 'ellipsis';
  return sideways || cut;
}).slice(0, 5).map(node => node.id || node.className + ': ' + node.textContent.trim().slice(0, 40))"""


def shoot(folder, size, names, look):
    from desktop_page import chromium, initial_state, open_page, send
    from playwright.sync_api import Error as PageError
    from playwright.sync_api import sync_playwright

    width, height = map(int, size.split("x"))
    problems = []
    with sync_playwright() as playwright:
        browser = chromium(playwright)
        for name, (stage, empty, act) in screens(send).items():
            if name not in names:
                continue
            page, errors = open_page(browser, width=width, height=height, reduced=not stage, answers=answers(empty),
                                     state=initial_state(settings={"layout": {"scene": look} if look != "focus" else {}}))
            if stage:
                page.evaluate("setStage(true)")
                page.wait_for_timeout(1300)
            try:
                act(page)
            except PageError as error:  # One screen that changed must not cost the pictures of all the others
                errors.append(f"couldn't be opened: {str(error).splitlines()[0]}")
            page.wait_for_timeout(900 if stage else 450)
            page.screenshot(path=Path(folder) / f"{name}-{size}.jpg", type="jpeg", quality=88)
            problems += [f"{name} {size}: {text}" for text in errors + page.evaluate(CUT_OFF)]
            page.context.close()
        browser.close()
    return problems


def main():
    words = sys.argv[1:]
    only = words[words.index("--only") + 1].split(",") if "--only" in words else None
    look = words[words.index("--look") + 1] if "--look" in words else "ink"
    sizes = [word for word in words[1:] if word[0].isdigit()] or SIZES
    Path(words[0]).mkdir(parents=True, exist_ok=True)
    names = [name for name in screens(None) if not only or any(one in name for one in only)]
    parts = [(size, names[start::2]) for size in sizes for start in range(2)]
    with ProcessPoolExecutor(4) as pool:
        for problems in pool.map(shoot, [words[0]] * len(parts), *zip(*parts), [look] * len(parts)):
            for problem in problems:
                print(problem)


if __name__ == "__main__":
    main()
