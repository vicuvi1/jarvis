"""Ready-made protocols (JSON files in templates/): Morning, End of day, Meeting prep and
Important university email. Adding one saves it as the user's own protocol, which they can
change like any other. A step whose tool isn't there (its plugin is off or missing) is left out
and said; a plugin that is there but not set up (Google not connected) makes its steps skip at
run time, and the report lists them.
"""
import json
from pathlib import Path

from core.work import step_title

FOLDER = Path(__file__).parent / "templates"


def all_templates() -> dict[str, dict]:
    """Every template by its key (the file's name, like "morning")."""
    return {path.stem: json.loads(path.read_text("utf-8")) for path in sorted(FOLDER.glob("*.json"))}


def find(wanted: str) -> tuple[str, dict] | None:
    """ "Morning", "end of day" or "end_of_day" -> (key, template)."""
    said = " ".join(str(wanted).lower().replace("_", " ").split()).removesuffix(" template")
    for key, template in all_templates().items():
        if said in (key.replace("_", " "), template["name"], template["title"].lower()):
            return key, template
    return None


def fit(steps: list[dict], tools: set[str], left_out: list[str]) -> list[dict]:
    """The steps without those whose tool isn't loaded (their names go to left_out). An "if"
    or a parallel block left empty goes too; a parallel block of one becomes that step."""
    kept = []
    for step in steps:
        if step.get("do") == "tool" and step["tool"] not in tools:
            left_out.append(step_title(step["tool"]))
            continue
        step = dict(step)
        if step.get("do") == "parallel":
            inner = fit(step["steps"], tools, left_out)
            if len(inner) == 1:
                kept.append(inner[0])
            elif inner:
                kept.append(step | {"steps": inner})
            continue
        if step.get("do") == "if":
            step["then"] = fit(step["then"], tools, left_out)
            if step.get("else"):
                step["else"] = fit(step["else"], tools, left_out)
            if not step["then"] and not step.get("else"):
                continue
        kept.append(step)
    return kept


def with_domain(triggers: list[dict], domain: str) -> list[dict]:
    """The email trigger waits for this sender domain instead of the template's example."""
    domain = domain.strip().lower().lstrip("@")
    return [trigger | {"match": trigger["match"] | {"from_domain": domain}}
            if trigger.get("source") == "email" else trigger for trigger in triggers]
