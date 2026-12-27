"""Rank open mistakes on demand. Only opaque dismissal keys go into the plugin database.

A group is one issue (a code from issues.CODES) at one source (issues.SOURCES), and its key is made
of those names, not of the words on the screen: "Never suggest" and "Remind me next week" survive
a change of wording. Keys saved before 2026-12-27 were made of the words of that time; old_key
still makes them, from wording frozen here, so those decisions hold too.
"""
import hashlib
import re

from core import build, latency, mistakes
from plugins.growth import issues
from plugins.growth.report import WEEK

WEIGHT = {"Error": 5, "Action failed": 5, "No answer": 4, mistakes.CORRECTED: 4,
          "Cut off": 3, "Couldn't do it": 3, "Slow": 2, mistakes.IDEA: 5}
SUGGEST = {
    "Error": "Check what interrupted these requests",
    "No answer": "Find out why these requests got no reply",
    "Nothing understood": "Check the microphone and background noise",
    "Cut off": "Check whether Jarvis waits long enough for you",
    "Kept talking": "Stop speaking when asked",
    "Couldn't do it": "Check for a missing skill or unclear request",
    mistakes.CORRECTED: "Review corrections for a possible lesson",
    mistakes.REPEATED: "Check why you had to repeat yourself",
}
MEASURE = "Measure where slow replies lose time"
# Titles with a name in them: the slow step, the tool, the service.
TITLES = {"slow": "Reduce time spent {}", "action_failed": "Check failures in {}",
          "shortcut": "Try a shortcut for {}", "setup": "Check setup for {}"}
# The words as they were when decisions were saved under them (0.9.9), for old_key. Never change
# these two: change SUGGEST, TITLES and MEASURE instead.
OLD_SUGGEST = dict(SUGGEST)
OLD_TITLES = dict(TITLES) | {"slow_unmeasured": "Measure where slow replies lose time"}
# What to look at when only the user's own tags on the phone show the issue.
REPORTED = {"slow": MEASURE, "misheard": "Check how the phone hears you",
            "wrong_voice": "Check the voice and language of phone answers",
            "cut_off": "Check whether phone answers play to the end"}
REPORTED_WEIGHT = 4
SETUP = re.compile(r"\b(not connected|isn't connected|connect your|not set up|isn't set up|"
                   r"set up your|set your city|sign in to)\b", re.IGNORECASE)
SERVICES = ("Google", "Gmail", "timetable", "calendar", "weather", "Notion", "Telegram")
FIELDS = ("m.turn_id", "m.kind", "m.detail", "t.text", "t.reply", "t.build",
          "t.route", "t.answered_by", "t.how", "t.endpoint_ms", "t.router_ms",
          "t.stt_ms", "t.llm_ms", "t.audio_ms", "t.output_ms", "t.answer_output_ms",
          *(f"t.{name}_ms" for name in latency.NEW_TURN_MARKERS))


def describe(row):
    """What to do about one mistake: (title, category, code, detail, name). detail tells two groups
    of one code apart (the tool, the slow step, the idea itself); with code and source it is the
    key. name: detail as it is written in a title."""
    kind = row["kind"]
    if kind == mistakes.IDEA:
        return row["detail"], "Saved idea", "idea", " ".join(row["detail"].casefold().split()).rstrip(".!?"), ""
    if kind == "Slow":
        info = latency.breakdown(row)
        parts = [p for p in info["parts"] if p["ms"] is not None] if info else []
        longest = max(parts, key=lambda p: p["ms"], default=None)
        if longest and longest["state"] == "measured":
            return TITLES["slow"].format(longest["label"]), "Slow reply", "slow", longest["label"], longest["label"]
        return MEASURE, "Slow reply", "slow", "", ""
    if kind == "Action failed":
        tool = row["detail"].split(":", 1)[0]
        name = tool.replace("__", " · ").replace("_", " ")
        return TITLES["action_failed"].format(name), kind, "action_failed", tool, name
    if kind == mistakes.COULD_BE_INSTANT:
        tool = row["detail"].removeprefix("Claude only had to call ").split(".")[0]
        name = tool.replace("__", " · ").replace("_", " ")
        return TITLES["shortcut"].format(name), kind, "shortcut", tool, name
    if kind == "Couldn't do it" and SETUP.search((row["reply"] or "").replace("’", "'")):
        reply = row["reply"].lower()
        service = next((s for s in SERVICES if s.lower() in reply), "the connection")
        return TITLES["setup"].format(service), "Setup", "setup", service, service
    return SUGGEST.get(kind, kind), kind, issues.KINDS.get(kind, kind), "", ""


def old_key(row, category, code, name):
    """The key this group had before 2026-12-27: a hash of its category and its words then."""
    if code == "idea":
        title = row["detail"]
    elif code in OLD_TITLES:
        title = OLD_TITLES[code].format(name) if name else OLD_TITLES["slow_unmeasured"]
    else:
        title = OLD_SUGGEST.get(row["kind"], row["kind"])
    identity = " ".join(title.casefold().split()).rstrip(".!?")
    return hashlib.sha256(f"{category}:{identity}".encode()).hexdigest()


def week_turns(db, end):
    """id → how, for the week's turns with their words kept."""
    return dict(db.execute("SELECT id, how FROM turns WHERE how!='jarvis' AND COALESCE(text_kept,1)=1 "
                           "AND ts>=? AND ts<?", (end - WEEK, end)))


