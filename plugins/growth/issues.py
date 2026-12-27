"""What can go wrong, where, and what the user said about it on the phone (round 3, brief 09).

An issue is a code (CODES) at a source (SOURCES): "slow" at "phone_turns". Both are fixed names, so a
decision the user made about one ("Never suggest") survives any change of the words on the screen.

Phone feedback is optional and off until the user switches it on in the Growth room. The phone app
plugin then tells Growth, on bus topic "phone_feedback", each time a phone answer is complete
("answered") and each time the user tags one ("add", "undo"). Growth keeps the kind of answer and the
tag, never words: a row lives exactly as long as its turn in the talk log has its text.
"""
import hashlib

from core import build

# What the user can tag on the phone → the issue it counts as.
FEEDBACK = {"too_slow": "slow", "misheard": "misheard", "wrong_voice": "wrong_voice", "cut_off": "cut_off"}
FEEDBACK_NAMES = {"too_slow": "Too slow", "misheard": "Misheard me", "wrong_voice": "Wrong voice",
                  "cut_off": "Answer was cut off"}
# The talk log's own marks (core/turns.py find_problems, core/mistakes.py) → the issue they count as.
KINDS = {"Slow": "slow", "Cut off": "cut_off", "Nothing understood": "not_understood", "Error": "error",
         "No answer": "no_answer", "Action failed": "action_failed", "Kept talking": "kept_talking",
         "Couldn't do it": "could_not", "You corrected it": "corrected", "You repeated it": "repeated",
         "Could be instant": "shortcut", "Idea": "idea"}
# "{source} ... on 6 of 24 replies". One place for the words, so they can be translated.
CODES = {"slow": "was slow", "misheard": "misheard you", "wrong_voice": "used the wrong voice",
         "cut_off": "was cut off", "not_understood": "understood nothing", "error": "ran into an error",
         "no_answer": "gave no answer", "action_failed": "had an action fail", "kept_talking": "kept talking",
         "could_not": "couldn't do it", "corrected": "was corrected by you", "repeated": "made you repeat yourself",
         "setup": "needs setting up", "shortcut": "could have been instant"}
SOURCES = {"phone_live": "A live call", "phone_turns": "Taking turns", "phone_note": "A voice message",
           "phone_chat": "Typing on the phone", "phone": "The phone", "desk_key": "The talk key",
           "desk_wake": "Saying “Jarvis”", "desk_typed": "Typing at the PC", "other": "Another way in"}
HOW = {"key": "desk_key", "voice": "desk_wake", "typed": "desk_typed", "phone": "phone"}
PHONE_ROUTES = ("phone_live", "phone_turns", "phone_note", "phone_chat")
KEPT_DAYS = 90  # like the talk log's own words
MATCH_SECS = 5  # a phone question's turn begins this long before the phone app saw it, at most
NO_HISTORY = "Feedback needs the talk log: this answer has no saved turn."
OFF = "Feedback from the phone is off. Switch it on in the Growth room at the PC."


def create(store):
    store.executescript("""
        CREATE TABLE IF NOT EXISTS collecting (id INTEGER PRIMARY KEY CHECK(id=1), phone INTEGER);
        INSERT OR IGNORE INTO collecting VALUES (1, 0);
        CREATE TABLE IF NOT EXISTS answers (
            answer TEXT PRIMARY KEY, ts REAL, device INTEGER, source TEXT, build TEXT, turn_id INTEGER);
        CREATE TABLE IF NOT EXISTS feedback (
            answer TEXT, tag TEXT, ts REAL, device INTEGER, PRIMARY KEY (answer, tag));
    """)


def collecting(store) -> bool:
    return bool(store.execute("SELECT phone FROM collecting").fetchone()[0])


def stable_key(code: str, source: str, detail: str = "") -> str:
    """The name a decision is saved under: the issue's code and source, never its words."""
    return hashlib.sha256(f"issue:{code}:{source}:{detail}".encode()).hexdigest()


def source_of(how: str, route: str | None) -> str:
    return route if route in PHONE_ROUTES else HOW.get(how, "other")


def sentence(code: str, source: str, affected: int, eligible: int) -> str:
    """ "Taking turns was slow on 6 of 24 replies." """
    where = SOURCES.get(source, SOURCES["other"])
    if not eligible:
        return f"{where} {CODES[code]} {affected} time{'' if affected == 1 else 's'}."
    return f"{where} {CODES[code]} on {affected} of {eligible} repl{'y' if eligible == 1 else 'ies'}."


