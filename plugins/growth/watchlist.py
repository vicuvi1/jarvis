"""Growth's GitHub watchlist: public projects the owner wants to compare a Jarvis feature with.

Off and empty until the owner switches it on and adds a project. Jarvis then asks GitHub's public
REST API, at most once a day per project, for the newest release and (only when allowed) the
changelog and the readme. Each new answer becomes a comparison record with where it came from, its
licence and how well the project is looked after.

What it never does: use a login token, ask any host but api.github.com, follow a redirect, clone or
run a foreign project. Titles and release notes are other people's text: kept as plain trimmed text
marked `untrusted`, never read as instructions and never shown as Markdown or HTML. A licence that is
unknown or doesn't allow reuse means "link_only". Nothing is claimed to be better until it was tested,
and taking over a dependency or code always needs the owner.
"""
import base64
import json
import re
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime
from urllib.parse import quote

API = "https://api.github.com"
DAY = 86400
HOUR = 3600
MOST_ENTRIES = 20
MOST_REQUESTS = 20  # a day, over all projects together
MOST_RECORDS = 20  # kept per project
LONGEST = 1_000_000  # bytes of one answer
LONGEST_WAIT = 7 * DAY
NOTES_CHARS = 600
FEATURE_CHARS = 80
FETCH_SECS = 20
REPO = re.compile(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}")
CHANNELS = ("releases", "prereleases")
KINDS = ("release", "docs", "changelog")
REUSE_ALLOWED = ("MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD", "Unlicense")
CHECKING = ("new", "ok")  # the states in which a project is still asked about
NOT_BETTER = "Nothing here is claimed to be better than what Jarvis has until it was tested."
EXPERIMENT = "Read the release notes and try the behaviour they describe on made-up data."
COLUMNS = ("id", "repo", "feature", "channel", "data", "added", "state", "why", "repo_id", "facts",
           "etags", "checked", "retry_at", "fails")


def create(store):
    store.execute("CREATE TABLE IF NOT EXISTS watch_switch (id INTEGER PRIMARY KEY CHECK (id = 1), "
                  "enabled INTEGER DEFAULT 0, changed REAL)")
    store.execute("CREATE TABLE IF NOT EXISTS watch_entries (id INTEGER PRIMARY KEY AUTOINCREMENT, repo TEXT, "
                  "feature TEXT, channel TEXT, data TEXT, added REAL, state TEXT DEFAULT 'new', why TEXT DEFAULT '', "
                  "repo_id INTEGER, facts TEXT DEFAULT '{}', etags TEXT DEFAULT '{}', checked REAL, retry_at REAL, "
                  "fails INTEGER DEFAULT 0)")
    store.execute("CREATE TABLE IF NOT EXISTS watch_records (id INTEGER PRIMARY KEY AUTOINCREMENT, entry INTEGER, "
                  "at REAL, body TEXT)")
    store.execute("CREATE TABLE IF NOT EXISTS watch_asked (at REAL)")
    store.execute("INSERT OR IGNORE INTO watch_switch (id, enabled) VALUES (1, 0)")


def set_enabled(store, on, now):
    """The owner's switch for the whole watchlist. Off asks GitHub nothing and keeps what is there."""
    if type(on) is not bool:
        raise ValueError("The watchlist is either on or off.")
    store.execute("UPDATE watch_switch SET enabled=?, changed=? WHERE id=1", (int(on), now))


def enabled(store) -> bool:
    row = store.execute("SELECT enabled FROM watch_switch WHERE id=1").fetchone()
    return bool(row and row[0])


def repo_name(text) -> str:
    """`owner/repo` as the owner typed it, checked. Addresses are only ever built from this."""
    name = text.strip() if isinstance(text, str) else ""
    if not REPO.fullmatch(name) or ".." in name or name.lower().endswith(".git") or "." in name.split("/"):
        raise ValueError("Write the project as owner/name, like pallets/flask.")
    return name


