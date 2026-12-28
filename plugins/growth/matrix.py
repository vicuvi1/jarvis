"""What the reviews have covered, and which rules the owner keeps turning down.

Part A, the coverage matrix: eleven areas of Jarvis (CHALLENGES) and, for each, when it was last looked
at, when it last passed, why it could not be looked at, and when it is due again. The next one to do is
the important one that waited longest (`next_due`), not an idea per file. An area no check covers yet
says "No check exists yet" and is never shown as checked.

Part B, the rules: per rule id, how often its findings were shown, used (copied for hand-off, or gone at
a later complete review) and turned down with "Never". A rule that is mostly turned down is said to be
noisy and its cards go after the others (`rank_penalty`). Nothing is ever switched off or removed here.

Only bookkeeping: the time is handed in, nothing is read but the tables below, nothing is asked of a model.
"""
DAY = 86400
WEEK = 7 * DAY
EVERY = {3: DAY, 2: 3 * DAY, 1: WEEK}  # how often an area of that weight is due
GOOD = ("checked", "reused", "build")  # a check that was looked at; the other states say why it was not
STATES = ("passed", "found", "skipped")
NO_CHECK = "No check exists yet"
WHAT = ("shown", "adopted", "dismissed", "fixed")
NOISY_FROM = 3  # this many "Never" before a rule can be called noisy

# "checks": the names the reviews report in their `checked` entries (code_review.RULES ids, ui_review.JOURNEYS
# ids). "rules": a finding whose rule id starts like this counts against the area. "area": what to ask
# reviews.py for so that all of its checks run ("all" when they are spread over several areas).
CHALLENGES = {
    "first_use": {"title": "First-use onboarding", "weight": 2, "area": "setup", "checks": (), "rules": ()},
    "provider_setup": {"title": "Provider setup", "weight": 2, "area": "setup", "rules": ("settings.", "providers."),
                       "checks": ("settings.search.misses_action", "providers.remove.changes_destination",
                                  "journey.find_openrouter")},
    "voice_start": {"title": "Voice start", "weight": 3, "area": "voice", "rules": ("voice.",),
                    "checks": ("journey.voice_and_microphone",)},
    "phone_call_recovery": {"title": "Phone call recovery", "weight": 3, "area": "phone calls", "rules": ("calls.", "phone."),
                            "checks": ("calls.callback.without_owner", "journey.dropped_call")},
    "accessibility": {"title": "Accessibility", "weight": 2, "area": "all", "rules": ("screen.",),
                      "checks": ("journey.find_openrouter", "journey.growth_after_a_week", "journey.dropped_call",
                                 "journey.voice_and_microphone")},
    "offline_use": {"title": "Offline use", "weight": 1, "area": "other", "checks": (), "rules": ()},
    "task_approvals": {"title": "Task approvals", "weight": 3, "area": "other", "checks": (), "rules": ()},
    "update_rollback": {"title": "Update rollback", "weight": 3, "area": "other", "checks": (), "rules": ()},
    "cost": {"title": "Cost", "weight": 2, "area": "other", "checks": (), "rules": ()},
    "memory": {"title": "Memory", "weight": 2, "area": "other", "checks": (), "rules": ()},
    "runtime_performance": {"title": "Runtime performance", "weight": 2, "area": "voice", "rules": ("timing.",),
                            "checks": ("timing.first_sound_as_answer",)},
}
for _one in CHALLENGES.values():
    _one["every"] = EVERY[_one["weight"]]

NOT_ALL = "Not all of its checks ran in the review that was started for it."


def create(store):
    store.executescript("""
        CREATE TABLE IF NOT EXISTS matrix (
            challenge TEXT PRIMARY KEY, last_run REAL, last_pass REAL, last_state TEXT, skipped_why TEXT,
            runs INTEGER, passes INTEGER, build TEXT);
        CREATE TABLE IF NOT EXISTS rule_stats (
            rule TEXT PRIMARY KEY, shown INTEGER, adopted INTEGER, dismissed INTEGER, fixed INTEGER, last REAL);
        CREATE TABLE IF NOT EXISTS rule_counted (
            fingerprint TEXT, what TEXT, rule TEXT, PRIMARY KEY (fingerprint, what));
    """)


# Part A: the matrix


def state_of(entry: dict) -> str:
    """How one check went, by the same rule as reviews.state_of (a test compares the two)."""
    known = ("checked", "reused", "build", "skipped", "incomplete", "failed")
    return entry["state"] if entry.get("state") in known else "reused" if entry.get("reused") else "checked"


def area_for(challenge: str) -> str:
    """The review area (reviews.AREAS, or "all") that runs every check of this challenge."""
    if challenge not in CHALLENGES:
        raise ValueError(f"no such challenge: {challenge}")
    return CHALLENGES[challenge]["area"]


