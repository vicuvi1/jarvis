"""Run with python -m ui.offline_brief. No engine, credentials, real inbox or alarms."""

import os
import re
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from threading import Lock
from uuid import UUID, uuid4
from zipfile import BadZipFile

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from lxml.etree import XMLSyntaxError

from core.paths import DATA_DIR
from core.work import Outcome
from plugins.documents.makers import write_word

DOCUMENT_ERRORS = (ValueError, OSError, BadZipFile, PackageNotFoundError, KeyError, XMLSyntaxError)


@dataclass(frozen=True)
class Message:
    id: str
    thread: str
    sender: str
    subject: str
    action: str = ""
    university: bool = False


MAIL = (
    Message("M01", "budget", "Mira Chen", "Design budget", "Review the estimate by Friday."),
    Message("M02", "studio", "Alex Reed", "Studio booking", "Confirm the room by 3 PM."),
    Message(
        "M03", "campus", "University office", "Enrollment", "Submit the form by Thursday.", True
    ),
    Message(
        "M04",
        "budget",
        "Mira Chen",
        "Revised design budget",
        "Approve the revised estimate by Friday.",
    ),
    *(Message(f"M{i:02}", str(i), "Daily Digest", f"Newsletter {i - 4}") for i in range(5, 19)),
)


def next_four(now):
    due = now.replace(hour=16, minute=0, second=0, microsecond=0)
    return due if due > now else due + timedelta(days=1)


def verify(path, items):
    paragraphs = [p.text for p in Document(path).paragraphs]
    if paragraphs != ["Inbox briefing", "Sample inbox · 18 messages", *items]:
        raise ValueError("Document did not match the selected threads")


