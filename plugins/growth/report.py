"""Weekly figures from settled turns. Review and dismissal never improve the score."""
import json

from core import baseline, build, mistakes
from core.paths import DATA_DIR

WEEK = 7 * 86400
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


def week(db, end):
    start = end - WEEK
    columns = "id, ts, how, audio_ms, output_ms, endpoint_ms, answered_by, text_kept"
    rows = db.execute(f"SELECT {columns} FROM turns WHERE how != 'jarvis' "
                      "AND ts >= ? AND ts < ? ORDER BY ts, id", (start, end))
    turns = {}
    hidden = 0
    for row in rows:
        turn = dict(zip(columns.split(", "), row, strict=True))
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
    timings = baseline.stats([baseline.first_sound(t) for t in counted if t["how"] in ("voice", "key")])
    return {
        "total": len(counted), "hidden": hidden, "collapsed": len(duplicates),
        "clean": sum(not t["kinds"] for t in counted),
        "instant": sum((t["answered_by"] or "").startswith("instant") for t in counted),
        "timings": timings,
    }, duplicates
