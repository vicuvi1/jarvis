"""Observe -> Learn closed loop for Growth 2.0.

Computes the user-facing Pulse metrics from local turn history and proposes
safe, reversible, 1-click learning rules (custom words, voice speed, aliases)
with exact previous-value snapshots for instant Undo.
"""
from __future__ import annotations

import re
import sqlite3
import statistics
import time

from core.latency import useful_result
from core.settings import Settings
from plugins.growth import voice_health
from voice.speech_plan import order_of

LEARNED_SETTING = "growth_learned_rules"
PROPER_NOUN = re.compile(r"\b([A-ZĂÂÎȘȚŞŢ][a-zA-ZăâîșțşţĂÂÎȘȚŞŢ0-9_-]{2,})\b")
COMMON_STARTERS = {
    "Deschide", "Caută", "Cauta", "Verifică", "Verifica", "Spune", "Pune", "Pornește", "Arată", "Trimite",
    "The", "This", "That", "What", "When", "Where", "Which", "Who", "Why", "How",
    "Can", "Could", "Would", "Should", "Will", "Please", "Hey", "Jarvis", "Open",
    "Close", "Start", "Stop", "Show", "Tell", "Find", "Check", "Make", "Send",
    "Turn", "Play", "Pause", "Set", "Add", "Create", "Delete", "Remove", "Update",
    "Yes", "No", "Okay", "Thanks", "Thank", "Hello", "Good", "Morning", "Evening",
}
KNOWN = {  # capital letters, but every recogniser knows them
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday", "January", "February", "March", "April",
    "May", "June", "July", "August", "September", "October", "November", "December", "Christmas", "Easter",
    "English", "Romanian", "French", "German", "Spanish", "Italian",
}
SENTENCE_START = re.compile(r"(?:^|[.!?…:]\s)[\s\"'„“”‘’(-]*$")


def frequent_names(texts: list[str]) -> list[str]:
    """The names said in two or more of these texts, the most frequent first. A word that only ever begins
    a sentence, or is also written with a small letter, has its capital from its place and is no name."""
    counts, shown, inside, small = {}, {}, set(), set()
    for text in texts:
        small.update(re.findall(r"\b[a-zăâîșțşţ][\w-]*", text))
        for key, match in {found[1].lower(): found for found in PROPER_NOUN.finditer(text)}.items():
            if match[1] in COMMON_STARTERS or match[1] in KNOWN:
                continue
            counts[key] = counts.get(key, 0) + 1
            shown.setdefault(key, match[1])
        inside.update(found[1].lower() for found in PROPER_NOUN.finditer(text) if not SENTENCE_START.search(text[:found.start()]))
    names = [key for key in counts if counts[key] >= 2 and key in inside and key not in small]
    return [shown[key] for key in sorted(names, key=lambda key: -counts[key])]


def _table_columns(db: sqlite3.Connection, table: str) -> set[str]:
    try:
        rows = db.execute(f"PRAGMA table_info({table})").fetchall()
        return {r[1] for r in rows}
    except sqlite3.Error:
        return set()


