"""Rank open mistakes on demand. Only opaque dismissal keys go into the plugin database."""
import hashlib
import re

from core import build, latency, mistakes
from plugins.growth.report import WEEK

WEIGHT = {"Error": 5, "Action failed": 5, "No answer": 4, mistakes.CORRECTED: 4,
          "Cut off": 3, "Couldn't do it": 3, "Slow": 2, mistakes.IDEA: 5}
SUGGEST = {
    "Error": "Check what interrupted these requests",
    "No answer": "Find out why these requests got no reply",
    "Nothing understood": "Check the microphone and background noise",
    "Cut off": "Check whether Jarvis waits long enough for you",
    "Kept talking": "Stop speaking when asked",
    "Couldn't do it": "Check for a missing skill or unclear request",
    mistakes.CORRECTED: "Review corrections for a possible lesson",
    mistakes.REPEATED: "Check why you had to repeat yourself",
}
SETUP = re.compile(r"\b(not connected|isn't connected|connect your|not set up|isn't set up|"
                   r"set up your|set your city|sign in to)\b", re.IGNORECASE)
SERVICES = ("Google", "Gmail", "timetable", "calendar", "weather", "Notion", "Telegram")


def describe(row):
    kind = row["kind"]
    if kind == mistakes.IDEA:
        return row["detail"], "Saved idea"
    if kind == "Slow":
        info = latency.breakdown(row)
        parts = [p for p in info["parts"] if p["ms"] is not None] if info else []
        longest = max(parts, key=lambda p: p["ms"], default=None)
        if longest and longest["state"] == "measured":
            return f"Reduce time spent {longest['label']}", "Slow reply"
        return "Measure where slow replies lose time", "Slow reply"
    if kind == "Action failed":
        tool = row["detail"].split(":", 1)[0].replace("__", " · ").replace("_", " ")
        return f"Check failures in {tool}", kind
    if kind == mistakes.COULD_BE_INSTANT:
        tool = row["detail"].removeprefix("Claude only had to call ").split(".")[0]
        return f"Try a shortcut for {tool.replace('__', ' · ').replace('_', ' ')}", kind
    if kind == "Couldn't do it" and SETUP.search((row["reply"] or "").replace("’", "'")):
        reply = row["reply"].lower()
        service = next((s for s in SERVICES if s.lower() in reply), "the connection")
        return f"Check setup for {service}", "Setup"
    return SUGGEST.get(kind, kind), kind


def ranked(db, store, end, duplicates, now):
    hidden = {key for key, in store.execute("SELECT key FROM ideas WHERE until IS NULL OR until > ?", (now,))}
    fields = ["m.turn_id", "m.kind", "m.detail", "t.text", "t.reply", "t.build",
              "t.route", "t.answered_by", "t.how", "t.endpoint_ms", "t.router_ms",
              "t.stt_ms", "t.llm_ms", "t.audio_ms", "t.output_ms", "t.answer_output_ms",
              *(f"t.{name}_ms" for name in latency.NEW_TURN_MARKERS)]
    rows = db.execute(
        f"SELECT {', '.join(fields)} FROM mistakes m LEFT JOIN turns t ON t.id=m.turn_id "
        "WHERE m.reviewed IS NULL AND ((m.kind=? AND m.turn_id IS NULL) OR "
        "(t.reviewed IS NULL AND COALESCE(t.text_kept,1)=1 AND t.how!='jarvis' "
        "AND t.ts>=? AND t.ts<?)) ORDER BY m.ts DESC, m.id DESC",
        (mistakes.IDEA, end - WEEK, end))
    keys = [field.split(".")[1] for field in fields]
    groups = {}
    current = build.build_id()
    for values in rows:
        row = dict(zip(keys, values, strict=True))
        if row["turn_id"] in duplicates:
            continue
        title, category = describe(row)
        identity = " ".join(title.casefold().split()).rstrip(".!?")
        key = hashlib.sha256(f"{category}:{identity}".encode()).hexdigest()
        if key in hidden:
            continue
        group = groups.setdefault(key, {
            "key": key, "title": title, "category": category, "count": 0,
            "current": 0, "examples": [], "score": 0, "turns": set()})
        if row["turn_id"] is not None:
            if row["turn_id"] in group["turns"]:
                continue
            group["turns"].add(row["turn_id"])
        group["count"] += 1
        group["score"] += WEIGHT.get(row["kind"], 1)
        if current != "unknown" and row["build"] == current:
            group["current"] += 1
        if row["text"] and len(group["examples"]) < 2:
            group["examples"].append(row["text"][:160])
    eligible = []
    for group in groups.values():
        group.pop("turns")
        if group["count"] >= 3 or group["category"] == "Saved idea":
            eligible.append(group)
    return sorted(eligible, key=lambda g: (not g["current"] and g["category"] != "Saved idea",
                                           -g["score"]))
