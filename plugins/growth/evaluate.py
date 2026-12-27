"""How to know it got better. An experiment is designed before anybody edits, and then it is frozen:
what is changed, which metric, in which direction, the smallest change that matters, what must not
get worse, and the hash of the tests that judge it. A worker can't change the evaluator afterwards:
a result measured another way than the frozen design says is "Incomparable".

A passing test proves one condition, not that Jarvis is some percent better. There is no single
Jarvis score here. Every verdict says what was measured, out of how many runs, and its limits.
Verdicts are kept append-only in Growth's own store. Time is always passed in as `now`.
"""
import hashlib
import json
import math
import statistics
import threading

from plugins.growth.compare import COVERAGE, ENOUGH

OUTCOMES = ("Improved", "Equivalent", "Worse", "Inconclusive", "Incomparable", "Insufficient data")
MAY_GO_ON = ("Improved", "Equivalent")  # every other outcome blocks the candidate
DIRECTIONS = ("lower", "higher")
STATUSES = ("passed", "failed", "skipped", "unavailable")
FIELDS = ("target", "defect", "metric", "metric_version", "direction", "unit", "cohort",
          "minimum_change", "constraints", "baseline_hash", "bundle_hash", "required_tests")
TAIL_FROM = 20  # measured runs before a p95 is given at all
PILOT_BELOW = 100  # runs a side below which a p95 is only a pilot
NAME_LETTERS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-"
QUESTION = "What could be broken and what evidence would disprove it?"
ONE_CONDITION = "This proves this one condition, not that Jarvis is better overall."
lock = threading.Lock()


def create(store):
    """The three tables. Experiments and evaluations can only be added to, never changed or deleted."""
    store.execute("CREATE TABLE IF NOT EXISTS experiments (id TEXT PRIMARY KEY, spec TEXT, made REAL, "
                  "digest TEXT)")
    store.execute("CREATE TABLE IF NOT EXISTS evaluations (id INTEGER PRIMARY KEY, experiment TEXT, "
                  "candidate TEXT, outcome TEXT, blocked INTEGER, numbers TEXT, limits TEXT, "
                  "evidence TEXT, made REAL, digest TEXT)")
    store.execute("CREATE TABLE IF NOT EXISTS preferences (experiment TEXT, liked INTEGER, made REAL)")
    for table in ("experiments", "evaluations"):
        for change in ("UPDATE", "DELETE"):
            store.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_no_{change.lower()} BEFORE {change} "
                          f"ON {table} BEGIN SELECT RAISE(ABORT, '{table} are append-only'); END")


def digest_of(value) -> str:
    """SHA-256 of a value written as JSON with sorted keys, so the same content gives the same digest."""
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode()).hexdigest()


