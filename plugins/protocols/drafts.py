"""Making a protocol from a sentence ("every weekday at 8, tell me the weather and open
Outlook"): one Claude call writes a draft in the protocol format, and our code checks it like
any other save. Nothing here saves: the user sees the draft on the yes card and says yes.

Drafts never click, type, press keys or call n8n: those need a spot or an address the user
shows on the Protocols page. Tools must be Jarvis's own, by their full names.
"""
import json
import re

from plugins.protocols import triggers
from plugins.protocols.hands import CantDo
from plugins.protocols.steps import (
    HANDS,
    MAX_STEPS,
    NOT_A_STEP,
    STEP_ANYWAY,
    check_names,
    clean_steps,
    count,
    flat,
)

MODEL = "claude-haiku-5-5"
MAX_TOKENS = 2500
NOT_IN_DRAFTS = HANDS | {"n8n"}
JSON_BLOCK = re.compile(r"\{.*\}", re.DOTALL)
SYSTEM = """You turn the user's request into a Jarvis protocol: a saved list of steps their \
assistant runs by voice, at a time of day or when something happens. Answer with one JSON \
object only, no other text:

{"name": "one to three words", "on_error": "skip_and_report" or "stop",
 "triggers": [...], "steps": [...]}

Triggers (the name always starts it by voice too, so leave voice out unless the user names \
other sentences):
- {"kind": "voice", "phrases": ["start my day"]} (two words or more each)
- {"kind": "schedule", "at": "HH:MM", "days": ["mon", ...] or "weekdays" or "weekends" or \
"every day", "catch_up": "run_late:180" or "skip_and_tell" or "skip_silently"}
- {"kind": "event", "source": one of SOURCES, "match": {field: value}} (text matches when \
contained; minutes_before means at most that many minutes before)

Steps (each has "do"; any step may have "on_error": "stop" | "skip" | "ask" | "retry:1"):
- {"do": "tool", "tool": "<full tool name from TOOLS>", "args": {...}, "save_as": "name"}
- {"do": "say", "text": "Good morning. {plan}"}
- {"do": "ai", "prompt": "Make a plan from {events}", "save_as": "plan", "max_cost": 0.05}
- {"do": "if", "test": "contains(mail, 'exam')", "then": [steps], "else": [steps]}
  (tests: names, numbers, 'text', == != < > <= >=, and/or/not, len(x), contains(x, 'y'))
- {"do": "parallel", "steps": [tool or ai steps]}
- {"do": "check", "test": "...", "else": "stop" or "tell"}
- {"do": "wait", "seconds": 5}, {"do": "wait_until", "time": "17:30"}
- {"do": "ask_user", "question": "...", "save_as": "answer"} (answer is "yes" or "no")
- {"do": "open_app", "name": "Outlook"}, {"do": "open_site", "url": "https://..."},
  {"do": "switch", "name": "Chrome"}, {"do": "volume", "level": 30},
  {"do": "music", "action": "play|pause|next|previous"}, {"do": "song", "query": "lofi"}
- {"do": "run_protocol", "name": "..."}, {"do": "start_job", "goal": "..."}

{name} puts a saved value into text: a step's save_as, {now} (date and time) and for events \
{event_<field>} (email also gives event_id and event_preview; calendar event_start). Never use \
clicks, typing, key presses or n8n: say in "note" that the user records those on the \
Protocols page. Use only tools from TOOLS, with their arguments. Keep it short: what the user \
asked, nothing more. You may add "note": "one sentence for the user"."""


def prompt_for(request: str, tools: dict, other_names: list[str]) -> str:
    """The user's request, with the tools a step can use and the protocols already saved."""
    lines = [f"- {name}: {first_sentence(tool.description)} Arguments: "
             f"{', '.join(tool.input_schema.get('properties', {})) or 'none'}."
             for name, tool in sorted(tools.items())]
    sources = "; ".join(f"{source} ({', '.join(fields)})"
                        for source, fields in triggers.SOURCES.items())
    return (f"SOURCES: {sources}\n\nTOOLS:\n" + "\n".join(lines)
            + f"\n\nProtocols already saved: {', '.join(other_names) or 'none'}"
            + f"\n\nThe user's request:\n{request}")


def first_sentence(text: str) -> str:
    sentence = re.split(r"(?<=[.!?])\s", " ".join(str(text).split()), maxsplit=1)[0]
    return sentence[:160]


def step_tools(all_tools: dict) -> dict:
    """The tools a draft may use."""
    return {name: tool for name, tool in all_tools.items()
            if not name.startswith(NOT_A_STEP) or name in STEP_ANYWAY}


def parse(reply: str) -> dict:
    """The JSON object in Claude's answer. CantDo when there is none."""
    found = JSON_BLOCK.search(reply or "")
    try:
        draft = json.loads(found[0]) if found else None
    except ValueError:
        draft = None
    if not isinstance(draft, dict):
        raise CantDo("The draft wasn't in the protocol format.")
    return draft


def check(draft: dict, tools: set[str]) -> dict:
    """The draft as it would be saved: name, steps, triggers, on_error, note. CantDo says
    what is wrong, in words Claude can fix in a second try."""
    name = " ".join(str(draft.get("name") or "").lower().replace("protocol", " ").split())
    if not name or len(name) > 40:
        raise CantDo("Give it a short name.")
    steps = clean_steps(draft.get("steps") or [])
    if not steps:
        raise CantDo("Add at least one step.")
    if count(steps) > MAX_STEPS:
        raise CantDo(f"A protocol has at most {MAX_STEPS} steps.")
    for step in flat(steps):
        if step["do"] in NOT_IN_DRAFTS:
            raise CantDo("Clicks, typing, keys and n8n can't be in a draft: the user adds "
                         "them on the Protocols page.")
        if step["do"] == "tool" and step["tool"] not in tools:
            raise CantDo(f"{step['tool']} isn't one of Jarvis's tools.")
    found = triggers.clean_triggers(draft.get("triggers") or [], name)
    check_names(steps, triggers.EVENT_NAMES | {"now"})
    on_error = draft.get("on_error") if draft.get("on_error") in ("stop", "skip_and_report") \
        else "skip_and_report"
    return {"name": name, "steps": steps, "triggers": found, "on_error": on_error,
            "note": " ".join(str(draft.get("note") or "").split())[:300]}