def record(store, now: float, build: str, checked: list[dict], findings=()) -> list[str]:
    """Notes a finished review. checked: its per-check list (`result["checked"]` of reviews.work, the same as
    review_runs.checked): dicts with "check", "what" and "state" or "reused". findings: what this review found
    (finding dicts or plain rule ids); opinions don't count. Returns the challenges it noted.

    A challenge is noted only when every one of its checks is in the list: a review of another area that
    happened to run one of them did not do the challenge. It passed when all of them were looked at
    (checked, reused or build) and no finding belongs to it; a check that was skipped, not finished or
    broke makes it "skipped", with that check's own words as the reason."""
    by_name = {one["check"]: one for one in checked if isinstance(one, dict) and isinstance(one.get("check"), str)}
    rules = [one if isinstance(one, str) else one.get("rule", "") for one in findings
             if isinstance(one, str) or (isinstance(one, dict) and one.get("confidence") != "opinion")]
    noted = []
    for name, challenge in CHALLENGES.items():
        checks = challenge["checks"]
        if not checks or any(check not in by_name for check in checks):
            continue
        missed = [by_name[check] for check in checks if state_of(by_name[check]) not in GOOD]
        found = any(rule in checks or rule.startswith(challenge["rules"]) for rule in rules if rule)
        state = "skipped" if missed else "found" if found else "passed"
        why = str(missed[0].get("what") or "This check could not run.")[:160] if missed else ""
        passed = state == "passed"
        store.execute(
            "INSERT INTO matrix (challenge, last_run, last_pass, last_state, skipped_why, runs, passes, build) "
            "VALUES (?,?,?,?,?,1,?,?) ON CONFLICT(challenge) DO UPDATE SET last_run=excluded.last_run, "
            "last_pass=COALESCE(excluded.last_pass, last_pass), last_state=excluded.last_state, "
            "skipped_why=excluded.skipped_why, runs=runs+1, passes=passes+excluded.passes, build=excluded.build",
            (name, now, now if passed else None, state, why, int(passed), build))
        noted.append(name)
    return noted


def asked(store, now: float, challenge: str):
    """A review was started for this challenge. If that review then doesn't do all of its checks (`record`
    notes nothing), it still counts as tried, so the next one in line gets its turn."""
    if challenge not in CHALLENGES:
        raise ValueError("That is not one of the areas.")
    store.execute(
        "INSERT INTO matrix (challenge, last_run, last_state, skipped_why, runs, passes) VALUES (?,?,'skipped',?,0,0) "
        "ON CONFLICT(challenge) DO UPDATE SET last_run=excluded.last_run, last_state='skipped', skipped_why=excluded.skipped_why",
        (challenge, now, NOT_ALL))


def _rows(store) -> dict:
    return {row[0]: {"last_run": row[1], "last_pass": row[2], "last_state": row[3], "skipped_why": row[4] or ""}
            for row in store.execute("SELECT challenge, last_run, last_pass, last_state, skipped_why FROM matrix")}


def _due(challenge: dict, last_run: float | None, now: float) -> bool:
    if not challenge["checks"]:
        return False
    if last_run is None:
        return True
    gap = now - last_run
    return gap >= challenge["every"] or gap < -challenge["every"]  # a time far ahead came from a wrong clock


def table(store, now: float) -> list[dict]:
    """One row per challenge, in the order of CHALLENGES: {"name", "title", "weight", "state" (passed, found,
    skipped, never, no_check), "last_run", "last_pass", "skipped_why", "next" (when it is due again; None
    without a check), "overdue", "words" (one plain line)}."""
    rows, made = _rows(store), []
    for name, challenge in CHALLENGES.items():
        row = rows.get(name) or {"last_run": None, "last_pass": None, "last_state": None, "skipped_why": ""}
        ran = row["last_run"] is not None
        if not challenge["checks"]:
            state, due_at, words = "no_check", None, NO_CHECK
        elif not ran:
            state, due_at, words = "never", now, "Never looked at"
        else:
            state = row["last_state"] if row["last_state"] in STATES else "skipped"
            due_at = row["last_run"] + challenge["every"]
            words = {"passed": "Checked, nothing found", "found": "Checked, something found",
                     "skipped": "Could not be checked: " + (row["skipped_why"] or "no reason given")}[state]
        made.append({"name": name, "title": challenge["title"], "weight": challenge["weight"], "state": state,
                     "last_run": row["last_run"] if challenge["checks"] else None,
                     "last_pass": row["last_pass"] if challenge["checks"] else None,
                     "skipped_why": row["skipped_why"] if state == "skipped" else "",
                     "next": due_at, "overdue": _due(challenge, row["last_run"], now), "words": words})
    return made