def add(store, now, repo, feature, channel="releases", data=("release",)) -> int:
    """Put a public project on the list. Gives the new entry's id."""
    name = repo_name(repo)
    words = " ".join(feature.split()) if isinstance(feature, str) else ""
    if not 0 < len(words) <= FEATURE_CHARS:
        raise ValueError(f"Say which Jarvis feature it is compared with, in at most {FEATURE_CHARS} letters.")
    if channel not in CHANNELS:
        raise ValueError("The channel is either releases or prereleases.")
    if not isinstance(data, (list, tuple)) or not data or any(kind not in KINDS for kind in data):
        raise ValueError("Jarvis may read the release, the docs and the changelog. Choose at least one.")
    names = [row[0].lower() for row in store.execute("SELECT repo FROM watch_entries")]
    if name.lower() in names:
        raise ValueError("That project is already on the list.")
    if len(names) >= MOST_ENTRIES:
        raise ValueError(f"The list holds at most {MOST_ENTRIES} projects. Remove one first.")
    allowed = [kind for kind in KINDS if kind in data]
    cursor = store.execute("INSERT INTO watch_entries (repo, feature, channel, data, added) VALUES (?, ?, ?, ?, ?)",
                           (name, words, channel, json.dumps(allowed), now))
    return cursor.lastrowid


def remove(store, entry_id):
    """Take a project off the list, with its records."""
    entry(store, entry_id)
    store.execute("DELETE FROM watch_records WHERE entry=?", (entry_id,))
    store.execute("DELETE FROM watch_entries WHERE id=?", (entry_id,))


def entry(store, entry_id) -> dict:
    row = store.execute(f"SELECT {', '.join(COLUMNS)} FROM watch_entries WHERE id=?", (entry_id,)).fetchone()
    if row is None:
        raise ValueError("That project is not on the list.")
    found = dict(zip(COLUMNS, row, strict=True))
    for field in ("data", "facts", "etags"):
        found[field] = json.loads(found[field])
    return found


def entries(store) -> list[dict]:
    return [entry(store, entry_id) for (entry_id,) in store.execute("SELECT id FROM watch_entries ORDER BY id")]


def listing(store, now) -> list[dict]:
    """The list for the Growth room, each project with a short word on its newest record."""
    rows = []
    for one in entries(store):
        kept = records(store, one["id"])
        newest = None
        if kept:
            newest = {field: kept[0][field] for field in ("tag", "published", "license", "attribution", "title")}
            newest["untrusted"] = True
        waiting = one["retry_at"] if one["retry_at"] and one["retry_at"] > now else None
        rows.append({"id": one["id"], "repo": one["repo"], "feature": one["feature"], "channel": one["channel"],
                     "data": one["data"], "state": one["state"], "why": one["why"], "checked": one["checked"],
                     "retry_at": waiting, "newest": newest})
    return rows


def records(store, entry_id) -> list[dict]:
    """A project's comparison records, newest first."""
    rows = store.execute("SELECT id, body FROM watch_records WHERE entry=? ORDER BY id DESC", (entry_id,))
    return [json.loads(body) | {"id": record_id} for record_id, body in rows]


def addresses(one) -> list[tuple[str, str]]:
    """(what, address) for each request of one check. The project itself always comes first."""
    repo = repo_name(one["repo"])
    urls = [("repo", f"{API}/repos/{repo}")]
    if "release" in one["data"]:
        last = "/releases/latest" if one["channel"] == "releases" else "/releases?per_page=5"
        urls.append(("release", f"{API}/repos/{repo}{last}"))
    if "changelog" in one["data"]:
        urls.append(("changelog", f"{API}/repos/{repo}/contents/CHANGELOG.md"))
    if "docs" in one["data"]:
        urls.append(("docs", f"{API}/repos/{repo}/readme"))
    return urls


def asked(store, now) -> int:
    """How many requests went to GitHub in the last day."""
    store.execute("DELETE FROM watch_asked WHERE at <= ?", (now - DAY,))
    return store.execute("SELECT COUNT(*) FROM watch_asked").fetchone()[0]


