"""Weekly figures from settled turns. Review and dismissal never improve the score."""
import json

from core import baseline, build, latency, mistakes
from core.paths import DATA_DIR

WEEK = 7 * 86400
# What "how long the answer took" means in these figures. 1: the first sound, an
# acknowledgement included. 2 (2026-12-27): the useful answer, core/latency.py `useful_result`.
METRIC = 2
COLUMNS = ("id", "ts", "text_kept", *latency.WHY_COLUMNS)
EXAM = DATA_DIR / "growth-exam.json"


def exam():
    """Only show an offline routing exam that belongs to this build."""
    try:
        result = json.loads(EXAM.read_text(encoding="utf-8"))
        if build.build_id() != "unknown" and result["build"] == build.build_id():
            correct, total = result["correct"], result["total"]
            if type(correct) is int and type(total) is int and 0 <= correct <= total and total:
                return {"correct": correct, "total": total}
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None


def noise_duplicates(rows):
    """Collapse three or more empty voice turns within one hour of the first.
    A failed action or another independent problem always counts in its own right.
    """
    duplicates = set()
    cluster = []
    for turn in rows:
        if turn["kinds"] != {"Nothing understood"} or turn["how"] not in ("voice", "key"):
            continue
        if not cluster or turn["ts"] - cluster[0]["ts"] >= 3600:
            cluster = []
        cluster.append(turn)
        if len(cluster) == 3:
            duplicates.add(cluster[1]["id"])
        if len(cluster) >= 3:
            duplicates.add(turn["id"])
    return duplicates


def useful(turns):
    """The wait for the useful answer over the spoken turns at this PC. Only timed answers are
    in p50 and p90; the others are counted by why they have no time. route: the kind of reply
    most of the timed ones were, for the Speed view. largest: the step with the largest median,
    state "unknown" when most of the time lies between markers that were not recorded."""
    found = {"written": 0, "ready": 0, "legacy": 0, "missing": 0, "invalid": 0, "cancelled": 0,
             "failed": 0, "starts": {}}
    times, routes, parts, unknown = [], {}, {}, []
    for turn in turns:
        result = latency.useful_result(turn)
        if result["outcome"] != "timed":
            why = "failed" if result["outcome"] == "timeout" else result["outcome"]
            if why in found:
                found[why] += 1
            continue
        times.append(result["ms"])
        found["written" if result["end"] == "written" else "ready"] += 1
        found["starts"][result["start"]] = found["starts"].get(result["start"], 0) + 1
        routes[result["route"]] = routes.get(result["route"], 0) + 1
        info = latency.breakdown(turn)
        if info and info["total"] is not None:
            for part in info["parts"]:
                if part["state"] == "measured":
                    parts.setdefault(part["label"], []).append(part["ms"])
            unknown.append(sum(part["ms"] or 0 for part in info["parts"] if part["state"] != "measured"))
    largest = max(({"label": label, "ms": round(latency.median(values)), "state": "measured"}
                   for label, values in parts.items()), key=lambda part: part["ms"], default=None)
    unsplit = round(latency.median(unknown)) if unknown else 0
    if unsplit and (largest is None or unsplit > largest["ms"]):
        largest = {"label": "not measured", "ms": unsplit, "state": "unknown"}
    return found | {"n": len(times), "p50": latency.percentile(times, 0.5),
                    "p90": latency.percentile(times, 0.9), "largest": largest,
                    "route": max(routes, key=routes.get, default=None)}


def week(db, end):
    start = end - WEEK
    have = {row[1] for row in db.execute("PRAGMA table_info(turns)")}
    columns = ", ".join(column if column in have else f"NULL AS {column}" for column in COLUMNS)
    rows = db.execute(f"SELECT {columns} FROM turns WHERE how != 'jarvis' "
                      "AND ts >= ? AND ts < ? ORDER BY ts, id", (start, end))
    turns = {}
    hidden = 0
    for row in rows:
        turn = dict(zip(COLUMNS, row, strict=True))
        if turn["text_kept"] == 0:
            hidden += 1
            continue
        turns[turn["id"]] = turn | {"kinds": set()}
    for number, kind in db.execute("SELECT turn_id, kind FROM mistakes WHERE ts >= ? AND ts < ?",
                                   (start, end)):
        if number in turns and kind not in mistakes.IMPROVEMENTS:
            turns[number]["kinds"].add(kind)
    duplicates = noise_duplicates(turns.values())
    counted = [turn for number, turn in turns.items() if number not in duplicates]
    spoken = [turn for turn in counted if turn["how"] in latency.SPOKEN]
    return {
        "total": len(counted), "hidden": hidden, "collapsed": len(duplicates),
        "clean": sum(not t["kinds"] for t in counted),
        "instant": sum((t["answered_by"] or "").startswith("instant") for t in counted),
        "timings": baseline.stats([baseline.first_sound(t) for t in spoken]),
        "useful": useful(spoken), "metric": METRIC,
        # The sound of a phone answer plays on the phone: the PC's times say nothing about it.
        # Sentence calls are timed by the phone itself (latency.phone_answers), in memory only.
        "phone": {"turns": sum(t["how"] == "phone" for t in counted)} | latency.phone_answers(start, end),
    }, duplicates
