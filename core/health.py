"""One report of how Jarvis is doing, for "how is Jarvis doing?" (the housekeeping plugin).

Each part is a plain function over the database, the log or the disk, so it can be tested and
a broken part never hides the others: background loops alive, approvals waiting, actions that
may or may not have run, plugins that don't work, speed, spending, disk and databases, the last
backup and errors in the log.
"""
import re
import shutil
import time
from datetime import datetime, timedelta
from pathlib import Path

from core.backup import folder_of, last_backup
from core.latency import turn_report
from core.loops import loop_health
from core.usage import spend_since

DAY = 86400
LOW_DISK_GB = 5
LOG_LINE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\.\d+ \| (ERROR|CRITICAL) +\| (.*)$")


def unsure_actions(db, now: float) -> list[dict]:
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='actions'").fetchone():
        return []
    rows = db.execute("SELECT tool, state, started FROM actions WHERE state IN ('unknown', 'running') "
                      "AND started > ? ORDER BY started DESC", (now - 7 * DAY,)).fetchall()
    return [{"tool": tool, "state": state, "at": started} for tool, state, started in rows]


def log_errors(log_file: Path, now: float, keep: int = 5) -> tuple[int, list[str]]:
    """How many ERROR lines in the last 24 h, and the last few (first line of each)."""
    if not log_file.is_file():
        return 0, []
    since = datetime.fromtimestamp(now) - timedelta(days=1)
    found = []
    with open(log_file, encoding="utf-8", errors="replace") as lines:
        for line in lines:
            match = LOG_LINE.match(line)
            if match and datetime.strptime(match.group(1), "%Y-%m-%d %H:%M:%S") >= since:
                found.append(f"{match.group(1)[11:16]} {match.group(3)[:140]}")
    return len(found), found[-keep:]


def sizes(db_path: Path, plugin_dir: Path) -> float:
    """Megabytes of all databases (WAL files included)."""
    files = [*db_path.parent.glob(db_path.name + "*"), *plugin_dir.glob("*.db*")]
    return round(sum(file.stat().st_size for file in files if file.is_file()) / 1e6, 1)


def report(db, settings, *, db_path: Path, plugin_dir: Path, log_file: Path,
           approvals: list[dict], plugins: list[tuple], problems: list, now: float | None = None) -> dict:
    """Everything the health view shows. plugins: (name, status, error) for every plugin."""
    now = now or time.time()
    day_start = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0).timestamp()
    month_start = datetime.fromtimestamp(now).replace(day=1, hour=0, minute=0, second=0).timestamp()
    free = shutil.disk_usage(db_path.parent).free / 1e9
    errors, last_errors = log_errors(log_file, now)
    backup_at = last_backup(folder_of(settings))
    speed = {row["name"]: row for row in turn_report(db, 100)}
    return {
        "loops": loop_health(now),
        "approvals": [{"summary": a["summary"], "source": a["source"]} for a in approvals],
        "unsure": unsure_actions(db, now),
        "plugins": [{"name": name, "status": status, "error": error}
                    for name, status, error in plugins if status not in ("loaded", "disabled")]
        + [{"name": "", "status": "problem", "error": str(problem)} for problem in problems],
        "speed": {name: (row["p50"], row["p90"]) for name, row in speed.items() if row["count"]},
        "spend_today": round(sum(spend_since(db, day_start).values()), 2),
        "spend_month": round(sum(spend_since(db, month_start).values()), 2),
        "disk_free_gb": round(free, 1),
        "databases_mb": sizes(db_path, plugin_dir),
        "last_backup": backup_at,
        "backups_on": bool(settings.get("backups_on")),
        "errors_24h": errors,
        "last_errors": last_errors,
    }


def worries(found: dict, now: float | None = None) -> list[str]:
    """The things that need the user, in words; empty when all is well."""
    now = now or time.time()
    said = [f"The {loop['name']} loop isn't running." for loop in found["loops"] if not loop["alive"]]
    said += [f"{a['tool']} may or may not have run." for a in found["unsure"]]
    said += [f"{p['name'] or 'A plugin'}: {p['error'] or p['status']}" for p in found["plugins"]]
    if found["disk_free_gb"] < LOW_DISK_GB:
        said.append(f"Only {found['disk_free_gb']} GB free on the disk.")
    if found["backups_on"] and (not found["last_backup"] or now - found["last_backup"] > 2 * DAY):
        said.append("No backup in the last two days.")
    if found["errors_24h"] >= 20:
        said.append(f"{found['errors_24h']} errors in the log today.")
    return said


def markdown(found: dict, now: float | None = None) -> str:
    """The spoken summary, then (after ---) the tables for the window."""
    now = now or time.time()
    worry = worries(found, now)
    spoken = ("All good." if not worry else
              f"{len(worry)} thing{'s' if len(worry) > 1 else ''} need{'s' if len(worry) == 1 else ''} "
              f"a look: {worry[0]}")
    lines = [spoken, "---", "| Check | State |", "|---|---|"]
    alive = sum(loop["alive"] for loop in found["loops"])
    lines.append(f"| Background loops | {alive} of {len(found['loops'])} running |")
    lines.append(f"| Waiting for your yes | {len(found['approvals'])} |")
    lines.append(f"| Actions unsure (7 days) | {len(found['unsure'])} |")
    lines.append(f"| Plugins with problems | {len(found['plugins'])} |")
    for name, (p50, p90) in found["speed"].items():
        lines.append(f"| {name} | p50 {p50} ms, p90 {p90} ms |")
    lines.append(f"| Spent today / this month | ${found['spend_today']:.2f} / ${found['spend_month']:.2f} |")
    lines.append(f"| Disk free | {found['disk_free_gb']} GB |")
    lines.append(f"| Databases | {found['databases_mb']} MB |")
    backup = (datetime.fromtimestamp(found["last_backup"]).strftime("%d %b %H:%M") if found["last_backup"]
              else ("never" if found["backups_on"] else "off"))
    lines.append(f"| Last backup | {backup} |")
    lines.append(f"| Errors in the log (24 h) | {found['errors_24h']} |")
    if worry:
        lines += ["", "**Needs a look**", *[f"- {item}" for item in worry]]
    if found["last_errors"]:
        lines += ["", "**Last errors**", *[f"- `{line}`" for line in found["last_errors"]]]
    return "\n".join(lines)
