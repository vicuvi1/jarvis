"""People: a small contact book in the plugin's own SQLite file, so "email Ana" or "when did
I last hear from Mihai?" knows who is meant.

People come from two places:
- the user says so: "Ana is my sister", "Ana's email is ana at example dot com"
- Gmail, read only, once a day: a sender of one of the newest inbox emails is added only if
  the user has also written to that address (a search of the sent mail finds it). So a
  stranger or a newsletter that wrote to the user never becomes a contact.

Gmail is used through the google plugin's "safe" tools ("plugins" permission).
"""
import asyncio
import re
import time
from datetime import date
from email.utils import parseaddr, parsedate_to_datetime

from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
NOT_A_NAME = (r"(?!(?:who|what|which|where|when|how|this|that|it|he|she|they|today|tomorrow|"
              r"there|here|mine)\b)")
NAME = NOT_A_NAME + r"(?P<name>[a-z][\w'-]*(?: [a-z][\w'-]*)?)"
RELATIONS = ("sister|brother|mother|mom|mum|father|dad|wife|husband|partner|girlfriend|"
             "boyfriend|fiancee?|son|daughter|friend|boss|manager|colleague|coworker|co-worker|"
             "doctor|dentist|aunt|uncle|cousin|grandmother|grandma|grandfather|grandpa|niece|"
             "nephew|neighbou?r|landlord|landlady|accountant|lawyer|teacher|assistant")
RELATION = rf"(?P<relation>(?:best |older |younger |little |big |)(?:{RELATIONS}))"
EMAIL_IS = r"(?:his|her|their|the) email(?: address)? is (?P<email>.+)"
CHECK_EVERY_SECS = 10 * 60
INBOX_COUNT = 10
MAX_NAME_LENGTH = 60
MAX_FOUND = 3
MAX_IN_PROMPT = 8


def spoken_email(text: str) -> str | None:
    """ "Ana at example dot com" -> "ana@example.com"; None when it isn't an address."""
    text = text.strip().lower().rstrip(".")
    text = re.sub(r"\s+at\s+", "@", text)
    text = re.sub(r"\s+dot\s+", ".", text).replace(" ", "")
    return text if EMAIL.fullmatch(text) else None


def emails_in(result: str) -> list[dict]:
    """The From, Subject and Date lines of each email in a google__gmail_search result."""
    emails = []
    for block in result.split("\n\n"):
        fields = {}
        for line in block.splitlines():
            key, _, value = line.partition(": ")
            if key in ("From", "Subject", "Date"):
                fields[key.lower()] = value.strip()
        if "from" in fields:
            emails.append(fields)
    return emails


def email_time(header: str) -> float | None:
    try:
        return parsedate_to_datetime(header).timestamp()
    except (TypeError, ValueError):
        return None


def clean_name(name: str) -> str:
    """A display name from an email header, without quotes or anything odd."""
    name = re.sub(r"[^\w .'-]", "", name).strip()
    return name[:MAX_NAME_LENGTH]


