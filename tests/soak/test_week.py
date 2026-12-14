"""A simulated week of outward actions (roadmap phase 8, section 4.7), with no sleeps: every day
some emails wait for a yes, some approvals expire, two sends crash halfway (the provider got the
email, Jarvis died before writing it down), one hits a network outage, and Jarvis restarts three
times. The real approval inbox and action journal run on one database the whole week; Gmail is a
stand-in that counts what it really sent.

Release criteria checked at the end:
- at least 95 % of the sends that should succeed are done;
- zero emails sent without a yes on record;
- zero duplicate emails;
- every yes ends with a receipt, or as unsure and the user was told;
- nothing is left running or waiting.
"""
import pytest

from core.actions import Actions, action_key
from core.approvals import Approvals as Inbox
from core.approvals import PendingAction
from core.db import connect
from core.plugin import ToolResult
from core.receipts import receipt

pytestmark = pytest.mark.slow

DAYS = 7
PER_DAY = [3, 3, 3, 3, 3, 3, 2]
EXPIRE = {1, 6, 9, 13, 17}
CRASH = {4, 11}
OUTAGE = {15}
RESTART_AFTER_DAY = {1, 3, 5}


class Crash(Exception):
    """Jarvis died after the provider took the email."""


class FakeGmail:
    def __init__(self):
        self.sent: list[dict] = []
        self.crash_next = False
        self.down = False

    async def send(self, args: dict) -> ToolResult:
        if self.down:
            raise ConnectionError("network unreachable")
        self.sent.append(dict(args))
        if self.crash_next:
            self.crash_next = False
            raise Crash
        return ToolResult(f"Sent to {args['to']}.", receipt=receipt("email_sent", args["subject"], args["subject"], True))

    async def check(self, args: dict) -> dict | None:
        """Looks the email up in Sent, like the real Gmail tool's check."""
        found = next((mail for mail in self.sent if mail["subject"] == args["subject"]), None)
        return receipt("email_sent", found["subject"], found["subject"], True) if found else None


class Jarvis:
    """What survives a restart is the database; the inbox and the journal start fresh."""

    def __init__(self, path):
        self.path = path
        self.start()

    def start(self):
        self.db = connect(self.path)
        self.inbox = Inbox(self.db)
        self.actions = Actions(self.db)

    def restart(self):
        self.db.close()
        self.start()


async def test_a_week_of_outward_actions(tmp_path):
    jarvis = Jarvis(tmp_path / "jarvis.db")
    gmail = FakeGmail()
    told: list[str] = []
    results: dict[int, ToolResult] = {}
    approved: set[str] = set()
    retry: list[tuple[int, str, dict]] = []
    number = 0
    for day in range(DAYS):
        for _ in range(PER_DAY[day]):
            args = {"to": "dana@example.com", "subject": f"Report {number}"}
            key = action_key("job", f"job-{number}", "google__gmail_send", args)

            async def run(args=args):
                return await gmail.send(args)

            action = PendingAction(prompt=f"Send {args['subject']}?", run=run, from_tool=False,
                                   source="job", job_id=f"job-{number}", tool="google__gmail_send")
            jarvis.inbox.add(action)
            if number in EXPIRE:
                action.created -= action.expires_in + 1
                jarvis.inbox.expire_due()
                number += 1
                continue
            taken = jarvis.inbox.take(action.id, "yes", "window")
            assert taken is action
            approved.add(args["subject"])
            gmail.crash_next = number in CRASH
            gmail.down = number in OUTAGE
            result = await jarvis.actions.run_once(key, "google__gmail_send", args, taken.run, gmail.check,
                                                   origin="job", job_id=f"job-{number}")
            gmail.down = False
            if result.is_error:
                retry.append((number, key, args))
            results[number] = result
            number += 1
        if day in RESTART_AFTER_DAY:
            jarvis.restart()
            for item in list(retry):
                n, key, args = item
                result = await jarvis.actions.run_once(key, "google__gmail_send", args,
                                                       lambda args=args: gmail.send(args), gmail.check,
                                                       origin="job", job_id=f"job-{n}")
                results[n] = result
                if result.is_error:
                    told.append(f"Report {n}: {result.content}")
                retry.remove(item)
    jarvis.restart()

    should_succeed = [n for n in results if n not in OUTAGE]
    done = [n for n in should_succeed if results[n].receipt and not results[n].is_error]
    assert len(done) / len(should_succeed) >= 0.95

    subjects = [mail["subject"] for mail in gmail.sent]
    assert set(subjects) <= approved, "an email went out without a yes"
    assert len(subjects) == len(set(subjects)), "an email went out twice"

    rows = dict(jarvis.db.execute("SELECT job_id, state FROM actions").fetchall())
    for n in results:
        state = rows[f"job-{n}"]
        assert state == "done" or (state == "unknown" and any(f"Report {n}:" in line for line in told))
    assert "running" not in rows.values()
    assert not jarvis.db.execute("SELECT 1 FROM approvals WHERE state='open'").fetchone()
    expired = jarvis.db.execute("SELECT COUNT(*) FROM approvals WHERE state='expired'").fetchone()[0]
    assert expired == len(EXPIRE)
    assert "Report 15" not in subjects
    jarvis.db.close()
