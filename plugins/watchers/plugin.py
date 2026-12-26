"""Watchers: Jarvis speaks up on its own about meetings, new important email and rain.

Once a minute the plugin looks at what other plugins' tools return (calendar, Gmail search,
weather forecast) and announces only what is new, without Claude. Every few hours the check-in
(checkin.py) also looks at unanswered email and promises that are due, with one or two small
Claude calls, and only when there is something new. Nothing is said during
the quiet hours or while "do not disturb" is on. New email and meetings that started then
are kept and told later (the catch-up): when the user is back at the PC after the quiet
time, when they ask "what did I miss?", or in the morning briefing. Rain warnings are dropped.

Travel and deliveries (off by default) look at the same new emails: when the sender's domain
is a known carrier, airline, railway or booking site AND the subject names a clear status
("out for delivery", "check-in is open"), Jarvis says that instead of "new email from".
Only the sender's company name and a place name from the subject are spoken; nothing in the
email is followed.

What it sees is also sent on bus topic "event" for protocols (setting "events"): each new email
(sender, domain, subject, preview), meetings in the next two hours (minutes left, once a minute)
and rain. Emails already seen are kept in SQLite, so a restart never sends one twice.
"""
import asyncio
import re
import time
from datetime import datetime, timedelta

from core import llm
from core.alerts import Alert
from core.idle import seconds_since_input
from core.loops import keep_running, spawn
from core.numbers import spoken_number
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult
from core.settings import env_var
from plugins.watchers.checkin import MODEL, CheckIn