def not_now(store, one, now, room) -> str:
    """Why this project isn't checked now, or "" when it may be."""
    if not enabled(store):
        return "The watchlist is off."
    if one["state"] not in CHECKING:
        return one["why"] or "This project is no longer checked."
    if one["retry_at"] and now < one["retry_at"]:
        return "GitHub asked to wait. Jarvis tries again later."
    if one["checked"] is not None and now - one["checked"] < DAY:
        return "Checked less than a day ago."
    if len(addresses(one)) > room:
        return "Today's requests to GitHub are used up."
    return ""


def due(store, now, cap=MOST_REQUESTS) -> list[int]:
    """The ids of the projects that may be checked now, within what is left of today's requests."""
    room = cap - asked(store, now)
    ids = []
    for one in entries(store):
        if not not_now(store, one, now, room):
            ids.append(one["id"])
            room -= len(addresses(one))
    return ids


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """An answer that points somewhere else is given back as it is, never followed."""

    def redirect_request(self, *_):
        return None


def fetch(url, headers, timeout=FETCH_SECS) -> dict:
    """The one way out: a GET to api.github.com, without a token, at most 1 MB read."""
    if not url.startswith(API + "/"):
        raise ValueError("Only GitHub's public API is asked.")
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=timeout) as answer:
            return {"status": answer.status, "headers": {name.lower(): value for name, value in answer.headers.items()},
                    "body": answer.read(LONGEST + 1)}
    except urllib.error.HTTPError as error:
        return {"status": error.code, "headers": {name.lower(): value for name, value in error.headers.items()},
                "body": b""}


def ask(store, url, etag, now, get) -> dict:
    """One counted request. Whatever goes wrong on the way is status 0."""
    if not url.startswith(API + "/"):
        raise ValueError("Only GitHub's public API is asked.")
    headers = {"User-Agent": "jarvis-growth", "Accept": "application/vnd.github+json"}
    if etag:
        headers["If-None-Match"] = etag
    store.execute("INSERT INTO watch_asked VALUES (?)", (now,))
    try:
        answer = get(url, headers, timeout=FETCH_SECS)
        status, body = answer["status"], answer["body"]
        sent = {str(name).lower(): str(value) for name, value in answer["headers"].items()}
    except Exception:  # noqa: BLE001 - no connection, a timeout, an answer of another shape
        return {"status": 0, "headers": {}, "json": None}
    if type(status) is not int or not isinstance(body, bytes) or len(body) > LONGEST:
        return {"status": 0, "headers": {}, "json": None}
    parsed = None
    if status == 200:
        try:
            parsed = json.loads(body)
        except ValueError:
            return {"status": 0, "headers": {}, "json": None}
    return {"status": status, "headers": sent, "json": parsed}


def wait_secs(headers, now) -> float:
    """How long GitHub asked to wait: Retry-After, else the time its limit starts again, else an hour."""
    after, reset = headers.get("retry-after", ""), headers.get("x-ratelimit-reset", "")
    if after.isdigit():
        wait = int(after)
    elif reset.isdigit():
        wait = int(reset) - now
    else:
        wait = HOUR
    return min(max(wait, 60), LONGEST_WAIT)


def plain(text, most) -> str:
    """Other people's text as one plain line: no control or invisible characters, cut at `most`."""
    if not isinstance(text, str):
        return ""
    kept = "".join(" " if letter.isspace() else letter for letter in text
                   if letter.isspace() or not unicodedata.category(letter).startswith("C"))
    return " ".join(kept.split())[:most]


def attribution(spdx) -> str:
    """"ok" for a licence that allows reuse with its notice; anything else is link-only, no reuse."""
    return "ok" if spdx in REUSE_ALLOWED else "link_only"


