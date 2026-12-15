"""Screenshots of the real desktop page with synthetic sessions (no engine, no account, no
microphone). Run: python scripts/desktop_screens.py <folder> <prefix>
Each picture is one state: what was heard, what waits, what happened. Phase 12 keeps the
before/after sets in documentation/phases/phase-12-screens/."""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from desktop_page import chromium, open_page, send

LONG_RO = ("Am programat întâlnirea cu echipa de proiect pentru joi dimineață, la ora nouă și "
           "jumătate, în sala mare de la etajul al doilea; am trimis invitația tuturor "
           "participanților și am atașat ordinea de zi actualizată, împreună cu raportul trimestrial.")
APPROVAL = {"id": "a1", "summary": "Send the email to Dana Example about the budget?",
            "preview": "To: dana@example.org\nSubject: Budget\n\nHi Dana, the numbers are attached.",
            "source": "voice", "job_id": None, "tool": "google__gmail_send",
            "target": "dana@example.org", "expires": 0}
FAILED_WORK = {"id": 7, "kind": "now", "goal": "What's on my calendar tomorrow?", "status": "failed",
               "result": "", "started": 0, "secs": 2.1, "counts": {}, "plan": [],
               "steps": [{"id": "c1", "title": "Calendar", "detail": "Google Calendar took too long to "
                          "answer. Try again in a moment.", "status": "error", "reason": "timeout",
                          "secs": 2.0}]}


def turn(page, words, spoken=True):
    send(page, {"type": "status", "value": "listening"}, {"type": "status", "value": "thinking"},
         {"type": "user", "text": words, "spoken": spoken})


def scenarios():
    def idle(page):
        pass

    def heard_speaking(page):
        turn(page, "What's the weather like in Bucharest tomorrow?")
        send(page, {"type": "status", "value": "speaking"},
             {"type": "assistant", "text": "Tomorrow in Bucharest: light rain, 9 degrees."})

    def approval(page):
        turn(page, "Email Dana that the budget numbers are attached")
        send(page, {"type": "approvals", "approvals": [APPROVAL | {"expires": time.time() + 600}]},
             {"type": "confirm", "prompt": "Send the email to Dana Example about the budget? Say yes or no.",
              "preview": APPROVAL["preview"]},
             {"type": "status", "value": "idle"})

    def approval_drawer_closed(page):
        approval(page)
        page.keyboard.press("Escape")
        page.wait_for_timeout(9000)

    def approval_keyboard(page):
        approval(page)
        page.evaluate("document.activeElement.blur()")
        for _ in range(60):
            page.keyboard.press("Tab")
            if page.evaluate("document.activeElement.id") == "confirm-no":
                break

    def failed(page):
        turn(page, "What's on my calendar tomorrow?")
        send(page, {"type": "work", "work": FAILED_WORK | {"status": "working", "steps": [
            FAILED_WORK["steps"][0] | {"status": "running"}]}},
             {"type": "work", "work": FAILED_WORK},
             {"type": "assistant", "text": "Google Calendar took too long to answer."},
             {"type": "assistant_end"}, {"type": "status", "value": "idle"})

    def incomplete(page):
        heard_speaking(page)
        send(page, {"type": "speech_failed", "category": "stall", "replay": True},
             {"type": "assistant_end"}, {"type": "status", "value": "idle"})

    def offline(page):
        turn(page, "Summarise my notes")
        send(page, {"type": "error", "reason": "offline",
                    "message": "I'm offline. Timers, volume, routines and other instant commands still work."},
             {"type": "status", "value": "idle"})

    def romanian(page):
        turn(page, "Programează întâlnirea cu echipa pentru joi dimineață la nouă și jumătate")
        send(page, {"type": "status", "value": "speaking"}, {"type": "assistant", "text": LONG_RO})

    return {"idle": idle, "heard-speaking": heard_speaking, "approval": approval,
            "approval-drawer-closed": approval_drawer_closed, "approval-keyboard": approval_keyboard,
            "failed": failed,
            "incomplete": incomplete, "offline": offline, "romanian": romanian}


SHOTS = [
    # name, scenario, stage, options
    ("window-idle", "idle", False, {}),
    ("stage-idle", "idle", True, {}),
    ("stage-heard-speaking", "heard-speaking", True, {}),
    ("stage-approval", "approval", True, {}),
    ("stage-approval-drawer-closed-after-fade", "approval-drawer-closed", True, {}),
    ("window-failed-action", "failed", False, {}),
    ("stage-failed-action", "failed", True, {}),
    ("window-incomplete-speech", "incomplete", False, {}),
    ("stage-offline", "offline", True, {}),
    ("stage-romanian-125", "romanian", True, {"scale": 1.25}),
    ("stage-approval-150", "approval", True, {"scale": 1.5}),
    ("window-romanian-narrow", "romanian", False, {"width": 780, "height": 600}),
    ("stage-narrow-approval", "approval", True, {"width": 780, "height": 600}),
    ("stage-reduced-motion-failed", "failed", True, {"reduced": True}),
    ("window-keyboard-cancel-focused", "approval-keyboard", False, {}),
]


def main(folder: str, prefix: str):
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    plays = scenarios()
    with sync_playwright() as playwright:
        browser = chromium(playwright)
        for name, scenario, stage, options in SHOTS:
            page, errors = open_page(browser, **options)
            if stage:
                page.evaluate("setStage(true)")
                page.wait_for_timeout(1400)
            plays[scenario](page)
            page.wait_for_timeout(700)
            page.screenshot(path=out / f"{prefix}-{name}.jpg", type="jpeg", quality=80)
            if errors:
                print(name, "page errors:", errors)
            page.context.close()
        browser.close()


if __name__ == "__main__":
    main(*sys.argv[1:3])