CHECK_EVERY_SECS = 60
FETCH_EVERY_CHECKS = 5
WEATHER_EVERY_CHECKS = 30
RAIN_WITHIN_HOURS = 3
RAIN_WARNING_EVERY_SECS = 6 * 3600
EVENT_LINE = re.compile(r"^\s*(\d\d:\d\d): (.+?)(?: \[id [^\]]+\])?$", re.MULTILINE)
EMAIL_BLOCK = re.compile(r"\[id ([^\]]+)\]\nFrom: (.*)\nSubject: (.*)")
EMAIL_PREVIEW = re.compile(r"\[id ([^\]]+)\][\s\S]*?\nPreview: (.*)")
RAIN_HOUR = re.compile(r"(\d\d):00 (\d+)%")
RAIN_LINE = "Chance of rain in the next hours:"
UNITS = {"minute": 60, "hour": 3600}
MISSED_KEPT_SECS = 24 * 3600
MISSED_SHOWN = 5
ACTIVE_WITHIN_SECS = 60
PRESENT_CHECKS = 3
SEEN_KEPT = 500
EVENT_MINUTES_AHEAD = 120
NOTHING_SLIPPING = "I looked: nobody is waiting for you and no promise is due."
NOTHING_MISSED = "Nothing: no meetings or important email while I was quiet."
# A label of the sender's email domain ("dhl" in news@mail.dhl.com) -> (kind, name said aloud).
TRAVEL_SENDERS = {
    "dhl": ("parcel", "DHL"), "ups": ("parcel", "UPS"), "fedex": ("parcel", "FedEx"),
    "dpd": ("parcel", "DPD"), "gls": ("parcel", "GLS"), "gls-group": ("parcel", "GLS"),
    "hermes": ("parcel", "Hermes"), "evri": ("parcel", "Evri"),
    "royalmail": ("parcel", "Royal Mail"), "usps": ("parcel", "USPS"),
    "postnl": ("parcel", "PostNL"), "inpost": ("parcel", "InPost"),
    "fancourier": ("parcel", "FAN Courier"), "sameday": ("parcel", "Sameday"),
    "cargus": ("parcel", "Cargus"), "posta-romana": ("parcel", "Posta Romana"),
    "amazon": ("parcel", "Amazon"), "emag": ("parcel", "eMAG"),
    "aliexpress": ("parcel", "AliExpress"),
    "wizzair": ("flight", "Wizz Air"), "ryanair": ("flight", "Ryanair"),
    "tarom": ("flight", "TAROM"), "lufthansa": ("flight", "Lufthansa"), "klm": ("flight", "KLM"),
    "airfrance": ("flight", "Air France"), "ba": ("flight", "British Airways"),
    "easyjet": ("flight", "easyJet"), "thy": ("flight", "Turkish Airlines"),
    "turkishairlines": ("flight", "Turkish Airlines"), "austrian": ("flight", "Austrian"),
    "swiss": ("flight", "Swiss"), "eurowings": ("flight", "Eurowings"),
    "cfrcalatori": ("train", "CFR"), "bahn": ("train", "Deutsche Bahn"),
    "sncf-connect": ("train", "SNCF"), "sncf": ("train", "SNCF"),
    "trenitalia": ("train", "Trenitalia"), "eurostar": ("train", "Eurostar"),
    "thetrainline": ("train", "Trainline"), "oebb": ("train", "OBB"),
    "booking": ("hotel", "Booking.com"), "airbnb": ("hotel", "Airbnb"),
    "hotels": ("hotel", "Hotels.com"), "expedia": ("hotel", "Expedia"),
    "agoda": ("hotel", "Agoda"),
}
# For each kind: (subject pattern, what Jarvis says). The first pattern that matches wins.
TRAVEL_NEWS = {
    "parcel": [
        (r"out for delivery|[îi]n curs de livrare|predat curierului|curierul este pe drum",
         "Your package from {name} is out for delivery."),
        (r"\b(?:arriving|arrives|delivery) today\b|livrare (?:azi|ast[ăa]zi)|ajunge (?:azi|ast[ăa]zi)",
         "Your package from {name} arrives today."),
        (r"^delivered\b|\b(?:has been|was|been) delivered\b|colet(?:ul)? (?:a fost )?livrat|comand[ăa] livrat[ăa]",
         "Your package from {name} was delivered."),
    ],
    "flight": [
        (r"\bcheck-?in\b.*\b(?:open|deschis)\b|\bcheck in now\b|time to check in",
         "Check-in is open for your flight{place}."),
        (r"\bboarding pass|bilet(?:ul)? de [îi]mbarcare|carte de [îi]mbarcare",
         "Your boarding pass for the flight{place} has arrived."),
        (r"\b(?:flight|zbor\w*)\b.*\b(?:delay|[îi]nt[âa]rzi)|\b(?:delay|[îi]nt[âa]rzi).*\b(?:flight|zbor\w*)\b",
         "Your flight{place} is delayed."),
        (r"\b(?:flight|zbor\w*)\b.*\b(?:cancell?ed|anulat)|\b(?:cancell?ed|anulat)\b.*\b(?:flight|zbor\w*)\b",
         "Your flight{place} was cancelled."),
        (r"\bgate change\b|schimbare poart[ăa]", "Your flight{place} has a gate change."),
    ],
    "train": [
        (r"\b(?:train|tren\w*)\b.*\b(?:delay|[îi]nt[âa]rzi)|\b(?:delay|[îi]nt[âa]rzi).*\b(?:train|tren\w*)\b",
         "Your train{place} is delayed."),
        (r"\b(?:train|tren\w*)\b.*\b(?:cancell?ed|anulat)|\b(?:cancell?ed|anulat)\b.*\b(?:train|tren\w*)\b",
         "Your train{place} was cancelled."),
        (r"\be-?tickets?\b|\byour tickets?\b|\b(?:booking|reservation) confirm|bilet(?:ul)? (?:de tren|cfr)",
         "Your train ticket{place} has arrived."),
    ],
    "hotel": [
        (r"\b(?:booking|reservation|rezervar\w*)\b.*\bconfirm|\bconfirm\w*\b.*\b(?:booking|reservation|rezervar\w*)\b",
         "Your booking with {name} is confirmed."),
    ],
}
TRAVEL_PLACE = re.compile(r"\bto ([A-Z][\w'-]{2,20}(?: [A-Z][\w'-]{2,20})?)")


def is_quiet(hour: int, quiet_from: int, quiet_until: int) -> bool:
    """True inside the quiet hours, which may pass midnight (22 to 7)."""
    if quiet_from <= quiet_until:
        return quiet_from <= hour < quiet_until
    return hour >= quiet_from or hour < quiet_until