def pulse_metrics(db: sqlite3.Connection, days: int = 7, now: float | None = None) -> dict:
    """Compute user-facing health metrics over the last `days` days."""
    now = time.time() if now is None else now
    since = now - days * 86400
    empty_tail = {"p95_voice_ms": None, "p95_interrupt_ms": None, "voice_samples": 0, "interrupt_samples": 0}
    cols = _table_columns(db, "turns")
    if not cols:
        return {
            "days": days,
            "total_turns": 0,
            "understood_pct": None,
            "median_answer_ms": None, **empty_tail,
            "tasks_ok_pct": None,
            "clean_interrupts_pct": None,
            "echo_caught": 0,
        }

    time_col = "ts" if "ts" in cols else ("created_at" if "created_at" in cols else ("at" if "at" in cols else None))
    select_cols = [c for c in ("how", "answered_by", "rating", "audio_ms", "interrupt_ms", "answer_ms",
                              "answer_output_ms", "output_ms", "endpoint_ms", "filler_ms") if c in cols]
    if not select_cols:
        return {
            "days": days,
            "total_turns": 0,
            "understood_pct": None,
            "median_answer_ms": None, **empty_tail,
            "tasks_ok_pct": None,
            "clean_interrupts_pct": None,
            "echo_caught": 0,
        }

    query = f"SELECT {', '.join(select_cols)} FROM turns"
    params: list = []
    where = ["COALESCE(text_kept, 1)=1"] if "text_kept" in cols else []
    if "how" in cols:
        where.append("COALESCE(how, '') != 'jarvis'")  # what a plugin asked by itself nobody waited for
    if time_col:
        where.append(f"{time_col} >= ?")
        params.append(since)
    if where:
        query += " WHERE " + " AND ".join(where)

    try:
        rows = db.execute(query, params).fetchall()
    except sqlite3.Error:
        rows = []

    idx = {c: i for i, c in enumerate(select_cols)}
    total = len(rows)
    understood = 0
    answer_latencies: list[int] = []
    voice, interruptions = [], []
    rated = 0
    interrupts_total = 0
    interrupts_clean = 0
    echo_caught = 0

    for row in rows:
        ans_by = row[idx["answered_by"]] if "answered_by" in idx else None
        rating = row[idx["rating"]] if "rating" in idx else None
        if ans_by == "echo":
            echo_caught += 1
        elif ans_by not in ("quiet", "backchannel", "noise", "joined", "phone") and rating in (-1, 1):
            rated += 1
            understood += int(rating == 1)

        timing = useful_result({"answered_by": ans_by, **dict(zip(select_cols, row, strict=True))})
        if timing["ms"] is not None:
            answer_latencies.append(timing["ms"])
            if (timing["start"] == "speech_end" and timing["end"] == "written"
                    and ("how" not in idx or row[idx["how"]] == "voice")):
                voice.append(timing["ms"])

        ims = row[idx["interrupt_ms"]] if "interrupt_ms" in idx else None
        if isinstance(ims, (int, float)) and ims >= 0:
            interruptions.append(ims)
            interrupts_total += 1
            if ims <= 400:
                interrupts_clean += 1

    def p95(values):
        return sorted(values)[-1 - len(values) // 20] if len(values) >= 20 else None

    return {
        "days": days,
        "total_turns": total,
        "understood_pct": round(100 * understood / rated) if rated else None,
        "median_answer_ms": int(statistics.median(answer_latencies)) if answer_latencies else None,
        "tasks_ok_pct": None,
        "p95_voice_ms": p95(voice), "p95_interrupt_ms": p95(interruptions),
        "voice_samples": len(voice), "interrupt_samples": len(interruptions),
        "clean_interrupts_pct": round(100 * interrupts_clean / interrupts_total) if interrupts_total else None,
        "echo_caught": echo_caught,
    }


def _existing_custom_words(settings: Settings) -> set[str]:
    raw = settings.get("custom_words") or ""
    return {w.strip().lower() for w in re.split(r"[,\n]+", str(raw)) if w.strip()}


def learned_rules(settings: Settings) -> list[dict]:
    """Return all user-approved learning rules currently stored in settings."""
    saved = settings.get(LEARNED_SETTING)
    return list(saved) if isinstance(saved, list) else []


def refusals(rule: dict) -> list[str]:
    """The keys of what the owner says no to with "Never suggest": each name, or the one setting."""
    words = rule["payload"].get("words")
    return [f"learn:word:{word.lower()}" for word in words] if words else [f"learn:{rule['id']}"]


def propose_rules(db: sqlite3.Connection, settings: Settings, now=None, refused=lambda key: False) -> list[dict]:
    """Generate safe, reversible 1-click improvement proposals from recent local data. refused(key): the owner
    said never to it (`refusals`)."""
    proposals: list[dict] = []
    active_ids = {r.get("id") for r in learned_rules(settings)}

    # 1. Voice speed proposal when edge_rate is still at +0% or slower
    rate = str(settings.get("edge_rate") or "+10%").strip()
    m = re.fullmatch(r"([+-]?)(\d+)%", rate)
    rate_num = int(m.group(2)) * (-1 if m and m.group(1) == "-" else 1) if m else 0
    order = order_of({key: settings.get(key) for key in ("voice_order", "tts_engine")})
    trial = settings.get(voice_health.TRIAL) or {}
    watching = trial.get("status") == "watching"
    failed = trial.get("rule", voice_health.SPEED) if trial.get("status") == "rolled back" else None
    if (not watching and failed != voice_health.CLAUSE and voice_health.CLAUSE not in active_ids
            and settings.get("speech_chunking") == "current"):
        now = time.time() if now is None else now
        baseline = voice_health.baseline(voice_health.recent(db, now), now, voice_health.CLAUSE)
        if baseline.get("before", 0) >= 600 and baseline["group"][-1] in order:
            proposals.append({
                "id": voice_health.CLAUSE, "kind": "first_clause",
                "title": "Start speaking after the first clause",
                "reason": f"Across 20 matching replies, the median wait from the first answer text to speaker output was {baseline['before']} ms. Try speaking before the full reply is ready.",
                "payload": {"setting": "speech_chunking", "value": "first_clause"},
            })
    if (not watching and failed != voice_health.SPEED and "edge" in order and rate_num < 10
            and voice_health.SPEED not in active_ids):
        proposals.append({
            "id": "voice_speed_10",
            "kind": "voice_speed",
            "title": "Set Microsoft Edge speech to +10%",
            "reason": f"Your voice rate is currently {rate}. This shortens spoken replies when Edge is used. It does not speed up the model.",
            "payload": {"setting": "edge_rate", "value": "+10%"},
        })

    # 2. Repeated proper nouns in recent turns that aren't in custom_words yet
    cols = _table_columns(db, "turns")
    if "text" in cols:
        try:
            kept = " AND COALESCE(text_kept, 1)=1" if "text_kept" in cols else ""
            own = " AND COALESCE(how, '') != 'jarvis'" if "how" in cols else ""
            rows = db.execute("SELECT text FROM turns WHERE text IS NOT NULL" + kept + own + " ORDER BY rowid DESC LIMIT 120").fetchall()
        except sqlite3.Error:
            rows = []
        existing = _existing_custom_words(settings)
        frequent = [word for word in frequent_names([str(text) for (text,) in rows])
                    if word.lower() not in existing and not refused(f"learn:word:{word.lower()}")][:4]
        if frequent:
            rule_id = "vocab_" + "_".join(w.lower() for w in frequent[:2])
            if rule_id not in active_ids:
                proposals.append({
                    "id": rule_id,
                    "kind": "vocabulary",
                    "title": f"Teach Jarvis your frequent names: {', '.join(frequent)}",
                    "reason": "These names appeared repeatedly in your recent turns and aren't in your custom words yet.",
                    "payload": {"words": frequent},
                })

    return [rule for rule in proposals if rule["kind"] == "vocabulary" or not refused(refusals(rule)[0])]


def apply_rule(settings: Settings, rule: dict, now: float | None = None) -> dict:
    """Apply a proposed learning rule and store its exact rollback snapshot."""
    now = time.time() if now is None else now
    rules = learned_rules(settings)
    rule_id = str(rule.get("id") or "")
    if not rule_id:
        raise ValueError("Missing rule id.")
    if any(r.get("id") == rule_id for r in rules):
        return {"applied": False, "already": True, "learned": rules}

    kind = rule.get("kind")
    payload = rule.get("payload") or {}
    if kind in ("voice_speed", "first_clause"):
        key = payload.get("setting", "edge_rate")
        if (key, payload.get("value")) != (("edge_rate", "+10%") if kind == "voice_speed" else ("speech_chunking", "first_clause")):
            raise ValueError("Unsupported setting key.")
        previous = settings.get(key)
        settings.set(key, str(payload["value"]))
        record = {
            "id": rule_id,
            "kind": kind,
            "title": str(rule.get("title") or f"Voice rate {payload['value']}"),
            "applied_at": now,
            "previous": previous,
            "value": str(payload["value"]),
        }
    elif kind == "vocabulary":
        words = [str(w).strip() for w in (payload.get("words") or []) if str(w).strip()]
        if not words:
            raise ValueError("No words to add.")
        previous = settings.get("custom_words") or ""
        existing = _existing_custom_words(settings)
        to_add = [w for w in words if w.lower() not in existing]
        updated = ", ".join([p for p in [str(previous).strip(), *to_add] if p])
        settings.set("custom_words", updated)
        record = {
            "id": rule_id,
            "kind": kind,
            "title": str(rule.get("title") or f"Added {', '.join(words)}"),
            "applied_at": now,
            "previous": previous,
            "words": to_add,
        }
    else:
        raise ValueError(f"Unsupported rule kind: {kind}")

    rules.insert(0, record)
    settings.set(LEARNED_SETTING, rules[:50])
    return {"applied": True, "record": record, "learned": rules[:50]}


def undo_rule(settings: Settings, rule_id: str) -> dict:
    """Revert a previously applied learning rule to its exact prior value."""
    rules = learned_rules(settings)
    target = next((r for r in rules if r.get("id") == rule_id), None)
    if not target:
        return {"undone": False, "learned": rules}

    kind = target.get("kind")
    if kind in ("voice_speed", "first_clause"):
        key = "edge_rate" if kind == "voice_speed" else "speech_chunking"
        if settings.get(key) == target.get("value"):
            settings.set(key, target["previous"])
    elif kind == "vocabulary":
        words = set(target.get("words", []))
        previous = target.get("previous", "")
        current = settings.get("custom_words") or ""
        expected = ", ".join(p for p in [previous.strip(), *target.get("words", [])] if p)
        if current == expected:
            settings.set("custom_words", previous)
        else:
            # Keep names added by the owner or by later learning rules.
            remaining_words = [w.strip() for w in re.split(r"[,\n]+", current) if w.strip() and w.strip() not in words]
            settings.set("custom_words", ", ".join(remaining_words))

    remaining = [r for r in rules if r.get("id") != rule_id]
    settings.set(LEARNED_SETTING, remaining)
    return {"undone": True, "learned": remaining}