def days_since(when, now) -> int | None:
    try:
        then = datetime.fromisoformat(when).timestamp()
    except (TypeError, ValueError):
        return None
    return max(0, int((now - then) // DAY))


def project_facts(body) -> dict:
    """What the project's own page says about licence and upkeep. Missing things stay None."""
    licence = body.get("license") if isinstance(body.get("license"), dict) else {}
    stars = body.get("stargazers_count")
    return {"license": plain(licence.get("spdx_id"), 40) or None, "archived": body.get("archived") is True,
            "pushed_at": plain(body.get("pushed_at"), 40) or None, "stars": stars if type(stars) is int else None}


def newest_release(body):
    """The release in an answer: the one of /releases/latest, or the first of a list that is no draft."""
    if isinstance(body, list):
        body = next((one for one in body if isinstance(one, dict) and not one.get("draft")), None)
    return body if isinstance(body, dict) and isinstance(body.get("tag_name"), str) else None


def file_part(body) -> dict | None:
    """A changelog or readme as GitHub's contents answer gives it: its sha and its first words."""
    if not isinstance(body, dict) or not isinstance(body.get("sha"), str):
        return None
    try:
        text = base64.b64decode(body.get("content") or "").decode("utf-8", "replace")
    except (TypeError, ValueError):
        text = ""
    return {"sha": plain(body["sha"], 64), "text": plain(text, NOTES_CHARS)}


def stopped(store, one, state, why) -> dict:
    """This project is not asked about again until the owner removes it and adds it anew."""
    store.execute("UPDATE watch_entries SET state=?, why=? WHERE id=?", (state, why, one["id"]))
    return {"changed": False, "status": state, "why": why}


def later(store, one, now, status, why) -> dict:
    """Something went wrong for this project: wait an hour, then two, four... up to a day."""
    wait = min(DAY, HOUR * 2 ** min(one["fails"], 10))
    store.execute("UPDATE watch_entries SET fails=fails+1, retry_at=? WHERE id=?", (now + wait, one["id"]))
    return {"changed": False, "status": status, "why": why}


def check(store, entry_id, now, get=None, cap=MOST_REQUESTS) -> dict:
    """Ask GitHub about one project. {"changed", "status", "why"}; a new record only when something is new."""
    get = get or fetch
    one = entry(store, entry_id)
    why = not_now(store, one, now, cap - asked(store, now))
    if why:
        return {"changed": False, "status": "skipped", "why": why}
    etags, facts, found = dict(one["etags"]), one["facts"], {}
    for what, url in addresses(one):
        answer = ask(store, url, etags.get(url), now, get)
        status, body = answer["status"], answer["json"]
        if status == 304:
            continue
        if 300 <= status < 400:
            return stopped(store, one, "moved", "GitHub points to another address, which Jarvis doesn't follow. "
                                                "The project may have a new name: remove it and add that one.")
        if status in (403, 429):
            until = now + wait_secs(answer["headers"], now)
            store.execute("UPDATE watch_entries SET retry_at=? WHERE retry_at IS NULL OR retry_at < ?", (until, until))
            return {"changed": False, "status": "rate_limited", "why": "GitHub asked to wait. Jarvis tries again later."}
        if status == 404 and what != "repo":
            continue
        if status == 404:
            return later(store, one, now, "not_found", "GitHub knows no public project with that name.")
        if status != 200:
            return later(store, one, now, "failed", "GitHub didn't answer in a way Jarvis can read.")
        if answer["headers"].get("etag"):
            etags[url] = answer["headers"]["etag"]
        if what == "repo":
            if not isinstance(body, dict) or type(body.get("id")) is not int:
                return later(store, one, now, "failed", "GitHub didn't answer in a way Jarvis can read.")
            if body.get("private") is True:
                return stopped(store, one, "private", "That project is private. Jarvis only reads public ones.")
            if one["repo_id"] is not None and body["id"] != one["repo_id"]:
                return stopped(store, one, "identity_changed", "Another project now has this name. It is no longer "
                                                               "checked: remove it, look, and add it again if you want.")
            one["repo_id"], facts = body["id"], project_facts(body)
        elif what == "release":
            found["release"] = newest_release(body)
        else:
            found[what] = file_part(body)
    if not any(found.values()) and etags == one["etags"] and facts == one["facts"]:
        store.execute("UPDATE watch_entries SET checked=?, fails=0, retry_at=NULL WHERE id=?", (now, entry_id))
        return {"changed": False, "status": "unchanged", "why": "Nothing new since the last check."}
    store.execute("UPDATE watch_entries SET checked=?, fails=0, retry_at=NULL, state='ok', repo_id=?, facts=?, etags=? "
                  "WHERE id=?", (now, one["repo_id"], json.dumps(facts), json.dumps(etags), entry_id))
    kept = records(store, entry_id)
    record = make_record(one["repo"], facts, found, kept[0] if kept else {}, now)
    if not any(found.values()) or (kept and same(record, kept[0])):
        return {"changed": False, "status": "unchanged", "why": "Nothing new since the last check."}
    store.execute("INSERT INTO watch_records (entry, at, body) VALUES (?, ?, ?)", (entry_id, now, json.dumps(record)))
    store.execute("DELETE FROM watch_records WHERE entry=? AND id NOT IN (SELECT id FROM watch_records WHERE entry=? "
                  "ORDER BY id DESC LIMIT ?)", (entry_id, entry_id, MOST_RECORDS))
    return {"changed": True, "status": "new", "why": "There is something new to compare."}


def make_record(repo, facts, found, before, now) -> dict:
    """One comparison record. What this check didn't bring again is taken from the record before."""
    release = found.get("release")
    if release:
        tag = plain(release["tag_name"], 100)
        about = {"source": f"https://github.com/{repo}/releases/tag/{quote(tag, safe='')}", "tag": tag,
                 "commit": plain(release.get("target_commitish"), 100), "published": plain(release.get("published_at"), 40),
                 "prerelease": release.get("prerelease") is True, "title": plain(release.get("name"), 200) or tag,
                 "notes": plain(release.get("body"), NOTES_CHARS)}
    else:
        about = {"source": before.get("source") or f"https://github.com/{repo}", "tag": before.get("tag", ""),
                 "commit": before.get("commit", ""), "published": before.get("published", ""),
                 "prerelease": before.get("prerelease", False), "title": before.get("title", ""),
                 "notes": before.get("notes", "")}
    return about | {"retrieved": now, "license": facts.get("license"), "attribution": attribution(facts.get("license")),
                    "archived": facts.get("archived", False), "pushed_days": days_since(facts.get("pushed_at"), now),
                    "stars": facts.get("stars"), "changelog": found.get("changelog") or before.get("changelog"),
                    "docs": found.get("docs") or before.get("docs"), "untrusted": True}


def same(record, before) -> bool:
    """Nothing the owner would compare has changed: the same release, changelog and readme."""
    def marks(one):
        return (one.get("tag"), one.get("published"), (one.get("changelog") or {}).get("sha"),
                (one.get("docs") or {}).get("sha"))
    return marks(record) == marks(before)


def proposal(record, entry) -> dict:
    """A record as a comparison the owner can read. What nobody checked is said as unknown, never guessed."""
    licence = record.get("license") or "unknown"
    if record.get("attribution") == "ok":
        reuse = "ok: reuse is allowed with the licence's notice"
    else:
        reuse = "link_only: the licence is unknown or doesn't allow reuse, so link to it and take nothing over"
    days = record.get("pushed_days")
    upkeep = "archived, no longer worked on" if record.get("archived") else (
        "unknown" if days is None else f"last change {days} days ago")
    risks = ["Not tested here."]
    if record.get("attribution") != "ok":
        risks.append("No reuse: link only.")
    if record.get("archived"):
        risks.append("The project is archived.")
    return {"source": record.get("source") or "unknown", "tag": record.get("tag") or "unknown",
            "commit": record.get("commit") or "unknown", "retrieved": record.get("retrieved"),
            "license": licence, "attribution": reuse, "maintenance": upkeep,
            "compatibility": "unknown: not tested", "data_flow": "unknown", "new_dependencies": "unknown",
            "resource_cost": "unknown", "risk": " ".join(risks), "overlap": entry["feature"],
            "alternatives": ["do nothing", "keep watching the next release"],
            "experiment": EXPERIMENT, "target_metric": "none yet", "claim": NOT_BETTER,
            "needs_human": True, "untrusted": True}
