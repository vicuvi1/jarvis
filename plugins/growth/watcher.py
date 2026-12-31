"""A local check of the existing mistakes ledger, with no duplicate of the user's words."""
import json
import secrets
import threading
import time
from pathlib import Path

from core import build, mistakes
from core.settings import Settings
from plugins.growth import (
    catalog,
    center,
    compare,
    handoff,
    ideas,
    issues,
    learn,
    ledger,
    manifest,
    matrix,
    models,
    modes,
    night,
    purse,
    ranking,
    report,
    reviewer,
    reviews,
    screens,
    source_watch,
    voice_health,
)

INTERVAL = 60
METRIC = report.METRIC
TRY_AGAIN_SECS = 30 * 86400  # a voice change that made replies slower isn't offered again before this
PAUSED = {"private": True}


class Watcher:
    def __init__(self, ctx):
        self.ctx = ctx
        self.lock = threading.RLock()
        self.checked = None
        self.closed = False
        self.started = time.time()
        self.owner = secrets.token_hex(8)  # this window, for the review's lease
        self.clock = time.time
        self.busy = lambda manual=False: ""  # the plugin says what Jarvis is busy with (plugin.py busy_with)
        self.wake = lambda: None  # the plugin starts a review at once after "Run now"
        self.pc_facts = lambda now: {}  # the plugin says how the PC is, for the schedule (plugin.py pc_facts)
        self.last_scope = None
        self.source = source_watch.SourceWatch()
        self.heartbeat = None  # when the minute timer last came by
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
        reviews.create(ctx.store)
        reviewer.create(ctx.store)
        center.create(ctx.store)
        source_watch.create(ctx.store)
        center.start(ctx.store, time.time())
        purse.after_restart(ctx.main_db, ctx.store)
        ledger.cut_off(ctx.store, self.started)
        self.night = night.NightShift(ctx, self)

    def enabled(self):
        return bool(self.ctx.store.execute("SELECT enabled FROM controls").fetchone()[0])

    def settings(self):
        return Settings(self.ctx.main_db).all()

    def apply_mode(self, name, now):
        """The owner chose a mode: Off switches Growth off, any other switches it on with its reviews."""
        self.ctx.store.execute("UPDATE controls SET enabled=?", (int(name != "off"),))
        self.checked = None
        if name != "off" and not reviews.state(self.ctx.store)["auto"]:
            reviews.set_auto(self.ctx.store, True, now)

    def halted(self, revision=None) -> bool:
        """Asked between two steps of unattended work: closing, private chat, Growth off, Stop, or the
        owner's decisions changed since the work was planned."""
        return self.closed or self.ctx.is_private() or not self.enabled() or bool(modes.may_go(self.ctx.store, revision))

    def look_at_source(self):
        """The minute timer's look at the source Jarvis runs from (source_watch.py). The files are read
        without the lock, so the room stays live; only this moves what counts as "changed since"."""
        with self.lock:
            self.heartbeat = self.clock()
            if self.halted():
                return
            found = self.source_root()
        self.source.observe(self.ctx.store, self.clock(), found["root"] if found else None, stop=lambda: self.closed)

    def new_evidence(self) -> bool:
        """Is there a finding that no review with a model has looked at yet? Observed, never assumed."""
        newest = self.ctx.store.execute("SELECT MAX(found) FROM findings").fetchone()[0]
        asked = self.ctx.store.execute("SELECT MAX(at) FROM reviewer_runs").fetchone()[0]
        return bool(newest and newest > (asked or 0))

    def active_today(self, now) -> int:
        """Milliseconds Growth really worked today, from its receipts."""
        since, _ = ledger.period(now, "today")
        return self.ctx.store.execute("SELECT COALESCE(SUM(active_ms), 0) FROM runs WHERE requested >= ?", (since,)).fetchone()[0]

    def check_voice(self):
        """Only an approved voice trial can be reverted, and only while idle."""
        with self.lock:
            if self.halted() or self.not_now():
                return False
            db, now = self.ctx.main_db, self.clock()
            prefs = Settings(db)
            trial = prefs.get(voice_health.TRIAL)
            store = self.ctx.store
            watching = trial and trial["status"] == "watching"
            if not watching and not reviews.state(store)["auto"]:
                return False
            started = time.monotonic()
            rows = voice_health.recent(db, now)
            if not watching:
                # One local receipt per day at most, and only with new evidence.
                last = store.execute("SELECT MAX(requested) FROM runs WHERE kind='voice check'").fetchone()[0]
                if not rows or (last and (now - last < voice_health.DAY or rows[0]["ts"] <= last)):
                    return False
                # What was already told isn't told again: only the replies since then count.
                report = voice_health.diagnose([row for row in rows if not last or row["ts"] > last])
                if report["findings"] and not self.halted() and not self.not_now():
                    self.voice_receipt("voice check", report["findings"][0], report, now, started)
                return False
            result = voice_health.evaluate(trial, rows, now)
            rule_id = trial.get("rule", voice_health.SPEED)
            key = voice_health.KEYS.get(rule_id)
            rule = next((r for r in learn.learned_rules(prefs) if r["id"] == rule_id), None)
            if not key or not rule or prefs.get(key) != rule["value"]:
                result["status"] = "Stopped after a manual change"
            if result == trial or self.halted() or self.not_now():
                return False
            if result["status"] == "rolled back":
                learn.undo_rule(prefs, rule["id"])
                store.execute("INSERT OR REPLACE INTO ideas VALUES (?, ?)", (f"learn:{rule_id}", now + TRY_AGAIN_SECS))
            prefs.set(voice_health.TRIAL, result)
            if result["status"] != "watching":
                summary = ("First clause trial" if rule_id == voice_health.CLAUSE else "Edge speed trial") + " · " + result["status"]
                self.voice_receipt("voice trial", summary, {key: result[key] for key in ("n", "before", "after")}, now, started)
            return key if result["status"] == "rolled back" else False

    def voice_receipt(self, kind, summary, evidence, now, started):
        store = self.ctx.store
        run = ledger.open_run(store, now, kind, "voice", build.build_id())
        ledger.append(store, run, "claimed", now)
        ledger.append(store, run, "inspecting", now)
        elapsed = round((time.monotonic() - started) * 1000)
        ledger.append(store, run, "done", now + elapsed / 1000, evidence | {"why": summary, "tell": summary},
                      add={"active_ms": elapsed})

    def more(self):
        """The minute timer's last step (center.py): queue what is due, take one job, do it without the lock
        (it may read GitHub), then write down how it ended."""
        with self.lock:
            if self.halted():
                return []
            taken = center.plan(self, self.clock())
        did = []
        for claimed in taken:
            began = time.monotonic()
            outcome, result = center.carry_out(self, claimed)
            with self.lock:
                center.finished(self, claimed, self.clock(), outcome, round((time.monotonic() - began) * 1000), result)
            did.append(claimed["job"]["type"])
        return did

    def check(self):
        with self.lock:
            if self.closed or self.ctx.is_private() or not self.enabled():
                return
            now = time.time()
            mistakes.collect(self.ctx.main_db, now)
            self.same_metric(now)
            issues.tidy(self.ctx.main_db, self.ctx.store, now)
            self.checked = now

    def source_root(self):
        """The source a review reads: the folder the owner chose, or the checkout Jarvis runs from; checked
        each time (manifest.checkout). None in an installed app without a chosen folder."""
        chosen = reviews.state(self.ctx.store)["source"] or manifest.RUNNING_FROM
        return manifest.checkout(chosen, build.build_id()) if chosen else None

    def not_now(self, manual=False, scan=None):
        """Why no review may read, go on or keep its result at this moment: (the room's words, why), or None.
        Private chat, Growth off and Stop always count; the owner's own "Run now" doesn't wait for the
        quiet hours or the PC, only for speech and calls."""
        if self.closed:
            return "", "Jarvis is closing."
        if self.ctx.is_private():
            return "Paused in Private", "Private chat is on."
        if not self.enabled():
            return "", "Growth is off."
        if scan and reviews.state(self.ctx.store)["stopped"] == scan:
            return "", reviews.STOPPED
        if modes.may_go(self.ctx.store):  # the owner's Stop: nothing starts or goes on until Go on
            return "Stopped by you", modes.may_go(self.ctx.store)
        paused = self.ctx.store.execute("SELECT paused, paused_until FROM planner").fetchone()
        if not manual and paused[0] and (paused[1] is None or self.clock() < paused[1]):
            return "Paused by you", "You paused Growth."
        reason = self.busy(manual)
        return (reviews.waiting_words(reason), f"Not now: {reason}.") if reason else None

    def review(self):
        """One step of the review queue, from the minute timer (reviews.py): at most one review, and only
        when one is due and nothing comes first. The sources work outside the lock, so the room stays live."""
        store, now, build_id = self.ctx.store, self.clock(), build.build_id()
        with self.lock:
            if self.closed:
                return
            at = reviews.tidy(store, now, self.owner)
            ledger.cut_off(store, now, self.started)  # after tidy: it writes a sign of life into the runs it ends
            want = reviews.wanted(at, now, build_id)
            if not want:
                return
            kind, area = want
            if kind == "idle":
                area = self.idle_area(now)
            manual = kind == "now"
            wanted_at = reviews.state(store)["wanted_at"] or now
            held = self.not_now(manual)
            if held:
                reviews.change(store, waiting=held[0], why=held[1], wanted_at=wanted_at)
                return
            if not reviews.claim(store, self.owner, now):
                return
            source, packed = self.source_root(), manifest.packed()
            problem = manifest.usable(packed, build_id)
            root = source["root"] if source else None
            identity = f"{build_id}|{manifest.revision(root) if root else ''}|{(packed or {}).get('digest', '')}"
            seen_source = source_watch.state(store)["observed"] if root else ""
            scan = reviews.begin(store, now, kind, area, build_id, identity)
            run_id = ledger.open_run(store, now, "review", area, build_id, scan, requested=wanted_at)
            store.execute("UPDATE review_runs SET run_id=? WHERE scan=?", (run_id, scan))
            ledger.append(store, run_id, "claimed", now, {"why": kind, "blocked_by": reviews.state(store)["why"]},
                          add={"queued_ms": round(max(0, now - wanted_at) * 1000)})
            ledger.append(store, run_id, "inspecting", now, {"source_folder": bool(root), "build_evidence": not problem})
            began = time.monotonic()

            def note(what, payload, add=None):
                ledger.append(store, run_id, what, self.clock(), payload, add=add, elapsed_ms=round((time.monotonic() - began) * 1000))

            settings = Settings(self.ctx.main_db).all()
            scope = {"root": root, "build": build_id, "area": area, "cache": reviews.Cache(store), "kind": kind,
                     # For the reviewer that asks a model (reviewer.py): it only gets through permit
                     "store": store, "db": self.ctx.main_db, "settings": settings, "now": self.clock,
                     "hidden": lambda key: ideas.is_hidden(store, key, self.clock()),
                     "permit": lambda job, image=False: self.permit(job, image=image),
                     "stop": lambda: bool(self.not_now(manual, scan)), "deadline": time.monotonic() + reviews.SOURCE_SECS,
                     "note": note, "run_id": run_id,
                     "walk": lambda area: self.walk_screens(root, area, build_id, seen_source, manual, scan)}
            self.last_scope = scope
        active = lambda: {"active_ms": round((time.monotonic() - began) * 1000)}
        try:
            result = reviews.work(scope, [*reviews.sources(), ("ai", reviewer.review)])
        except Exception as error:  # noqa: BLE001 - the bookkeeping must end, whatever broke
            why = f"The review failed ({type(error).__name__})."
            reviews.cut(store, scan, self.clock(), why, "", build_id, again=False)
            ledger.append(store, run_id, "failed", self.clock(), {"why": why}, add=active())
            return
        with self.lock:
            held = self.not_now(manual, scan)  # asked again before anything is kept
            if held:
                reviews.cut(store, scan, self.clock(), held[1], held[0], build_id, again=self.enabled() and not modes.may_go(store))
                ledger.append(store, run_id, "cancelled" if held[1] == reviews.STOPPED else "deferred", self.clock(),
                              {"why": held[1]}, add=active())
                return
            built = None if root or problem else packed["findings"]
            before = self.rules_open()
            counts = reviews.keep(store, scan, self.clock(), area, result, built)
            for fingerprint in before.keys() - self.rules_open().keys():  # gone after a review that looked again
                matrix.rule_event(store, self.clock(), before[fingerprint], "fixed", fingerprint)
            matrix.record(store, self.clock(), build_id, result["checked"], [one for _, good in result["by"] for one in good])
            outcome = reviews.finish(store, scan, self.clock(), kind, area, build_id, result, counts)
            if area == "all" and outcome == "done":  # the source as it was when this review began is reviewed
                source_watch.reviewed(store, self.clock(), seen_source)
            elif kind == "changed":  # it could not look at everything: the change waits again, it is not forgotten
                source_watch.again(store, self.clock())
            ledger.close(store, _local(store, self.clock(), run_id), self.clock(), "settled", cash=0, charge_source="no model")
            ledger.append(store, run_id, outcome if outcome == "incomplete" or counts[1] else "no_change", self.clock(),
                          {"found": counts[0], "new": counts[1], "why": reviews.coverage_words(reviews.last_run(store))}, add=active())

    def walk_screens(self, root, area, build_id, source, manual, scan) -> dict:
        """The screens of an area, walked in a browser process of its own (screens.py). The same source is
        walked once per area: after that the result is reused until a file changes or the owner asks for a
        recheck."""
        cache, key = reviews.Cache(self.ctx.store), f"screens:{area}"
        kept = cache.get(key)
        if kept and source and kept.get("source") == source and reviews.state(self.ctx.store)["asked"] != 2:
            return kept["result"] | {"checked": [dict(one, reused=True, state="reused") for one in kept["result"]["checked"]]}
        result = screens.walk(root, area, build_id, stop=lambda: bool(self.not_now(manual, scan)))
        if result["state"] == "walked" and source:
            cache[key] = {"source": source, "result": result}
        return result

    def idle_area(self, now) -> str:
        """What an idle review looks at: the areas in turn, and every second time the challenge that waited
        longest for its weight (matrix.py), so an important area with a long gap doesn't wait for its turn."""
        turn = reviews.state(self.ctx.store)["area"]
        due = matrix.next_due(self.ctx.store, now) if turn % 2 else None
        if due:
            matrix.asked(self.ctx.store, now, due["name"])
            return due["area"]
        return reviews.AREAS[(turn // 2) % len(reviews.AREAS)]

    def rules_open(self) -> dict:
        """fingerprint → rule of every finding that is kept now."""
        return {key: json.loads(body).get("rule", "") for key, body in self.ctx.store.execute("SELECT fingerprint, body FROM findings")}

    def beat(self):
        """A sign of life for the review that is running, from the minute timer."""
        at = reviews.state(self.ctx.store)
        if at["stage"] != "idle" and at["lease"] == self.owner:
            ledger.beat(self.ctx.store, (reviews.last_run(self.ctx.store, ended=False) or {}).get("run_id") or "", self.clock())

    def review_status(self, now, private=False):
        store = self.ctx.store
        shown = reviews.findings(store, lambda key: ideas.is_hidden(store, key, now))
        return reviews.status(reviews.state(store), reviews.last_run(store), shown, private)

    def review_progress(self):
        """Read only the current queue and its source events. Polling must not count as viewing a suggestion."""
        store = self.ctx.store
        at = reviews.state(store)
        row = store.execute("SELECT run_id, started, outcome FROM review_runs WHERE scan=?", (at["scan"],)).fetchone()
        sources = {}
        if row and row[0]:
            for kind, payload in store.execute(
                    "SELECT kind, payload FROM run_events WHERE run_id=? AND kind IN ('source_started','source_finished') "
                    "ORDER BY seq", (row[0],)):
                event = json.loads(payload)
                sources[event["source"]] = "running" if kind == "source_started" else event.get("result", "finished")
        return {"stage": at["stage"], "queued": bool(at["asked"]), "why": at["why"] or at["waiting"],
                "run_id": row[0] if row else "", "outcome": row[2] if row else "", "sources": sources,
                "elapsed": int(max(0, self.clock() - row[1])) if row and at["stage"] == "running" else None}

    def review_room(self, now):
        """The room's "review" part. Times are the review's own, never the moment the page was opened."""
        store, at, build_id = self.ctx.store, reviews.state(self.ctx.store), build.build_id()
        shown = reviews.findings(store, lambda key: ideas.is_hidden(store, key, now))
        last, packed = reviews.last_run(store), manifest.packed()
        source = self.source_root()
        root = source["root"] if source else None
        identity = f"{build_id}|{manifest.revision(root) if root else ''}|{(packed or {}).get('digest', '')}"
        runs = store.execute("SELECT kind, area, build, started, ended, outcome, why, found, new FROM review_runs "
                             "ORDER BY started DESC LIMIT 8").fetchall()
        return {  # a design idea is an opinion: it never counts as an issue in the status line
            "progress": self.review_progress(),
            "auto": bool(at["auto"]), "status": reviews.status(at, last, [one for one in shown if one["confidence"] != "opinion"]), "why": at["why"], "stage": at["stage"],
            "due": at["due"], "done": at["done"], "retry": at["retry"],
            "coverage": manifest.coverage(source, manifest.usable(packed, build_id)),
            "source": Path(at["source"]).name if at["source"] else "", "findings": shown,
            "last": last and {key: last[key] for key in ("kind", "area", "build", "started", "ended", "found", "new",
                                                         "rejected", "checked", "evidence", "outcome", "coverage", "complete", "run_id")},
            "covered": reviews.coverage_words(last),
            "would": [one | {"reused": bool(last and last["input"] == identity and one["reused"] is not None)}
                      for one in (last["checked"] if last else [])],
            "runs": [dict(zip(("kind", "area", "build", "started", "ended", "outcome", "why", "found", "new"), run,
                              strict=True)) for run in runs]}

    def review_action(self, action, value, now):
        store = self.ctx.store
        if action == "review_auto":
            if type(value) is not bool:
                raise ValueError("Choose on or off.")
            reviews.set_auto(store, value, now)
        if action == "review_now" and self.enabled():
            asked = 2 if isinstance(value, dict) and value.get("recheck") else 1
            reviews.change(store, asked=asked, waiting="", why="", wanted_at=now)
            self.wake()
        if action == "review_stop":
            at = reviews.state(store)
            if at["stage"] != "idle":
                reviews.change(store, asked=0, stopped=at["scan"], wanted_at=None)
            elif at["asked"]:
                reviews.change(store, asked=0, waiting="", why="", wanted_at=None)
        if action == "review_source":
            if value and not manifest.checkout(str(value), build.build_id())["root"]:
                raise ValueError(manifest.checkout(str(value), build.build_id())["why"])
            reviews.change(store, source=str(Path(str(value)).resolve()) if value else "")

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

    def permit(self, job, quoted=None, image=False):
        """The one door a paid Growth job goes through: Growth on, nothing paused, the owner's choice
        as it is now, and the money held first. Raises purse.Refused."""
        with self.lock:
            paused = "Private chat is on." if self.ctx.is_private() else getattr(self.ctx, "pause_reason", lambda: "")()
            return models.permit(self.ctx.main_db, self.ctx.store, Settings(self.ctx.main_db).all(), time.time(),
                                 job, quoted, enabled=not self.closed and self.enabled(), paused=paused, image=image)

    def page(self, action, value=None):
        """Serialize the desktop and the minute timer. Never retain a snapshot after deletion."""
        if action.startswith("night"):  # it asks services on the network: never while others wait for the lock
            return PAUSED if self.closed or self.ctx.is_private() else self.night.page(action, value) | {"enabled": self.enabled()}
        with self.lock:
            if self.closed or self.ctx.is_private():
                return PAUSED
            store, db = self.ctx.store, self.ctx.main_db
            if action == "toggle":
                if type(value) is not bool:
                    raise ValueError("Choose on or off.")
                store.execute("UPDATE controls SET enabled=?", (int(value),))
                self.checked = None
            if action == "review_progress":
                return self.review_progress() if self.enabled() else {"enabled": False}
            if action in center.ACTIONS:
                return center.act(self, action, value, self.clock())
            if action.startswith("review_"):
                self.review_action(action, value, self.clock())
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
            preview = None
            if action == "scope_preview":  # what a scope would let out, before it is switched on
                if not isinstance(value, dict) or value.get("name") not in reviewer.SCOPES or value.get("job") not in models.REVIEW_JOBS:
                    raise ValueError("Choose what to look at.")
                preview = reviewer.sample(store, settings, value["job"], value["name"])
            if action == "scope":
                reviewer.set_scope(store, settings, now, value)
            if action == "local_only":
                reviewer.local_only(store, now)
            if action == "same_reviewer":
                models.same_reviewer(store, now)
            if action == "catalog_refresh":  # the service's public list of models, only for this click
                entry = next((one for one in settings.get("providers", []) if one["id"] == value), None)
                if not entry:
                    raise ValueError("That service is no longer saved.")
                catalog.refresh(store, entry["base_url"], now)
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
                if not any(one["key"] == value for one in ranked) and not store.execute(
                        "SELECT 1 FROM findings WHERE fingerprint=?", (value,)).fetchone():
                    raise ValueError("This idea is no longer available.")
                until = now + report.WEEK if action == "later" else None
                store.execute("INSERT OR REPLACE INTO ideas VALUES (?, ?)", (value, until))
                if action == "never" and self.rules_open().get(value):
                    matrix.rule_event(store, now, self.rules_open()[value], "dismissed", value)
                ranked = [one for one in ranked if one["key"] != value]
            if action == "restore":  # Undo of a Later or Never: the card is back
                store.execute("DELETE FROM ideas WHERE key=?", (str(value),))
                ranked = ideas.ranked(db, store, end, duplicates, now, before)
            review = self.review_room(self.clock())
            made = ranking.cards(review["findings"], ranked)
            for card in made:  # a rule the owner keeps saying Never to comes after the others, and says so
                if card["type"] == "finding":
                    card["penalty"] = matrix.rank_penalty(store, card["rule"])
                    card["noisy"] = matrix.rule_score(store, card["rule"])["why"] if card["penalty"] else ""
            first, rest, opinions = ranking.top(made)
            for card in first:
                if card["type"] == "finding":
                    matrix.rule_event(store, now, card["rule"], "shown", card["key"])
            brief = None
            if action == "handoff":  # Copy for Fable: the text only; the page shows it before it is copied
                wanted = value if isinstance(value, list) else [value]
                chosen = [card for key in wanted[:3] for card in made if card["key"] == key and card["type"] == "finding"]
                if not chosen:
                    raise ValueError("This suggestion is no longer in the list.")
                brief = handoff.brief(chosen, build.build_id())
                for card in chosen:
                    matrix.rule_event(store, now, card["rule"], "adopted", card["fingerprint"])
            return PAUSED if self.ctx.is_private() else {
                "enabled": True, "checked": self.checked, "ideas": ranked, "week": week,
                "previous": previous, "exam": report.exam(), "budget": purse.balance(db, store, now),
                "models": models.matrix(store, settings, now), "unsettled": purse.open_holds(store),
                "tried": tried, "review": review,
                "top": [card["key"] for card in first], "rest": [card["key"] for card in rest],
                "opinions": [card["key"] for card in opinions],
                "cards": {card["key"]: card for card in made if card["type"] == "finding"},
                "places": {card["key"]: card["places"] for card in made}, "handoff": brief, "build": build.build_id(),
                "reviewers": {
                    "allowed": reviewer.allowed(store), "preview": preview,
                    "scopes": [{"name": name, "title": title, "words": words} for name, (title, words) in reviewer.SCOPES.items()],
                    "services": [{"id": one["id"], "name": one["name"], "model": one["model"],
                                  "fetched": catalog.listed(store, one["base_url"])[0]} for one in settings.get("providers", [])],
                    "runs": [dict(zip(("at", "job", "model", "outcome", "why"), row, strict=True)) for row in store.execute(
                        "SELECT at, job, model, outcome, why FROM reviewer_runs ORDER BY at DESC LIMIT 6")]},
                "compare": compare.tracked(db, store, lambda key: ideas.is_hidden(store, key, now)),
                "feedback": {"on": issues.collecting(store),
                             "tags": store.execute("SELECT COUNT(*) FROM feedback").fetchone()[0]}}


def _local(store, now, run_id):
    """The local checks as one receipt line: no model, no price."""
    made = ledger.attempt(store, now, run_id, "local checks", "This PC", "", "local-rules", quota="none", price="no-model")
    ledger.sent(store, made, now)
    return made