def next_due(store, now: float) -> dict | None:
    """The challenge to do next: its row of `table` plus "area" (what to ask reviews.py for), or None when
    nothing is due. Among those that have checks and are due, one that never ran comes first, then the
    highest weight times the time it waited; equal ones go by their order in CHALLENGES."""
    best, best_score = None, None
    for row in table(store, now):
        if not row["overdue"]:
            continue
        never = row["last_run"] is None
        score = (never, row["weight"] if never else row["weight"] * abs(now - row["last_run"]))
        if best is None or score > best_score:
            best, best_score = row, score
    return best and best | {"area": area_for(best["name"])}


def words(store, now: float) -> str:
    """The matrix in one sentence: "3 of 11 areas checked in the last week; 2 were never looked at; 6 have
    no check yet." """
    rows = table(store, now)
    recent = sum(row["state"] in ("passed", "found") and now - row["last_run"] <= WEEK for row in rows)
    never = sum(row["state"] == "never" for row in rows)
    could_not = sum(row["state"] == "skipped" for row in rows)
    none = sum(row["state"] == "no_check" for row in rows)
    older = len(rows) - recent - never - could_not - none
    parts = [f"{recent} of {len(rows)} areas checked in the last week"]
    if older:
        parts.append(f"{older} not for more than a week")
    if could_not:
        parts.append(f"{could_not} could not be checked")
    if never:
        parts.append(f"{never} {'was' if never == 1 else 'were'} never looked at")
    if none:
        parts.append(f"{none} {'has' if none == 1 else 'have'} no check yet")
    return "; ".join(parts) + "."


# Part B: the rules


def rule_event(store, now: float, rule: str, what: str, fingerprint: str = "") -> bool:
    """Counts one thing that happened to a finding of this rule: "shown", "adopted" (copied for hand-off),
    "dismissed" (Never) or "fixed" (gone at a later complete review). With the finding's fingerprint each
    of the four counts once per finding, however often it is said. Returns whether it was counted."""
    if what not in WHAT:
        raise ValueError(f"what is one of {', '.join(WHAT)}")
    if not isinstance(rule, str) or not rule.strip():
        raise ValueError("a rule has an id")
    if fingerprint:
        new = store.execute("INSERT OR IGNORE INTO rule_counted (fingerprint, what, rule) VALUES (?,?,?)",
                            (str(fingerprint), what, rule))
        if new.rowcount == 0:
            return False
    store.execute("INSERT OR IGNORE INTO rule_stats (rule, shown, adopted, dismissed, fixed, last) VALUES (?,0,0,0,0,?)", (rule, now))
    store.execute(f"UPDATE rule_stats SET {what}={what}+1, last=? WHERE rule=?", (now, rule))  # what is one of WHAT
    return True


def _score(shown: int, adopted: int, dismissed: int, fixed: int) -> dict:
    used = adopted + fixed
    noisy = dismissed >= NOISY_FROM and dismissed >= 2 * used
    total = max(shown, dismissed, used)
    several = "s" if total != 1 else ""
    if not total:
        why = "Nothing of it was shown yet."
    elif noisy:
        why = f"You said Never to {dismissed} of its {total} suggestion{several}."
    elif not (used or dismissed):
        why = f"{total} suggestion{several} shown, none used or turned down yet."
    else:
        why = f"You used {used} of its {total} suggestion{several} and said Never to {dismissed}."
    return {"shown": shown, "adopted": adopted, "dismissed": dismissed, "fixed": fixed, "noisy": noisy, "why": why}


def rule_score(store, rule: str) -> dict:
    """{"shown", "adopted", "dismissed", "fixed", "noisy", "why"} for one rule; all zero for one never seen.
    Noisy: at least three "Never", and at least twice as many as were used (adopted or fixed)."""
    row = store.execute("SELECT shown, adopted, dismissed, fixed FROM rule_stats WHERE rule=?", (rule,)).fetchone()
    return _score(*(row or (0, 0, 0, 0)))


def rules_table(store) -> list[dict]:
    """Every rule that was counted, as its score plus "rule" and "last": the noisy ones first, then the most
    turned down, then by name."""
    rows = store.execute("SELECT rule, shown, adopted, dismissed, fixed, last FROM rule_stats").fetchall()
    made = [{"rule": row[0], **_score(*row[1:5]), "last": row[5]} for row in rows]
    return sorted(made, key=lambda one: (not one["noisy"], -one["dismissed"], one["rule"]))


def noisy(store) -> set[str]:
    """The rules the owner mostly turns down."""
    return {one["rule"] for one in rules_table(store) if one["noisy"]}


def rank_penalty(store, rule: str) -> int:
    """0, or 1 for a noisy rule: its cards are sorted after the others. A finding is never removed for it."""
    return int(rule_score(store, rule)["noisy"])
