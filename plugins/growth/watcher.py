"""A local check of the existing mistakes ledger, with no duplicate of the user's words."""
import threading
import time

from core import mistakes
from core.settings import Settings
from plugins.growth import compare, ideas, issues, models, purse, report

INTERVAL = 60
METRIC = report.METRIC
PAUSED = {"private": True}


class Watcher:
    def __init__(self, ctx):
        self.ctx = ctx
        self.lock = threading.RLock()
        self.checked = None
        self.closed = False
        ctx.store.executescript("""
            CREATE TABLE IF NOT EXISTS controls (
                id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER, daily INTEGER, monthly INTEGER);
            INSERT OR IGNORE INTO controls VALUES (1, 1, 100, 1000);
            CREATE TABLE IF NOT EXISTS ideas (key TEXT PRIMARY KEY, until REAL);
            CREATE TABLE IF NOT EXISTS metric (
                id INTEGER PRIMARY KEY CHECK(id=1), version INTEGER, since REAL);
            INSERT OR IGNORE INTO metric VALUES (1, 1, NULL);
        """)
        models.create(ctx.store)
        issues.create(ctx.store)
        compare.create(ctx.store)
        purse.after_restart(ctx.main_db, ctx.store)

    def enabled(self):
        return bool(self.ctx.store.execute("SELECT enabled FROM controls").fetchone()[0])

    def check(self):
        with self.lock:
            if self.closed or self.ctx.is_private() or not self.enabled():
                return
            now = time.time()
            mistakes.collect(self.ctx.main_db, now)
            self.same_metric(now)
            issues.tidy(self.ctx.main_db, self.ctx.store, now)
            self.checked = now

    def phone_feedback(self, event):
        """Bus topic "phone_feedback", from the phone app plugin: an answer was completed on a phone,
        or its user tagged one (issues.take). Nothing is taken while Growth is off or private chat is
        on; forgetting a phone always works."""
        with self.lock:
            if event.get("do") != "forget" and (self.closed or self.ctx.is_private() or not self.enabled()):
                event["ok"], event["error"] = False, "Private chat is on." if self.ctx.is_private() else issues.OFF
                return
            issues.take(self.ctx.main_db, self.ctx.store, event, time.time())

    def same_metric(self, now):
        """Once per change of what "Slow" means: the last two weeks, the ones the room shows, are
        checked again by the new rule, so this week and the one before are counted alike. The
        version is written last: closing Jarvis in the middle only runs it again."""
        store = self.ctx.store
        if store.execute("SELECT version FROM metric").fetchone()[0] < METRIC:
            mistakes.recheck_slow(self.ctx.main_db, now)
            store.execute("UPDATE metric SET version=?, since=?", (METRIC, now - mistakes.RECHECK_SECS))

    def permit(self, job, quoted=None):
        """The one door a paid Growth job goes through: Growth on, nothing paused, the owner's choice
        as it is now, and the money held first. Raises purse.Refused."""
        with self.lock:
            paused = "Private chat is on." if self.ctx.is_private() else getattr(self.ctx, "pause_reason", lambda: "")()
            return models.permit(self.ctx.main_db, self.ctx.store, Settings(self.ctx.main_db).all(), time.time(),
                                 job, quoted, enabled=not self.closed and self.enabled(), paused=paused)

    def page(self, action, value=None):
        """Serialize the desktop and the minute timer. Never retain a snapshot after deletion."""
        with self.lock:
            if self.closed or self.ctx.is_private():
                return PAUSED
            store, db = self.ctx.store, self.ctx.main_db
            if action == "toggle":
                if type(value) is not bool:
                    raise ValueError("Choose on or off.")
                store.execute("UPDATE controls SET enabled=?", (int(value),))
                self.checked = None
            if not self.enabled():
                return {"enabled": False}
            now = time.time()
            if action == "limits":
                if not isinstance(value, dict):
                    raise ValueError("Enter both spending limits.")
                store.execute("UPDATE controls SET daily=?, monthly=?",
                              (purse.cents(value.get("daily")), purse.cents(value.get("monthly"))))
            if action == "feedback":
                if type(value) is not bool:
                    raise ValueError("Choose on or off.")
                store.execute("UPDATE collecting SET phone=?", (int(value),))
                if not value:
                    issues.forget_device(store, None)  # switching it off also forgets what was collected
            if action == "untrack":
                store.execute("DELETE FROM changes WHERE key=?", (value,))
            if action == "add":
                if not isinstance(value, str) or not 1 <= len(value.strip()) <= 300:
                    raise ValueError("Write an idea of up to 300 characters.")
                mistakes.add_idea(db, "", value.strip())
            settings = Settings(db).all()
            tried = None
            if action == "model":
                models.decide(store, settings, now, value)
            if action == "try":
                tried = models.try_out(store, settings, now, value)
            settled = action != "resolve" or (isinstance(value, dict) and purse.resolve(
                db, store, now, value.get("id"), value.get("dollars")))
            if not settled:
                raise ValueError("That job is already settled.")
            if not self.checked or now - self.checked >= INTERVAL:
                self.check()
            if self.ctx.is_private():
                return PAUSED
            end = self.checked - mistakes.SETTLED_SECS
            week, duplicates = report.week(db, end)
            previous, before = report.week(db, end - report.WEEK)
            ranked = ideas.ranked(db, store, end, duplicates, now, before)
            if action == "track":
                group = isinstance(value, dict) and next(
                    (one for one in ranked if one["key"] == value.get("key") and one["code"] != "idea"), None)
                if not group:
                    raise ValueError("This issue is no longer in the list.")
                compare.track(db, store, group, value, now)
            for group in ranked:
                if group["code"] != "idea":
                    group["builds"] = compare.builds(db, store, group["source"])[:8]
            if action in ("later", "never"):
                if not any(one["key"] == value for one in ranked):
                    raise ValueError("This idea is no longer available.")
                until = now + report.WEEK if action == "later" else None
                store.execute("INSERT OR REPLACE INTO ideas VALUES (?, ?)", (value, until))
                ranked = [one for one in ranked if one["key"] != value]
            return PAUSED if self.ctx.is_private() else {
                "enabled": True, "checked": self.checked, "ideas": ranked, "week": week,
                "previous": previous, "exam": report.exam(), "budget": purse.balance(db, store, now),
                "models": models.matrix(store, settings, now), "unsettled": purse.open_holds(store),
                "tried": tried, "compare": compare.tracked(db, store, lambda key: ideas.is_hidden(store, key, now)),
                "feedback": {"on": issues.collecting(store),
                             "tags": store.execute("SELECT COUNT(*) FROM feedback").fetchone()[0]}}
