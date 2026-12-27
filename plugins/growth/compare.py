"""Did a change help? One issue at one source, counted the same way on two builds the user named:
the build before the change (baseline) and the build with it (candidate).

It only says what was measured. Fewer cases on fewer replies is no progress, so every number comes
with how many replies it is out of, and below ENOUGH replies a side it says "Collecting evidence".
Two sides that were not measured alike are never compared. Nothing here says "fixed".
"""
from core import latency
from plugins.growth import issues

ENOUGH = 30  # replies a side before the two are compared
COVERAGE = 0.2  # how far apart the shares of timed answers may be
KINDS_OF = {}
for _kind, _code in issues.KINDS.items():
    KINDS_OF.setdefault(_code, []).append(_kind)
KINDS_OF["setup"] = ["Couldn't do it"]
COLUMNS = ("id", "ts", *latency.WHY_COLUMNS)


def create(store):
    store.execute("CREATE TABLE IF NOT EXISTS changes (key TEXT PRIMARY KEY, code TEXT, source TEXT, "
                  "baseline TEXT, candidate TEXT, ts REAL)")


def turns_of(db, store, source):
    """The kept turns that came in this way, as rows with the timing columns, oldest first."""
    have = {row[1] for row in db.execute("PRAGMA table_info(turns)")}
    columns = ", ".join(c if c in have else f"NULL AS {c}" for c in COLUMNS)
    routes = issues.routes(store)
    rows = (dict(zip(COLUMNS, row, strict=True)) for row in db.execute(
        f"SELECT {columns} FROM turns WHERE how!='jarvis' AND COALESCE(text_kept,1)=1 ORDER BY ts, id"))
    return [turn for turn in rows if issues.source_of(turn["how"], routes.get(turn["id"])) == source]


def builds(db, store, source) -> list[dict]:
    """The builds that have replies from this source, the newest first, with how many."""
    seen = {}
    for turn in turns_of(db, store, source):
        if turn["build"] and turn["build"] != "unknown":
            seen[turn["build"]] = seen.pop(turn["build"], 0) + 1
    return [{"build": name, "replies": count} for name, count in reversed(seen.items())]


def side(db, store, code, source, build_name) -> dict:
    """One build's figures for the issue. timed/p50/p90: the wait for the useful answer, only
    where this PC measured it (never for a phone answer, whose sound plays on the phone)."""
    turns = [turn for turn in turns_of(db, store, source) if turn["build"] == build_name]
    numbers = {turn["id"] for turn in turns}
    marks = ",".join("?" * len(KINDS_OF.get(code, ())))
    affected = {number for number, in db.execute(
        f"SELECT turn_id FROM mistakes WHERE kind IN ({marks})", KINDS_OF.get(code, ()))} & numbers
    affected |= {number for number, codes in issues.reported(store).items() if code in codes} & numbers
    results = [latency.useful_result(turn) for turn in turns]
    times = [] if source.startswith("phone") else [r["ms"] for r in results if r["outcome"] == "timed"]
    since = store.execute("SELECT since FROM metric").fetchone()[0]
    old = since is not None and any(turn["ts"] < since for turn in turns)
    return {"build": build_name, "eligible": len(turns), "affected": len(affected), "timed": len(times),
            "missing": len(turns) - len(times), "p50": latency.percentile(times, 0.5),
            "p90": latency.percentile(times, 0.9),
            "errors": sum(r["outcome"] in ("failed", "timeout") for r in results),
            "metric": 1 if old else store.execute("SELECT version FROM metric").fetchone()[0]}


def verdict(code, baseline, candidate, dismissed=False) -> tuple[str, str]:
    """(state, one sentence). state: "dismissed", "cannot", "collecting" or "measured"."""
    if dismissed:
        return "dismissed", "You chose not to be reminded of this. That is not counted as solved."
    if baseline["metric"] != candidate["metric"]:
        return "cannot", "Cannot compare: the two builds were measured in different ways."
    if min(baseline["eligible"], candidate["eligible"]) < ENOUGH:
        return "collecting", (f"Collecting evidence: {baseline['eligible']} and {candidate['eligible']} "
                              f"replies so far, {ENOUGH} are needed on each build.")
    shares = [one["timed"] / one["eligible"] for one in (baseline, candidate)]
    if code == "slow" and abs(shares[0] - shares[1]) > COVERAGE:
        return "cannot", "Cannot compare: one build has far more answers without a measured time."
    before, after = (f"{one['affected']} of {one['eligible']} ({round(100 * one['affected'] / one['eligible'])}%)"
                     for one in (baseline, candidate))
    return "measured", f"{before} before, {after} after. This is what was measured, not why."


def track(db, store, group, value, now):
    """Saves the two builds to compare for an issue the room shows."""
    known = {one["build"] for one in builds(db, store, group["source"])}
    baseline, candidate = value.get("baseline"), value.get("candidate")
    if baseline not in known or candidate not in known or baseline == candidate:
        raise ValueError("Choose two different builds that have replies.")
    store.execute("INSERT OR REPLACE INTO changes VALUES (?, ?, ?, ?, ?, ?)",
                  (group["key"], group["code"], group["source"], baseline, candidate, now))


def tracked(db, store, hidden) -> list[dict]:
    """Every comparison the user asked for, newest first. hidden(key): the user dismissed it."""
    found = []
    for key, code, source, baseline, candidate in store.execute(
            "SELECT key, code, source, baseline, candidate FROM changes ORDER BY ts DESC"):
        sides = [side(db, store, code, source, name) for name in (baseline, candidate)]
        state, words = verdict(code, *sides, dismissed=hidden(key))
        found.append({"key": key, "title": f"{issues.SOURCES.get(source, issues.SOURCES['other'])} {issues.CODES[code]}",
                      "baseline": sides[0], "candidate": sides[1], "state": state, "words": words,
                      "phone": source.startswith("phone")})
    return found