class PeoplePlugin(BasePlugin):
    """Keeps people the user knows, with their relation, email and last email from them."""

    async def setup(self):
        self.ctx.store.execute(
            "CREATE TABLE IF NOT EXISTS people (id INTEGER PRIMARY KEY, name TEXT, relation TEXT, "
            "email TEXT, last_heard REAL, source TEXT)"
        )
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS refreshed (day TEXT)")
        self.task = asyncio.create_task(self.watch_gmail())

    async def teardown(self):
        self.task.cancel()

    async def watch_gmail(self):
        while True:
            await asyncio.sleep(CHECK_EVERY_SECS)
            today = date.today().isoformat()
            done = self.ctx.store.execute("SELECT 1 FROM refreshed WHERE day = ?", (today,))
            if not self.ctx.settings.get("learn_from_gmail") or done.fetchone():
                continue
            self.ctx.store.execute("INSERT INTO refreshed VALUES (?)", (today,))
            try:
                await self.learn_from_gmail()
            except Exception:
                self.ctx.log.exception("Reading people from Gmail failed")

    def people(self) -> list[tuple]:
        """Everyone, as (id, name, relation, email, last_heard, source)."""
        return self.ctx.store.execute(
            "SELECT id, name, relation, email, last_heard, source FROM people ORDER BY id"
        ).fetchall()

    def find(self, query: str) -> list[tuple]:
        """People whose name, first name, relation or email is the query ("Ana", "my sister")."""
        query = re.sub(r"^(?:my|the) ", "", query.strip().lower().rstrip("?.!"))
        return [person for person in self.people()
                if query in (person[1].lower(), person[1].lower().split(" ")[0],
                             (person[2] or "").lower(), (person[3] or "").lower())][:MAX_FOUND]

    def by_email(self, address: str) -> tuple | None:
        return next((p for p in self.people() if (p[3] or "").lower() == address.lower()), None)

    def save_stated(self, name: str, relation: str | None = None, email: str | None = None):
        """What the user said about someone: update the person they added before with that
        name, or add them."""
        name = clean_name(name).title()
        known = next((p for p in self.people()
                      if p[5] == "user" and p[1].lower() == name.lower()), None)
        if known:
            self.ctx.store.execute(
                "UPDATE people SET relation = coalesce(?, relation), email = coalesce(?, email) "
                "WHERE id = ?", (relation, email, known[0]))
        else:
            self.ctx.store.execute(
                "INSERT INTO people (name, relation, email, source) VALUES (?, ?, ?, 'user')",
                (name, relation, email))

    async def learn_from_gmail(self):
        """Add the senders of the newest inbox emails whom the user has also written to, and
        note when each known person last wrote. No browser sign-in opens for this."""
        if "google__gmail_search" not in self.ctx.safe_tools():
            return
        inbox = await self.ctx.run_tool("google__gmail_search", {
            "query": "in:inbox", "count": INBOX_COUNT, "background": True})
        if inbox.is_error:
            return
        for mail in emails_in(inbox.content):
            name, address = parseaddr(mail["from"])
            if not EMAIL.fullmatch(address):
                continue
            heard = email_time(mail.get("date", ""))
            known = self.by_email(address)
            if known:
                if heard and heard > (known[4] or 0):
                    self.ctx.store.execute("UPDATE people SET last_heard = ? WHERE id = ?",
                                           (heard, known[0]))
                continue
            sent = await self.ctx.run_tool("google__gmail_search", {
                "query": f"in:sent to:{address}", "count": 1, "background": True})
            if sent.is_error or not emails_in(sent.content):
                continue
            self.ctx.store.execute(
                "INSERT INTO people (name, email, last_heard, source) VALUES (?, ?, ?, 'email')",
                (clean_name(name) or address.split("@")[0], address.lower(), heard))

    async def last_email_from(self, person: tuple) -> dict | None:
        """The newest email from this person in Gmail (asked live), or None."""
        if "google__gmail_search" not in self.ctx.safe_tools():
            return None
        _, name, _, address, _, _ = person
        sender = address or '"' + re.sub(r"[^\w .'-]", "", name) + '"'
        result = await self.ctx.run_tool("google__gmail_search",
                                         {"query": f"from:{sender}", "count": 1})
        found = [] if result.is_error else emails_in(result.content)
        return found[0] if found else None

    def prompt_context(self) -> str:
        """Only people the user named themselves, and only while there are few: names from
        email headers never go into the system prompt."""
        stated = [p for p in self.people() if p[5] == "user"]
        if not stated or len(stated) > MAX_IN_PROMPT:
            return ""
        names = ", ".join(f"{name} ({relation})" if relation else name
                          for _, name, relation, *_ in stated)
        return (f"People the user told you about: {names}. people__lookup gives their email "
                "and when they last wrote, and finds more people.")

    def intents(self) -> list[Intent]:
        return [
            Intent(
                patterns=[rf"{NAME} is my {RELATION}(?:,? (?:and )?{EMAIL_IS})?"],
                handler=self.stated_intent,
                examples=["Ana is my sister", "Mihai is my boss, his email is mihai at firm dot ro"],
            ),
            Intent(
                patterns=[rf"{NAME}'s email(?: address)? is (?P<email>.+)",
                          rf"the email (?:address )?(?:of|for) {NAME} is (?P<email>.+)"],
                handler=self.stated_intent,
                examples=["Ana's email is ana@example.com"],
            ),
            Intent(
                patterns=[r"when did i last (?:hear from|get an email from) (?P<who>.+)",
                          r"when did (?P<who>.+) last (?:email|write to|write) me"],
                handler=self.last_heard_intent,
                examples=["When did I last hear from Mihai?", "When did my sister last email me?"],
            ),
            Intent(
                patterns=[r"(?:delete|remove|forget) (?P<who>.+) from (?:my )?(?:contacts|people)"],
                handler=self.delete_intent,
                risk="confirm", prepare=self.who_to_delete,
                confirm_prompt="Remove {who} from your contacts?",
                examples=["Remove Ana from my contacts"],
            ),
        ]

    def tools(self) -> list[Tool]:
        return [Tool(
            name="lookup",
            description=(
                "Find a person the user knows by name or relation ('Ana', 'my sister'): their "
                "email address, who they are, and their newest email in Gmail. Call it before "
                "emailing someone by name, or when asked when they last heard from someone. Not for "
                "writing on Viber or WhatsApp: those apps know their own contacts."
            ),
            input_schema={"type": "object", "properties": {"who": {"type": "string"}},
                          "required": ["who"]},
            handler=self.lookup_tool,
        )]

    async def stated_intent(self, match: IntentMatch) -> str | None:
        groups = match.groups
        email = None
        if groups.get("email"):
            email = spoken_email(groups["email"])
            if not email:
                return None
        relation = groups.get("relation", "").lower() or None
        if not email and not self.find(groups["name"]):
            return None  # "Coffee is my best friend": without an address, or a person saved before, Claude decides
        of_relation = re.fullmatch(rf"my {RELATION}", groups["name"], re.IGNORECASE)
        if of_relation:  # "My sister's email is...": the person who is the sister
            known = [p for p in self.people() if p[5] == "user"
                     and (p[2] or "").lower() == of_relation["relation"].lower()]
            if len(known) != 1:
                return None
            groups = {**groups, "name": known[0][1]}
        self.save_stated(groups["name"], relation, email)
        name = clean_name(groups["name"]).title()
        if relation and "memory__remember" in self.ctx.safe_tools():
            await self.ctx.run_tool("memory__remember", {"fact": f"my {relation} is {name}"})
        if email and relation:
            return f"Got it: {name} is your {relation}, email {email}."
        return f"Got it: {name} is your {relation}." if relation else f"Got it: {name}, {email}."

    async def last_heard_intent(self, match: IntentMatch) -> str | None:
        found = self.find(match.groups["who"])
        if len(found) != 1:
            return None
        mail = await self.last_email_from(found[0])
        when = email_time(mail.get("date", "")) if mail else None
        if not when:
            return None
        return f"{found[0][1]} last emailed you on {time.strftime('%A, %d %B', time.localtime(when))}."

    def who_to_delete(self, match: IntentMatch) -> str | None:
        """Before the question: exactly one person, so a yes never removes every Ana."""
        who = match.groups["who"]
        found = self.find(who)
        exact = [person for person in found if person[1].lower() == who.strip().lower()]
        if len(exact) == 1:
            found = exact
        if not found:
            return "I don't have anyone by that name."
        if len(found) > 1:
            names = " and ".join(person[1] + (f" ({person[3]})" if person[3] else "")
                                 for person in found)
            return f"Which one? I have {names}. Say the full name or the email address."
        match.targets = (found[0][0],)
        match.groups["who"] = found[0][1]
        return None

    async def delete_intent(self, match: IntentMatch) -> str:
        if not match.targets and (problem := self.who_to_delete(match)):
            return problem
        gone = self.ctx.store.execute("DELETE FROM people WHERE id = ?", match.targets)
        return f"Removed {match.groups['who']}." if gone.rowcount else "They were already removed."

    async def lookup_tool(self, args: dict) -> ToolResult:
        found = self.find(args["who"])
        if not found:
            return ToolResult(f"No one called {args['who']!r} is saved. The user can add them: "
                              "\"Ana is my sister, her email is ...\".")
        lines = []
        for person in found:
            _, name, relation, address, last_heard, _ = person
            line = name + (f", the user's {relation}" if relation else "")
            line += f", email {address}" if address else ", no email saved"
            mail = await self.last_email_from(person)
            if mail:
                line += (f". Newest email from them: {mail.get('date', '?')}, "
                         f"subject: {mail.get('subject', '')}")
            elif last_heard:
                line += f". Last email from them: {time.strftime('%Y-%m-%d', time.localtime(last_heard))}"
            lines.append(line)
        return ToolResult("\n".join(lines), untrusted=True)