def not_timed(db, turn_ids):
    """How many of these turns have no measured wait for the answer."""
    have = {row[1] for row in db.execute("PRAGMA table_info(turns)")}
    columns = ", ".join(c if c in have else f"NULL AS {c}" for c in latency.WHY_COLUMNS)
    missing = 0
    for turn_id in turn_ids:
        row = db.execute(f"SELECT {columns} FROM turns WHERE id=?", (turn_id,)).fetchone()
        missing += latency.useful_result(dict(zip(latency.WHY_COLUMNS, row, strict=True)))["outcome"] != "timed"
    return missing


def groups_of(db, store, end, duplicates):
    """Every group of the week up to `end`, by key, each with its old keys too ("aliases"); and
    how many turns each source had that week."""
    turns = {number: how for number, how in week_turns(db, end).items() if number not in duplicates}
    routes, said = issues.routes(store), issues.reported(store)
    built = dict(store.execute("SELECT turn_id, build FROM answers"))
    by_source = {}
    for number, how in turns.items():
        by_source.setdefault(issues.source_of(how, routes.get(number)), []).append(number)
    rows = db.execute(
        f"SELECT {', '.join(FIELDS)} FROM mistakes m LEFT JOIN turns t ON t.id=m.turn_id "
        "WHERE m.reviewed IS NULL AND ((m.kind=? AND m.turn_id IS NULL) OR "
        "(t.reviewed IS NULL AND COALESCE(t.text_kept,1)=1 AND t.how!='jarvis' "
        "AND t.ts>=? AND t.ts<?)) ORDER BY m.ts DESC, m.id DESC",
        (mistakes.IDEA, end - WEEK, end))
    keys = [field.split(".")[1] for field in FIELDS]
    groups = {}
    current = build.build_id()

    def group_for(code, source, detail, title, category):
        key = issues.stable_key(code, source, detail)
        return groups.setdefault(key, {
            "key": key, "title": title, "category": category, "code": code, "source": source,
            "count": 0, "current": 0, "examples": [], "score": 0, "turns": {}, "aliases": set(),
            "stage": detail if code == "slow" else ""})

    for values in rows:
        row = dict(zip(keys, values, strict=True))
        if row["turn_id"] in duplicates:
            continue
        title, category, code, detail, name = describe(row)
        source = "" if code == "idea" else issues.source_of(row["how"], routes.get(row["turn_id"]))
        group = group_for(code, source, detail, title, category)
        group["aliases"].add(old_key(row, category, code, name))
        if row["turn_id"] is not None:
            if row["turn_id"] in group["turns"]:
                continue
            group["turns"][row["turn_id"]] = {"noticed"}
        group["count"] += 1
        group["score"] += WEIGHT.get(row["kind"], 1)
        if current != "unknown" and row["build"] == current:
            group["current"] += 1
        if row["text"] and len(group["examples"]) < 2:
            group["examples"].append(row["text"][:160])
    # What the user tagged on the phone. A turn Jarvis noticed too stays one affected turn.
    for number, codes in said.items():
        if number not in turns:
            continue
        source = issues.source_of(turns[number], routes.get(number))
        for code in codes:
            noticed = [g for g in groups.values() if g["code"] == code and g["source"] == source and number in g["turns"]]
            if noticed:
                noticed[0]["turns"][number].add("reported")
                continue
            group = group_for(code, source, "", REPORTED[code], "Phone feedback")
            group["turns"][number] = {"reported"}
            group["count"] += 1
            group["score"] += REPORTED_WEIGHT
            group["current"] += current != "unknown" and built.get(number) == current
    missing = {}
    for group in groups.values():
        affected = group.pop("turns")
        source = group["source"]
        eligible = len(by_source.get(source, ()))
        group["eligible"] = eligible
        group["noticed"] = sum("noticed" in how for how in affected.values())
        group["reported"] = sum("reported" in how for how in affected.values())
        if group["code"] == "slow" and source not in missing:
            missing[source] = not_timed(db, by_source.get(source, ()))
        group["missing"] = missing[source] if group["code"] == "slow" else 0
        if group["code"] != "idea":
            group["finding"] = issues.sentence(group["code"], source, group["count"], eligible)
    return groups, {source: len(numbers) for source, numbers in by_source.items()}


def ranked(db, store, end, duplicates, now, before_duplicates=()):
    """The groups worth showing: three cases or a saved idea, not hidden by the user. Those on
    the running build first, then by weight. before: the same issue in the week before, so a
    smaller number is read against how much Jarvis was used."""
    hidden = {key for key, in store.execute("SELECT key FROM ideas WHERE until IS NULL OR until > ?", (now,))}
    before, used_before = groups_of(db, store, end - WEEK, before_duplicates)
    eligible = []
    for group in groups_of(db, store, end, duplicates)[0].values():
        aliases = group.pop("aliases")
        if group["key"] in hidden or aliases & hidden:
            continue
        if group["count"] >= 3 or group["category"] == "Saved idea":
            if group["code"] != "idea":
                earlier = before.get(group["key"])
                group["before"] = {"affected": earlier["count"] if earlier else 0,
                                   "eligible": used_before.get(group["source"], 0)}
            eligible.append(group)
    return sorted(eligible, key=lambda g: (not g["current"] and g["category"] != "Saved idea",
                                           -g["score"]))


def is_hidden(store, key, now) -> bool:
    return bool(store.execute("SELECT 1 FROM ideas WHERE key=? AND (until IS NULL OR until > ?)", (key, now)).fetchone())
