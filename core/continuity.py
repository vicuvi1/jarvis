"""Reference-based context for background tasks. Never copy an entire chat into a job."""
from contextvars import ContextVar

# None for ordinary foreground calls. An empty mapping is an unscoped worker.
worker_scope = ContextVar("worker_scope", default=None)


def prepare_pins(db, table):
    if table not in {"items", "memories"}:
        raise ValueError("Invalid memory source")
    db.execute("CREATE TABLE IF NOT EXISTS job_pins (item INTEGER PRIMARY KEY, token TEXT UNIQUE)")
    db.execute(f"CREATE TRIGGER IF NOT EXISTS forget_pin AFTER DELETE ON {table} "
               "BEGIN DELETE FROM job_pins WHERE item=OLD.id; END")


def pin(db, item, enabled):
    if enabled:
        db.execute("INSERT OR IGNORE INTO job_pins VALUES (?,hex(randomblob(16)))", (item,))
    else:
        db.execute("DELETE FROM job_pins WHERE item=?", (item,))


def pinned(db):
    return {r[0] for r in db.execute("SELECT item FROM job_pins")}


class Continuity:
    """Capture identities on submission and resolve only still-authorized text on execution."""

    def __init__(self, manager):
        self.manager = manager

    def loaded(self, name):
        info = self.manager.plugins.get(name)
        return info.plugin if info and info.status == "loaded" else None

    def capture(self):
        if self.manager.private:
            return {}
        scope = {"conversation": self.manager.conversation_id()}
        projects = self.loaded("projects")
        if projects and projects.current:
            project = projects.current
            db = projects.ctx.store
            row = db.execute("SELECT token,name FROM projects WHERE id=?", (project,)).fetchone()
            if row:
                scope.update(project=row[0], name=row[1])
                scope["notes"] = [token for (token,) in db.execute(
                    "SELECT token FROM job_pins JOIN items ON item=id WHERE project=? "
                    "AND kind='note' ORDER BY id DESC LIMIT 8", (project,))]
        memory = self.loaded("memory")
        if memory:
            scope["facts"] = [token for (token,) in memory.ctx.store.execute(
                "SELECT token FROM job_pins ORDER BY item DESC LIMIT 8")]
        return scope

    def resolve(self, scope):
        if self.manager.private:
            return []
        rows = []
        projects = self.loaded("projects")
        if projects and scope.get("project"):
            db = projects.ctx.store
            project = db.execute("SELECT id,name FROM projects WHERE token=?",
                                 (scope["project"],)).fetchone()
            if project:
                rows.append(("Project", project[1]))
                for token in scope.get("notes", []):
                    row = db.execute("SELECT text FROM items JOIN job_pins ON item=id "
                                     "WHERE token=? AND project=? AND kind='note'",
                                     (token, project[0])).fetchone()
                    if row:
                        rows.append(("Project note", row[0][:600]))
        memory = self.loaded("memory")
        if memory:
            for token in scope.get("facts", []):
                row = memory.ctx.store.execute("SELECT text FROM memories JOIN job_pins ON item=id "
                                               "WHERE token=?", (token,)).fetchone()
                if row:
                    rows.append(("Preference", row[0][:300]))
        return rows


def same_scope(left, right):
    if left.get("project") or right.get("project"):
        return bool(left.get("project")) and left["project"] == right.get("project")
    return bool(left.get("conversation")) and left["conversation"] == right.get("conversation")
