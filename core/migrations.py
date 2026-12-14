"""Schema versions: each part of Jarvis (the core database, a plugin) lists its changes in
order, and only the ones a database hasn't had yet run, once, in order. Table schema_version
keeps how far each part is. Steps written for databases from before versions existed check
for themselves (a column already there is skipped), so old databases catch up safely."""
from collections.abc import Callable

Step = Callable[[object], None]


def version(db, component: str) -> int:
    db.execute("CREATE TABLE IF NOT EXISTS schema_version (component TEXT PRIMARY KEY, version INTEGER)")
    row = db.execute("SELECT version FROM schema_version WHERE component=?", (component,)).fetchone()
    return row[0] if row else 0


def migrate(db, component: str, steps: list[Step]) -> int:
    """Runs the steps after the stored version; returns the new version."""
    done = version(db, component)
    for number, step in enumerate(steps, start=1):
        if number <= done:
            continue
        step(db)
        db.execute("INSERT INTO schema_version VALUES (?, ?) ON CONFLICT(component) "
                   "DO UPDATE SET version=excluded.version", (component, number))
    return max(done, len(steps))


def has_column(db, table: str, column: str) -> bool:
    return column in {row[1] for row in db.execute(f"PRAGMA table_info({table})")}


def add_column(db, table: str, column: str, kind: str):
    if not has_column(db, table, column):
        db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