def _number(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _words(value, most=200) -> bool:
    return type(value) is str and 0 < len(value.strip()) <= most


def _checked(spec) -> dict:
    """The design with exactly its fields, or a ValueError that says what is wrong."""
    if type(spec) is not dict or set(spec) != set(FIELDS):
        raise ValueError("An experiment needs exactly these fields: " + ", ".join(FIELDS) + ".")
    if not _words(spec["target"], 120):
        raise ValueError("Say what is changed in at most 120 characters.")
    for field in ("defect", "metric", "unit", "cohort", "baseline_hash", "bundle_hash"):
        if not _words(spec[field]):
            raise ValueError(f"The experiment's {field} must be a short text.")
    if type(spec["metric_version"]) is not int or spec["metric_version"] < 1:
        raise ValueError("The metric's version must be a whole number from 1 on.")
    if spec["direction"] not in DIRECTIONS:
        raise ValueError('The direction must be "lower" or "higher".')
    if not _number(spec["minimum_change"]) or spec["minimum_change"] <= 0:
        raise ValueError("The smallest change that matters must be a number above zero.")
    if type(spec["constraints"]) is not list:
        raise ValueError("The constraints must be a list.")
    for one in spec["constraints"]:
        if (type(one) is not dict or set(one) != {"metric", "limit", "direction"}
                or not _words(one["metric"]) or not _number(one["limit"])
                or one["direction"] not in DIRECTIONS):
            raise ValueError("Each constraint needs a metric, a limit and a direction.")
    tests = spec["required_tests"]
    if type(tests) is not list or not tests or not all(_words(name) for name in tests):
        raise ValueError("Name at least one required test.")
    return {field: spec[field] for field in FIELDS}


def design(store, now, spec) -> str:
    """Saves the experiment before anybody edits and returns its id. There is no way to change it."""
    spec = _checked(spec)
    digest = digest_of({"spec": spec, "made": now})
    experiment_id = "x" + digest[:12]
    if store.execute("SELECT 1 FROM experiments WHERE id=?", (experiment_id,)).fetchone():
        raise ValueError("This experiment was already designed.")
    store.execute("INSERT INTO experiments VALUES (?, ?, ?, ?)",
                  (experiment_id, json.dumps(spec, sort_keys=True), now, digest))
    return experiment_id


def frozen(store, experiment_id) -> dict:
    """The design as it was saved, with "id", "made" and "digest". A row that no longer fits its
    digest was changed behind our back and is refused."""
    row = store.execute("SELECT spec, made, digest FROM experiments WHERE id=?",
                        (experiment_id,)).fetchone()
    if not row:
        raise ValueError("There is no such experiment.")
    spec = json.loads(row[0])
    if digest_of({"spec": spec, "made": row[1]}) != row[2]:
        raise ValueError("This experiment was changed after it was designed.")
    return {**spec, "id": experiment_id, "made": row[1], "digest": row[2]}


def reproduced(before: dict, after: dict) -> tuple[bool, str]:
    """Gate 1 for a fix. before and after are {"condition", "passed", "control"}: the same condition
    must fail before and pass after, and a known-good control ("control": True) must pass both times."""
    for one in (before, after):
        if (type(one) is not dict or not _words(one.get("condition"))
                or type(one.get("passed")) is not bool or type(one.get("control")) is not bool):
            raise ValueError("Each result needs a condition, whether it passed and its control.")
    if before["condition"] != after["condition"]:
        return False, "The two results are for different conditions."
    if not (before["control"] and after["control"]):
        return False, "The known-good control did not pass both times, so the test itself is in doubt."
    if before["passed"]:
        return False, "The condition already passed before the change: the defect was not reproduced."
    if not after["passed"]:
        return False, "The condition still fails after the change."
    return True, "The condition failed before and passes after, and the control passed both times."


def checks(results, required) -> dict:
    """Reads the test results against the required names. A failed required test is not ok. One that
    was skipped, could not run (Windows, a phone) or has no result blocks an automatic decision and is
    listed as unavailable or skipped, never as passed."""
    status_of = {}
    for one in results:
        if type(one) is not dict or not _words(one.get("name")) or one.get("status") not in STATUSES:
            raise ValueError("Each result needs a name and a status: " + ", ".join(STATUSES) + ".")
        status_of[one["name"]] = one["status"]
    failed = [name for name in required if status_of.get(name) == "failed"]
    skipped = [name for name in required if status_of.get(name) == "skipped"]
    unavailable = [name for name, status in status_of.items() if status == "unavailable"]
    unavailable += [name for name in required if name not in status_of]
    not_run = skipped + [name for name in unavailable if name in required]
    if failed:
        why = "A required test failed: " + ", ".join(failed) + "."
    elif not_run:
        why = "Not run, so nothing is decided automatically: " + ", ".join(not_run) + "."
    else:
        why = "Every required test passed."
    return {"ok": not failed, "blocks_auto": bool(failed or not_run), "failed": failed,
            "skipped": skipped, "unavailable": unavailable, "why": why}


def summary(samples) -> dict:
    """n, missing, median, p95 and mean of a list of numbers; None in it is a missing measurement.
    The p95 is given only from 20 measured runs on."""
    for value in samples:
        if value is not None and not _number(value):
            raise ValueError("A sample must be a number, or None for a missing measurement.")
    have = sorted(value for value in samples if value is not None)
    tail = have[math.ceil(0.95 * len(have)) - 1] if len(have) >= TAIL_FROM else None
    return {"n": len(have), "missing": len(samples) - len(have),
            "median": statistics.median(have) if have else None, "p95": tail,
            "mean": statistics.fmean(have) if have else None}


def paired(base, candidate) -> dict:
    """Candidate minus base for the runs with the same index that both have a measurement."""
    differences = [after - before for before, after in zip(base, candidate, strict=False)
                   if before is not None and after is not None]
    return {"differences": differences, "pairs": len(differences),
            "median": statistics.median(differences) if differences else None}


def _plain(number) -> str:
    return f"{number:,.0f}" if float(number).is_integer() else f"{number:,.2f}"


def _side(one) -> dict:
    """One side with its eligible runs, or a ValueError."""
    if type(one) is not dict or type(one.get("samples")) is not list:
        raise ValueError("Each side needs its samples.")
    runs = one.get("n", len(one["samples"]))
    errors = one.get("errors", 0)
    if type(runs) is not int or type(errors) is not int or errors < 0 or runs < len(one["samples"]):
        raise ValueError("The eligible runs and errors must be whole numbers that fit the samples.")
    return {**one, "n": runs, "errors": errors, "summary": summary(one["samples"])}


def _result(outcome, why, numbers, limits) -> dict:
    return {"outcome": outcome, "blocked": outcome not in MAY_GO_ON, "why": why,
            "numbers": numbers, "limits": limits}


def _broken(constraints, measured) -> str:
    """The first constraint the candidate breaks, as a sentence; "" when all hold."""
    for one in constraints:
        value = measured.get(one["metric"])
        if not _number(value):
            return f"{one['metric']} was not measured, so nobody knows whether it got worse."
        if value > one["limit"] if one["direction"] == "lower" else value < one["limit"]:
            return (f"{one['metric']} is {_plain(value)}, past its limit of {_plain(one['limit'])}.")
    return ""


def verdict(experiment, base, candidate, for_auto=False) -> dict:
    """Compares the two sides by the frozen design. Returns {"outcome", "blocked", "why", "numbers",
    "limits"}; blocked is True for every outcome but "Improved" and "Equivalent".

    A side is {"samples", "errors", "n" (eligible runs), "metric_version", "bundle_hash", "cohort",
    "flaky", "constraints" ({metric: value}, when the design has constraints)}. The order of the
    rules is the order of the code. With for_auto a p95 that moved against the median is not promoted.
    """
    base, candidate = _side(base), _side(candidate)
    unit, limits = experiment["unit"], []
    numbers = {"unit": unit, "minimum_change": experiment["minimum_change"],
               "base": {**base["summary"], "eligible": base["n"]},
               "candidate": {**candidate["summary"], "eligible": candidate["n"]},
               "errors": {"base": f"{base['errors']}/{base['n']}",
                          "candidate": f"{candidate['errors']}/{candidate['n']}"}}

    for one in (base, candidate):
        if one.get("bundle_hash") != experiment["bundle_hash"]:
            return _result("Incomparable", "The tests that judged this are not the ones frozen in the "
                           "design. A changed evaluator is never compared.", numbers, limits)
        if one.get("metric_version") != experiment["metric_version"]:
            return _result("Incomparable", "The metric was measured in another version than the "
                           "design froze.", numbers, limits)
        if one.get("cohort") != experiment["cohort"]:
            return _result("Incomparable", f"The design is for \"{experiment['cohort']}\" and a side "
                           f"is \"{one.get('cohort')}\". Cohorts are never mixed.", numbers, limits)

    if min(base["n"], candidate["n"]) < ENOUGH:
        return _result("Insufficient data", f"{base['n']} of {ENOUGH} runs before and "
                       f"{candidate['n']} of {ENOUGH} after. {ENOUGH} are needed on each side.",
                       numbers, limits)

    shares = [(one["n"] - one["summary"]["n"]) / one["n"] for one in (base, candidate)]
    numbers["missing_share"] = {"base": round(shares[0], 3), "candidate": round(shares[1], 3)}
    if abs(shares[0] - shares[1]) > COVERAGE:
        return _result("Incomparable", "One side has far more runs without a measurement "
                       f"({round(100 * shares[0])}% and {round(100 * shares[1])}%).", numbers, limits)
    if not base["summary"]["n"] or not candidate["summary"]["n"]:
        return _result("Insufficient data", "Neither side has a single measurement.", numbers, limits)

    if candidate["errors"] / candidate["n"] > base["errors"] / base["n"]:
        return _result("Worse", f"Errors went from {numbers['errors']['base']} to "
                       f"{numbers['errors']['candidate']}. Faster but wrong is worse.", numbers, limits)
    broken = _broken(experiment["constraints"], candidate.get("constraints") or {})
    if broken.endswith("got worse."):
        return _result("Inconclusive", broken, numbers, limits)
    if broken:
        return _result("Worse", "A limit that must hold was broken: " + broken, numbers, limits)

    if base.get("flaky") or candidate.get("flaky"):
        return _result("Inconclusive", "The runs do not repeat (flaky), so no difference can be "
                       "trusted. They are not repeated until one comes out green.", numbers, limits)

    before, after = base["summary"]["median"], candidate["summary"]["median"]
    sign = -1 if experiment["direction"] == "lower" else 1
    change = after - before
    pairs = paired(base["samples"], candidate["samples"])
    numbers.update(change=change, percent=round(100 * abs(change) / abs(before)) if before else None,
                   paired_median=pairs["median"], pairs=pairs["pairs"])
    if min(base["n"], candidate["n"]) < PILOT_BELOW:
        limits.append(f"With fewer than {PILOT_BELOW} runs a side the slowest cases (p95) are a "
                      "pilot estimate.")
    limits.append(ONE_CONDITION)

    tails = base["summary"]["p95"], candidate["summary"]["p95"]
    against = None not in tails and (tails[1] - tails[0]) * change < 0
    if against:
        limits.append(f"The p95 went from {_plain(tails[0])} to {_plain(tails[1])} {unit}, the other "
                      "way than the median.")

    moved = (f"The median went from {_plain(before)} to {_plain(after)} {unit}: "
             f"{_plain(abs(change))} {unit} {'lower' if change < 0 else 'higher'}")
    if numbers["percent"] is not None:
        moved += f" ({numbers['percent']}%)"
    moved += f", in {base['summary']['n']} and {candidate['summary']['n']} measured runs."

    if sign * change <= -experiment["minimum_change"]:
        return _result("Worse", moved + " That is the wrong direction.", numbers, limits)
    if sign * change < experiment["minimum_change"]:
        return _result("Equivalent", moved + f" That is less than the {_plain(experiment['minimum_change'])}"
                       f" {unit} that would matter.", numbers, limits)
    if pairs["median"] is None or pairs["median"] * change <= 0:
        return _result("Inconclusive", moved + " The runs compared pair by pair do not agree with "
                       "that.", numbers, limits)
    if against and for_auto:
        return _result("Inconclusive", moved + " The p95 went the other way, so this is not promoted "
                       "automatically.", numbers, limits)
    return _result("Improved", moved, numbers, limits)


def _artifact(one) -> dict:
    """An evidence file as its hash and a name without folders or unusual characters."""
    if type(one) is not dict or type(one.get("name")) is not str or type(one.get("hash")) is not str:
        raise ValueError("Each piece of evidence needs a name and a hash.")
    value = one["hash"].lower()
    if not 16 <= len(value) <= 128 or any(letter not in "0123456789abcdef" for letter in value):
        raise ValueError("An evidence hash must be 16 to 128 hex digits.")
    last = one["name"].replace("\\", "/").split("/")[-1]
    name = "".join(letter if letter in NAME_LETTERS else "_" for letter in last)[:80]
    return {"name": name or "artifact", "hash": value}


def record_digest(row) -> str:
    """The digest over every field of an evaluation record but the digest itself."""
    return digest_of({field: row[field] for field in
                      ("id", "experiment", "candidate", "outcome", "blocked", "numbers", "limits",
                       "evidence", "made")})


def record(store, now, experiment_id, candidate_digest, verdict, evidence) -> dict:
    """Adds one evaluation record and returns it. A second one for the same experiment and candidate
    is a new row; nothing is ever overwritten."""
    frozen(store, experiment_id)
    if not _words(candidate_digest):
        raise ValueError("The candidate needs its digest.")
    if type(verdict) is not dict or verdict.get("outcome") not in OUTCOMES:
        raise ValueError("That is not a verdict.")
    row = {"experiment": experiment_id, "candidate": candidate_digest, "outcome": verdict["outcome"],
           "blocked": verdict["outcome"] not in MAY_GO_ON or bool(verdict.get("blocked")),
           "numbers": verdict.get("numbers") or {}, "limits": list(verdict.get("limits") or []),
           "evidence": [_artifact(one) for one in evidence], "made": now}
    with lock:
        row["id"] = store.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM evaluations").fetchone()[0]
        row["digest"] = record_digest(row)
        store.execute("INSERT INTO evaluations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                      (row["id"], experiment_id, candidate_digest, row["outcome"], int(row["blocked"]),
                       json.dumps(row["numbers"]), json.dumps(row["limits"]),
                       json.dumps(row["evidence"]), now, row["digest"]))
    return row