def turn_of(db, store, asked: float, done: float):
    """The talk log's turn for a phone question asked and answered between these moments: the
    newest phone turn of that time. None when it keeps no words (no talk log, private) or
    already belongs to another answer."""
    row = db.execute("SELECT id, COALESCE(text_kept,1) FROM turns WHERE how='phone' AND ts>=? AND ts<=? "
                     "ORDER BY ts DESC, id DESC LIMIT 1", (asked - MATCH_SECS, done + 1)).fetchone()
    if not row or not row[1] or store.execute("SELECT 1 FROM answers WHERE turn_id=?", (row[0],)).fetchone():
        return None
    return row[0]


def take(db, store, event: dict, now: float):
    """One message from the phone app plugin. Fills event["ok"], and event["error"] when it is
    refused; event["given"] is what this answer is tagged with now. The caller has checked the
    device and the reference; here the answer must be known, and the tag one of FEEDBACK."""
    do, answer = event.get("do"), event.get("answer")
    if do == "forget":
        forget_device(store, event.get("device"))
        event["ok"] = True
        return
    if not collecting(store):
        event["ok"], event["error"] = False, OFF
        return
    if do == "answered":
        source, turn = event.get("source"), turn_of(db, store, event.get("asked") or now, now)
        if source in PHONE_ROUTES and isinstance(answer, str) and turn is not None:
            store.execute("INSERT OR IGNORE INTO answers VALUES (?, ?, ?, ?, ?, ?)",
                          (answer, now, event.get("device"), source, build.build_id(), turn))
        event["ok"] = turn is not None
        return
    known = store.execute("SELECT device, turn_id FROM answers WHERE answer=?", (answer,)).fetchone()
    if not known or known[0] != event.get("device") or not kept(db, known[1]):
        event["ok"], event["error"] = False, NO_HISTORY
        return
    tag = event.get("tag")
    if do == "add" and tag in FEEDBACK:
        store.execute("INSERT OR IGNORE INTO feedback VALUES (?, ?, ?, ?)", (answer, tag, now, known[0]))
    elif do == "undo" and tag in FEEDBACK:
        store.execute("DELETE FROM feedback WHERE answer=? AND tag=?", (answer, tag))
    elif do != "state":
        event["ok"], event["error"] = False, "Choose one of the four."
        return
    event["ok"] = True
    event["given"] = [one for one, in store.execute("SELECT tag FROM feedback WHERE answer=? ORDER BY ts", (answer,))]


def kept(db, turn_id) -> bool:
    return bool(db.execute("SELECT 1 FROM turns WHERE id=? AND COALESCE(text_kept,1)=1", (turn_id,)).fetchone())


def forget_device(store, device):
    """A phone that was unpaired takes its answers and tags with it; None: every phone."""
    where, values = ("", ()) if device is None else (" WHERE device=?", (device,))
    store.execute(f"DELETE FROM feedback{where}", values)
    store.execute(f"DELETE FROM answers{where}", values)


def tidy(db, store, now: float):
    """Drops what its turn no longer backs (deleted, or its words cleared) and what is older than
    the talk log keeps words. Run with every check, so nothing outlives the talk log."""
    old = now - KEPT_DAYS * 86400
    gone = [answer for answer, turn, ts in store.execute("SELECT answer, turn_id, ts FROM answers")
            if ts < old or not kept(db, turn)]
    for answer in gone:
        store.execute("DELETE FROM feedback WHERE answer=?", (answer,))
        store.execute("DELETE FROM answers WHERE answer=?", (answer,))
    store.execute("DELETE FROM feedback WHERE answer NOT IN (SELECT answer FROM answers)")


def routes(store) -> dict:
    """turn id → the way that phone answer went (PHONE_ROUTES)."""
    return dict(store.execute("SELECT turn_id, source FROM answers"))


def reported(store) -> dict:
    """turn id → the issues the user tagged that answer with."""
    found = {}
    for turn, tag in store.execute("SELECT a.turn_id, f.tag FROM feedback f JOIN answers a ON a.answer=f.answer"):
        found.setdefault(turn, set()).add(FEEDBACK[tag])
    return found