def meetings_today(calendar_text: str, today: datetime) -> list[tuple[datetime, str]]:
    """(start, title) for every timed event in the google plugin's "HH:MM: Title" lines. Events
    under another day's heading (one that runs past midnight) are not today's."""
    found = []
    heading = re.search(rf"^{today:%Y-%m-%d}:$", calendar_text, re.MULTILINE)
    if heading:
        calendar_text = re.split(r"^\d{4}-\d\d-\d\d:$", calendar_text[heading.end():],
                                 maxsplit=1, flags=re.MULTILINE)[0]
    elif re.search(r"^\d{4}-\d\d-\d\d:$", calendar_text, re.MULTILINE):
        return []
    for start, title in EVENT_LINE.findall(calendar_text):
        hour, minute = map(int, start.split(":"))
        found.append((today.replace(hour=hour, minute=minute, second=0, microsecond=0), title))
    return found


def sentence(text: str) -> str:
    """Add a full stop unless the text (an email subject) already ends a sentence."""
    return text if text.endswith((".", "!", "?")) else f"{text}."


def sender_name(sender: str) -> str:
    """ "Ana Pop <ana@example.com>" -> "Ana Pop"."""
    return sender.split("<")[0].strip().strip('"') or sender.strip("<> ")


def emails(search_text: str) -> list[tuple[str, str, str]]:
    """(id, sender name, subject) for every email in the google plugin's search result."""
    return [(email_id, sender_name(sender), subject.strip())
            for email_id, sender, subject in EMAIL_BLOCK.findall(search_text)]


def domain_of(sender: str) -> str:
    """ "Ana <ana@mail.university.ro>" -> "mail.university.ro" (the address, not the name)."""
    address = re.search(r"<([^>]+)>", sender)
    return (address[1] if address else sender).rpartition("@")[2].strip(" >").lower()


def travel_news(sender: str, subject: str) -> str | None:
    """What to say about a booking or shipping email, or None. Both must match: the sender's
    domain is a known carrier, airline, railway or booking site (the address, not the display
    name, which anyone can fake) and the subject names a clear status."""
    domain = sender.rpartition("@")[2].strip("> ").lower()
    known = next((TRAVEL_SENDERS[label] for label in reversed(domain.split("."))
                  if label in TRAVEL_SENDERS), None)
    if not known:
        return None
    kind, name = known
    place = TRAVEL_PLACE.search(subject)
    for pattern, news in TRAVEL_NEWS[kind]:
        if re.search(pattern, subject, re.IGNORECASE):
            return news.format(name=name, place=f" to {place.group(1)}" if place else "")
    return None


def email_announcement(new: list[tuple[str, str, str]]) -> str:
    if len(new) == 1:
        return sentence(f"New email from {new[0][1]}: {new[0][2]}")
    senders = list(dict.fromkeys(sender for _, sender, _ in new))
    names = ", ".join(senders[:-1]) + f" and {senders[-1]}" if len(senders) > 1 else senders[0]
    return f"{len(new)} new emails, from {names}."


def rain_ahead(forecast_text: str, percent: int) -> str | None:
    """The first hour ("16:00") in the next RAIN_WITHIN_HOURS where rain is likely, if it is
    dry now. The weather plugin's rain line starts with the current hour."""
    line = next((row for row in forecast_text.splitlines() if row.startswith(RAIN_LINE)), "")
    hours = [(hour, int(chance)) for hour, chance in RAIN_HOUR.findall(line)]
    if not hours or hours[0][1] >= percent:
        return None
    for hour, chance in hours[1:RAIN_WITHIN_HOURS + 1]:
        if chance >= percent:
            return f"{hour}:00"
    return None


def catch_up_text(missed: list[str]) -> str:
    """One spoken line for what was kept during quiet time: the newest few, then a count."""
    more = len(missed) - MISSED_SHOWN
    tail = f" And {more} more before that." if more > 0 else ""
    return f"While I was quiet: {' '.join(missed[-MISSED_SHOWN:])}{tail}"