class Brief:
    """One local workflow. Serialize window updates and recover the last committed batch."""

    def __init__(self, folder, now=datetime.now):
        self.folder = folder
        self.now = now
        self.lock = Lock()
        self.reset()
        self.folder.mkdir(parents=True, exist_ok=True)
        self.database = self.folder / "briefs.sqlite"
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, status TEXT, "
                "seen INTEGER, campus INTEGER, due TEXT, fail INTEGER, note TEXT, "
                "written INTEGER, version INTEGER)"
            )
            db.execute("CREATE TABLE IF NOT EXISTS reminders (job TEXT PRIMARY KEY, due TEXT)")
            self.restore(db)

    def reset(self):
        self.job = None
        self.version = 0
        self.status = "idle"
        self.read = 0
        self.threads = {}
        self.include = True
        self.path = None
        self.queue = {}
        self.due = None
        self.fail_once = False
        self.note = "Ready to review 18 sample messages."

    def destination(self):
        return self.folder / f"Inbox brief {UUID(hex=self.job).hex}.docx"

    def restore(self, db):
        row = db.execute("SELECT * FROM jobs ORDER BY rowid DESC LIMIT 1").fetchone()
        if not row:
            return
        (self.job, self.status, self.read, campus, due, fail, self.note, written, self.version) = (
            row
        )
        self.threads = {m.thread: m for m in MAIL[: self.read]}
        self.include, self.fail_once = bool(campus), bool(fail)
        self.due = datetime.fromisoformat(due)
        self.path = self.destination() if written else None
        self.queue = dict(db.execute("SELECT 'review',due FROM reminders WHERE job=?", (self.job,)))
        if self.status == "running":
            self.note = "Resuming the last saved step."
        if self.path:
            try:
                verify(self.path, self.items())
            except DOCUMENT_ERRORS:
                self.status = "failed"
                self.path = None
                self.note = "The saved document is missing or changed. I left it untouched."
        if self.status == "done" and self.queue.get("review") != self.due.isoformat(
            timespec="minutes"
        ):
            self.status = "partial"
            self.note = "The saved reminder could not be verified. Check the mock queue."

    def save(self, db):
        self.version += 1
        db.execute(
            "INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "status=excluded.status, seen=excluded.seen, campus=excluded.campus, "
            "fail=excluded.fail, note=excluded.note, written=excluded.written, "
            "version=excluded.version",
            (
                self.job,
                self.status,
                self.read,
                self.include,
                self.due.isoformat(),
                self.fail_once,
                self.note,
                self.path is not None,
                self.version,
            ),
        )

    def priorities(self):
        return [m for m in self.threads.values() if m.action and (self.include or not m.university)]

    def items(self):
        return [f"{m.sender} · {m.subject} [{m.id}] — {m.action}" for m in self.priorities()]

    def snapshot(self):
        return {
            "status": self.status,
            "read": self.read,
            "count": len(self.threads),
            "sources": [asdict(m) for m in self.priorities()] if self.read == len(MAIL) else [],
            "include": self.include,
            "file": str(self.path) if self.path else "",
            "reminder": self.queue.get("review", ""),
            "note": self.note,
            "due": self.due.isoformat(timespec="minutes") if self.due else "",
        }

    def advance(self, db):
        if self.status != "running":
            return
        if self.read < len(MAIL):
            for message in MAIL[self.read : self.read + 3]:
                self.threads[message.thread] = message
                self.read += 1
            self.note = (
                f"Read {self.read} of {len(MAIL)} messages."
                if self.read < len(MAIL)
                else "Grouped 17 threads. Preparing your document."
            )
            return
        items = self.items()
        if not self.path:
            path = self.destination()
            # A crash after publishing but before SQLite commit leaves an existing file.
            # Reconcile it in place. Never overwrite a modified document.
            if not path.exists():
                temp = path.with_suffix(".pending")
                write_word(
                    temp,
                    "Inbox briefing",
                    "Sample inbox · 18 messages\n\n" + "\n".join("- " + item for item in items),
                )
                verify(temp, items)
                if os.name == "nt":
                    temp.rename(path)  # Windows refuses to replace an existing destination.
                else:
                    os.link(temp, path)
                    temp.unlink()
            verify(path, items)
            self.path = path
            self.note = "Reopened the Word file and checked each priority."
            return
        verify(self.path, items)
        if self.fail_once:
            self.fail_once = False
            self.status = "partial"
            self.note = "Document verified. The simulated reminder failed. Retry just the reminder."
            return
        due = self.due.isoformat(timespec="minutes")
        db.execute("INSERT OR IGNORE INTO reminders VALUES (?,?)", (self.job, due))
        self.queue = dict(db.execute("SELECT 'review',due FROM reminders WHERE job=?", (self.job,)))
        if self.queue.get("review") != due:
            self.status = "failed"
            self.note = (
                "The reminder time differs. I kept the document and left the entry untouched."
            )
            return
        result = Outcome("done", f"Verified {len(items)} priorities and queued the mock reminder.")
        self.status, self.note = result.status, result.result

    def command(self, action, text="", fail=False):
        with self.lock, closing(sqlite3.connect(self.database)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            latest = db.execute(
                "SELECT id,version FROM jobs ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            if latest and latest != (self.job, self.version):
                self.restore(db)
                return self.snapshot() | {"reply": "Updated from another window. Check progress."}
            reply = ""
            if action == "start" and self.status in ("idle", "cancelled", "failed", "done"):
                self.reset()
                self.job = uuid4().hex
                self.fail_once = fail
                self.due = next_four(self.now())
                self.status = "running"
                self.note = "Reading the sample inbox."
            elif action == "step" or (action == "retry" and self.status == "partial"):
                if action == "retry":
                    self.status = "running"
                try:
                    self.advance(db)
                except DOCUMENT_ERRORS:
                    self.status = "failed"
                    self.note = (
                        "I couldn't verify the document. Check the output folder and restart."
                    )
                    self.path = None
            elif action == "stop" and self.status in ("running", "partial"):
                self.status = "cancelled"
                self.note = "Stopped. No reminder queued." + (
                    " Document kept." if self.path else ""
                )
            elif action == "ask":
                question = text.lower().strip()
                if (
                    re.search(r"\b(include|add|exclude|skip)\b", question)
                    and "university" in question
                ):
                    if self.status == "running" and not self.path:
                        self.include = not re.search(r"\b(skip|exclude)\b", question)
                        reply = (
                            "I'll include university messages."
                            if self.include
                            else "I'll leave university messages out."
                        )
                    else:
                        reply = "Change the scope during inbox review, before the file is written."
                elif "time" in question or "date" in question:
                    reply = self.now().strftime("%A, %d %B · %H:%M local time")
                elif "how many" in question or "status" in question:
                    reply = f"{self.read} messages read. {self.note}"
                else:
                    reply = "Offline mode supports status, local time and university scope changes."
            if self.job and action != "state":
                self.save(db)
            return self.snapshot() | {"reply": reply}


class OfflineAPI:
    def __init__(self, brief):
        self._brief = brief

    def command(self, action, text="", fail=False):
        return self._brief.command(action, text, fail)

    def open_document(self):
        path = self._brief.path
        if path and path.is_file():
            os.startfile(path)
            return True
        return False


def create_window():
    import webview

    page = Path(__file__).parent / "web" / "brief.html"
    api = OfflineAPI(Brief(DATA_DIR / "offline-briefs"))
    return webview.create_window(
        "Jarvis · Offline briefing",
        str(page),
        js_api=api,
        width=1120,
        height=810,
        min_size=(420, 560),
        background_color="#0c0c14",
    )


if __name__ == "__main__":
    import webview

    create_window()
    webview.start(private_mode=True)