def records(store, experiment_id=None) -> list[dict]:
    """The evaluation records, newest first, of one experiment or of all. "intact" is False for a
    row that no longer fits its digest."""
    found = []
    for number, experiment, candidate, outcome, blocked, numbers, limits, evidence, made, digest in (
            store.execute("SELECT * FROM evaluations WHERE ? IS NULL OR experiment=? ORDER BY id DESC",
                          (experiment_id, experiment_id))):
        row = {"id": number, "experiment": experiment, "candidate": candidate, "outcome": outcome,
               "blocked": bool(blocked), "numbers": json.loads(numbers), "limits": json.loads(limits),
               "evidence": json.loads(evidence), "made": made, "digest": digest}
        row["intact"] = record_digest(row) == digest
        found.append(row)
    return found


def followups(now) -> list[dict]:
    """The three checks to plan after a change went out. A release can still decline later."""
    return [{"check": "next_boot", "planned": now, "when": "At the next start of Jarvis."},
            {"check": "active_hours", "planned": now, "active_hours": 24,
             "when": "After 24 hours of Jarvis in use."},
            {"check": "real_samples", "planned": now, "samples_a_side": ENOUGH,
             "when": f"Once there are {ENOUGH} real runs on each side."}]


def review_question() -> str:
    """The one question an independent reviewer, human or model, is asked."""
    return QUESTION