class WatchersPlugin(BasePlugin):
    """Checks once a minute and announces what is new, unless told not to disturb."""

    async def setup(self):
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS quiet (until REAL)")
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS missed (ts REAL, text TEXT)")
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS seen_emails (id TEXT PRIMARY KEY, "
                               "ts REAL)")
        self.present_checks = 0
        self.checks = 0
        self.meetings: list[tuple[datetime, str]] = []
        self.announced: set[tuple[datetime, str]] = set()
        self.previews: dict[str, str] = {}
        self.rain_warned_at = 0.0
        self.phone_battery_warned: dict[int, float] = {}
        self.client = llm.claude_client()
        self.checkin = CheckIn(self.ctx.store, lambda name, args: self.ctx.run_tool(name, args),
                               self.ask_haiku)
        self.looking = False
        if self.checkin.last() is None:  # not in the first minutes after it was installed
            self.checkin.started(time.time())
        self.task = asyncio.create_task(self.watch())

    async def teardown(self):
        self.task.cancel()
        await self.client.close()

    async def ask_haiku(self, system: str, text: str) -> str:
        style = str(self.ctx.settings.app_settings.get("plugin.personality.style") or "")
        if style == "friend":
            system = (
                f"{system}\nTone: speak like a warm, loyal close friend checking in naturally "
                "(brief, human, never stiff)."
            )
        reply = await llm.complete(
            [{"role": "user", "content": text}], system=system, model=MODEL, max_tokens=700,
            thinking={"type": "disabled"}, effort="low", client=self.client,
            log_usage=self.ctx.log_usage)
        return reply.text if reply.stop_reason == "end_turn" else ""

    def check_in_due(self, now: datetime) -> bool:
        """Every few hours when nothing keeps Jarvis quiet (at the PC, or away if Telegram check-ins
        are enabled)."""
        every = self.ctx.settings.get("checkin_hours") * 3600
        active = seconds_since_input() < ACTIVE_WITHIN_SECS
        can_reach = active or bool(self.ctx.settings.get("checkin_to_telegram"))
        return (self.ctx.settings.get("checkin") and now.timestamp() - self.checkin.last() >= every
                and not self.quiet_now(now) and can_reach
                and not self.ctx.pause_reason() and bool(env_var("ANTHROPIC_API_KEY")))

    async def check_in(self, now: datetime, asked: bool = False):
        """Look at what may be slipping and say it. asked: the user wants an answer either way."""
        if self.looking:
            return
        self.looking = True
        self.checkin.started(now.timestamp())
        try:
            said = await self.checkin.look(now, self.ctx.settings.get("checkin_drafts"))
        except llm.LLMError as error:
            self.ctx.log.warning(f"Check-in: {error.kind}")
            said = "I couldn't reach Claude to look." if asked else ""
        finally:
            self.looking = False
        if self.ctx.is_private():
            return
        if asked:
            await self.ctx.bus.publish("announce", said or NOTHING_SLIPPING)
        elif said:
            await self.say(now, said, later=said)
            if (self.ctx.settings.get("checkin_to_telegram")
                    and seconds_since_input() >= ACTIVE_WITHIN_SECS):
                await self.ctx.bus.publish("phone", said)

    async def check_phone_battery(self, now: datetime):
        """Warn at most once every 2 hours when a paired phone is <= threshold% and not charging."""
        if not self.ctx.settings.get("phone_battery_alert") or self.ctx.is_private():
            return
        if self.quiet_now(now) or self.ctx.pause_reason():
            return
        threshold = int(self.ctx.settings.get("phone_battery_percent") or 15)
        request: dict = {"action": "low_battery", "threshold": threshold, "alerts": []}
        await self.ctx.bus.publish("phone_state_request", request)
        now_ts = time.time()
        for phone in request.get("alerts") or []:
            dev_id = int(phone.get("device_id") or 0)
            if now_ts - self.phone_battery_warned.get(dev_id, 0.0) < 2 * 3600:
                continue
            self.phone_battery_warned[dev_id] = now_ts
            msg = (f"Heads up — {phone['name']} is down to {phone['battery']}% battery "
                   "and isn't charging.")
            await self.say(now, msg)
            if self.ctx.settings.get("checkin_to_telegram"):
                await self.ctx.bus.publish("phone", msg)

    async def watch(self):
        await keep_running("watchers", lambda: self.check(datetime.now()), CHECK_EVERY_SECS)

    async def check(self, now: datetime):
        """One round: fetch what is due for a refresh, then announce what is new."""
        setting = self.ctx.settings.get
        events = setting("events")
        fetch = self.checks % FETCH_EVERY_CHECKS == 0
        weather = self.checks % WEATHER_EVERY_CHECKS == 0
        self.checks += 1
        if (setting("meetings") or events) and fetch:
            await self.fetch_meetings(now)
        if events:
            await self.meeting_events(now)
        if setting("meetings"):
            for meeting in self.meetings_starting(now, setting("meeting_minutes")):
                minutes = max(1, round((meeting[0] - now).total_seconds() / 60))
                unit = "minute" if minutes == 1 else "minutes"
                await self.say(now, Alert(sentence(f"In {minutes} {unit}: {meeting[1]}"), "calendar"),
                               later=sentence(f"{meeting[1]}, at {meeting[0]:%H:%M}"))
        if (setting("email") or setting("travel") or events) and fetch:
            new = await self.new_emails(setting("email_query"))
            if events:
                await self.email_events(new, "is:important" in setting("email_query"))
            await self.announce_emails(now, new)
        if setting("rain") and weather and time.time() - self.rain_warned_at > RAIN_WARNING_EVERY_SECS:
            result = await self.ctx.run_tool("weather__forecast", {"background": True})
            hour = None if result.is_error else rain_ahead(result.content, setting("rain_percent"))
            if hour:
                self.rain_warned_at = time.time()
                await self.say(now, f"Heads up: rain is likely around {hour}.")
                if events:
                    await self.ctx.bus.publish("event", {"source": "weather", "data": {
                        "kind": "rain", "hour": hour, "key": f"rain {now:%Y-%m-%d %H}"}})
        if fetch:
            await self.check_phone_battery(now)
        await self.catch_up(now)
        if self.check_in_due(now):
            await self.check_in(now)

    async def fetch_meetings(self, now: datetime):
        result = await self.ctx.run_tool("google__calendar_today", {"background": True})
        if not result.is_error:
            self.meetings = meetings_today(result.content, now)

    async def meeting_events(self, now: datetime):
        """Each meeting of the next two hours, with the minutes left, for protocols."""
        for start, title in self.meetings:
            if now <= start <= now + timedelta(minutes=EVENT_MINUTES_AHEAD):
                await self.ctx.bus.publish("event", {"source": "calendar", "data": {
                    "title": title, "start": f"{start:%H:%M}",
                    "minutes_before": round((start - now).total_seconds() / 60),
                    "key": f"{start:%Y-%m-%d %H:%M} {title}"}})

    async def email_events(self, new: list[tuple[str, str, str]], important: bool):
        """Each new email for protocols. Everything in it is the sender's text: data only."""
        for email_id, sender, subject in new:
            await self.ctx.bus.publish("event", {"source": "email", "data": {
                "id": email_id, "key": email_id, "from": sender, "from_domain": domain_of(sender),
                "subject": subject, "preview": self.previews.get(email_id, ""),
                "important": important}})

    def meetings_starting(self, now: datetime, minutes: int) -> list[tuple[datetime, str]]:
        """Meetings that start within the next minutes and weren't announced yet."""
        soon = [meeting for meeting in self.meetings
                if now <= meeting[0] <= now + timedelta(minutes=minutes)
                and meeting not in self.announced]
        self.announced.update(soon)
        return soon

    async def announce_emails(self, now: datetime, new: list[tuple[str, str, str]]):
        """Travel and delivery news in its own words (if that is on), the rest as new email."""
        plain = []
        for email_id, sender, subject in new:
            news = travel_news(sender, subject) if self.ctx.settings.get("travel") else None
            if news:
                await self.say(now, Alert(news, "email"), later=news)
            else:
                plain.append((email_id, sender_name(sender), subject))
        if plain and self.ctx.settings.get("email"):
            await self.say(now, Alert(email_announcement(plain), "email"),
                           later=email_announcement(plain))

    async def new_emails(self, query: str) -> list[tuple[str, str, str]]:
        """Emails not seen before, as (id, From header, subject). Seen ones are kept in SQLite,
        so email that came while Jarvis was closed counts as new. The very first look only
        remembers what is already there, so old email isn't read out."""
        result = await self.ctx.run_tool(
            "google__gmail_search", {"query": query, "count": 5, "background": True})
        if result.is_error:
            return []
        found = [(email_id, sender.strip(), subject.strip())
                 for email_id, sender, subject in EMAIL_BLOCK.findall(result.content)]
        self.previews = {email_id: preview.strip()[:300]
                         for email_id, preview in EMAIL_PREVIEW.findall(result.content)}
        db = self.ctx.store
        first_look = not db.execute("SELECT 1 FROM seen_emails LIMIT 1").fetchone()
        new = [email for email in found if not db.execute(
            "SELECT 1 FROM seen_emails WHERE id=?", (email[0],)).fetchone()]
        if first_look:
            db.execute("INSERT OR REPLACE INTO seen_emails VALUES ('', 0)")
        for email_id, _, _ in found:
            db.execute("INSERT OR REPLACE INTO seen_emails VALUES (?, ?)", (email_id, time.time()))
        db.execute("DELETE FROM seen_emails WHERE id NOT IN (SELECT id FROM seen_emails "
                   "ORDER BY ts DESC LIMIT ?)", (SEEN_KEPT,))
        return [] if first_look else new

    def disturb_until(self) -> float:
        row = self.ctx.store.execute("SELECT max(until) FROM quiet").fetchone()
        return row[0] or 0.0

    def set_do_not_disturb(self, seconds: float | None):
        """None turns it off; float("inf") leaves it on until it is turned off."""
        self.ctx.store.execute("DELETE FROM quiet")
        if seconds is not None:
            self.ctx.store.execute("INSERT INTO quiet VALUES (?)", (time.time() + seconds,))

    async def change_do_not_disturb(self, seconds: float | None):
        """Set it as asked; "undo that" puts back how it was (off, on, or the time left)."""
        before = self.disturb_until()
        self.set_do_not_disturb(seconds)
        left = before - time.time()
        args = {"on": left > 0}
        if 0 < left < float("inf"):
            args["minutes"] = max(1, round(left / 60))
        await self.ctx.bus.publish("undoable", {
            "what": "do not disturb is on again" if left > 0 else "do not disturb is off again",
            "tool": "watchers__do_not_disturb", "args": args})

    def quiet_now(self, now: datetime) -> bool:
        setting = self.ctx.settings.get
        return (time.time() < self.disturb_until()
                or is_quiet(now.hour, setting("quiet_from"), setting("quiet_until")))

    async def say(self, now: datetime, text: str, later: str | None = None):
        """Announce it, or during quiet time keep `later` (if given) for the catch-up."""
        if not self.quiet_now(now):
            await self.ctx.bus.publish("announce", text)
        elif later:
            self.ctx.store.execute("INSERT INTO missed VALUES (?, ?)", (time.time(), later))

    def take_missed(self) -> list[str]:
        """What was kept in the last day, oldest first. The list is emptied: told once."""
        rows = self.ctx.store.execute(
            "SELECT text FROM missed WHERE ts > ? ORDER BY ts",
            (time.time() - MISSED_KEPT_SECS,)).fetchall()
        self.ctx.store.execute("DELETE FROM missed")
        return [text for (text,) in rows]

    async def catch_up(self, now: datetime):
        """After quiet time, once the user has been at the PC for a few checks in a row, say
        what was kept. The wait lets the morning briefing take it first if that is on."""
        if self.quiet_now(now) or seconds_since_input() >= ACTIVE_WITHIN_SECS:
            self.present_checks = 0
            return
        self.present_checks += 1
        if self.present_checks >= PRESENT_CHECKS:
            missed = self.take_missed()
            if missed:
                await self.ctx.bus.publish("announce", Alert(catch_up_text(missed), "email"))

    def intents(self) -> list[Intent]:
        return [
            Intent(
                patterns=[(r"(?:do not|don't) disturb(?: me)?"
                           r"(?: for (?P<count>.+?) (?P<unit>minute|hour)s?)?")],
                handler=self.quiet_intent,
                examples=["Do not disturb", "Do not disturb for 2 hours"],
            ),
            Intent(
                patterns=[r"(?:turn off do not disturb|do not disturb off|stop do not disturb)",
                          r"you can (?:talk|speak|disturb me) again"],
                handler=self.loud_intent,
                examples=["Do not disturb off", "You can talk again"],
            ),
            Intent(
                patterns=[r"what did i miss", r"did i miss (?:anything|something)",
                          r"(?:is there )?anything new while (?:i was away|you were quiet)"],
                handler=self.missed_intent,
                examples=["What did I miss?"],
            ),
            Intent(
                patterns=[r"(?:please )?check in(?: with me)?(?: now)?",
                          r"(?:is there )?anything i should (?:know|know about|take care of)"
                          r"(?: right now| now| today)?",
                          r"(?:is )?(?:anybody|anyone|somebody|someone) waiting for (?:me|my answer)"],
                handler=self.check_in_intent,
                examples=["Is there anything I should know?"],
            ),
        ]

    def tools(self) -> list[Tool]:
        return [
            Tool(name="do_not_disturb",
                 description="Stop or allow Jarvis's own announcements about meetings, new "
                             "email and rain (timers and reminders still ring). minutes: how "
                             "long to stay quiet; leave it out for until the user says otherwise.",
                 input_schema={"type": "object",
                               "properties": {"on": {"type": "boolean"},
                                              "minutes": {"type": "integer", "minimum": 1}},
                               "required": ["on"]},
                 handler=self.quiet_tool),
            Tool(name="missed",
                 description="What Jarvis noticed but did not say during quiet hours or do "
                             "not disturb: new important email and meetings that started. "
                             "Reading it empties the list, so tell the user all of it.",
                 input_schema={"type": "object", "properties": {}},
                 handler=self.missed_tool),
        ]

    async def quiet_intent(self, match: IntentMatch) -> str | None:
        count, unit = match.groups.get("count"), match.groups.get("unit")
        if not count:
            await self.change_do_not_disturb(float("inf"))
            return "Okay, I won't speak up on my own until you say do not disturb off."
        number = spoken_number(count)
        if not number:
            return None
        await self.change_do_not_disturb(number * UNITS[unit])
        return f"Okay, quiet for {number} {unit}{'s' if number != 1 else ''}."

    async def loud_intent(self, match: IntentMatch) -> str:
        await self.change_do_not_disturb(None)
        return "Okay, I'll speak up again."

    async def check_in_intent(self, match: IntentMatch) -> str:
        if reason := self.ctx.pause_reason():
            return reason
        if not env_var("ANTHROPIC_API_KEY"):
            return "I need the Claude key for that. You can add it under Connect."
        spawn(self.check_in(datetime.now(), asked=True), "check-in")
        return "Let me look."

    async def missed_intent(self, match: IntentMatch) -> str:
        missed = self.take_missed()
        return catch_up_text(missed) if missed else NOTHING_MISSED

    async def missed_tool(self, args: dict) -> ToolResult:
        missed = self.take_missed()
        if not missed:
            return ToolResult("Nothing was missed.")
        return ToolResult("\n".join(missed), untrusted=True)

    async def quiet_tool(self, args: dict) -> ToolResult:
        if not args["on"]:
            await self.change_do_not_disturb(None)
            return ToolResult("Announcements are on again.")
        minutes = args.get("minutes")
        await self.change_do_not_disturb(minutes * 60 if minutes else float("inf"))
        return ToolResult(f"Quiet for {minutes} minutes." if minutes else "Quiet until turned off.")