def overruled(verdict, votes) -> dict:
    """What reviewers add to a verdict. votes: [{"reviewer", "agrees": bool}]. A vote never changes
    the outcome, and a blocked verdict comes back exactly as it was, whatever the votes say."""
    if verdict["blocked"]:
        return verdict
    against = sum(1 for vote in votes if not vote.get("agrees"))
    limits = list(verdict["limits"])
    if against:
        limits.append(f"{against} of {len(votes)} reviewers doubt this. A vote is an opinion, "
                      "not a measurement.")
    return {**verdict, "limits": limits,
            "review": {"agree": len(votes) - against, "disagree": against}}


def preference(store, now, experiment_id, liked: bool) -> dict:
    """Saves whether the owner likes the candidate, apart from what was measured. Liking a design
    is not a measured improvement, and it changes no evaluation record."""
    frozen(store, experiment_id)
    if type(liked) is not bool:
        raise ValueError("Say whether you like it: yes or no.")
    store.execute("INSERT INTO preferences VALUES (?, ?, ?)", (experiment_id, int(liked), now))
    newest = records(store, experiment_id)
    measured = newest[0]["outcome"] if newest else None
    words = "You like it." if liked else "You do not like it."
    if measured != "Improved":
        words += " No improvement was measured."
    return {"experiment": experiment_id, "liked": liked, "measured": measured, "words": words}
