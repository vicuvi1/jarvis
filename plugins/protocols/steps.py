"""What a protocol step is: the kinds, how each is checked before saving, and how it is said
in plain words. Also the Guard that stops a run when the user takes the mouse back.

Every step is a dict with "do" (its kind). Optional on any step: "ask" (wants its own yes),
"id", "save_as" (a variable for its result) and "on_error" (stop, skip, ask, retry:1-3).
"""
import asyncio
import re
import time

from core.work import step_title
from plugins.protocols import conditions, hands, n8n
from plugins.protocols.conditions import ConditionError
from plugins.protocols.hands import CantDo

MAX_STEPS = 40
MAX_TYPED = 2000
MAX_WAIT_SECS = 120
MAX_NESTING = 3
BETWEEN_STEPS_SECS = 0.3
LOOK_EVERY_SECS = 0.04
MOUSE_MOVED_PIXELS = 25
MOUSE_STILL_SECS = 0.4
MOUSE_STILL_WAIT_SECS = 4
# The steps that use the user's mouse and keyboard.
HANDS = {"click", "type", "keys"}
# Steps that are another plugin's tool. The step's field has the same name as the tool's argument.
TOOL_STEPS = {
    "open_app": ("system__open_app", "name"),
    "open_site": ("system__open_website", "url"),
    "switch": ("windows__switch_to", "name"),
    "arrange": ("windows__arrange", "how"),
    "volume": ("system__set_volume", "level"),
    "music": ("media__control", "action"),
    "song": ("media__play_song", "query"),
}
CHOICES = {"how": ("left", "right", "maximize", "minimize", "restore"),
           "action": ("play", "pause", "next", "previous"),
           "button": ("left", "right", "double")}
# Kinds that save a result, and kinds allowed inside a parallel block (no mouse, no questions).
SAVES = {"tool", "ai", "ask_user", "run_protocol", "start_job"}
PARALLEL_KINDS = {"tool", "ai"}
# Tools a protocol step can't call: they have their own step kinds, or need a job or the screen.
NOT_A_STEP = ("protocols__", "routines__", "tasks__", "computer__", "hidden_browser__", "screen__",
              "selection__", "windows-mcp__")
# ...except these, which only read what background jobs did.
STEP_ANYWAY = {"tasks__list", "tasks__result"}
TOOL_NAME = re.compile(r"[a-z0-9_-]+__[A-Za-z0-9_-]+")
VARIABLE = re.compile(r"[A-Za-z]\w{0,29}")
SECRET = re.compile(r"[0-9a-f]{32}")
CLOCK = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")
ON_ERROR = re.compile(r"stop|skip|skip_and_report|ask|retry:[1-3]")
# A button with such a name, or such a key, does something that can't be taken back.
RISKY_NAME = re.compile(
    r"\b(?:send|delete|remove|erase|pay|buy|purchase|order|check ?out|submit|post|publish|share|"
    r"transfer|uninstall|format|empty|trimite|[sșş]terge|pl[aă]te[sșş]te|cump[aă]r[aă]|"
    r"comand[aă]|public[aă])\b", re.IGNORECASE)
RISKY_KEYS = {"ctrl+enter", "delete", "shift+delete", "ctrl+shift+delete", "alt+f4"}
CHAT_WINDOWS = re.compile(
    r"whatsapp|telegram|discord|slack|teams|messenger|signal|outlook|thunderbird|mail|chat|"
    r"instagram", re.IGNORECASE)


class Stopped(Exception):
    """The user took over."""


def text_of(step: dict, field: str, what: str, longest: int = 200) -> str:
    text = str(step.get(field) or "").strip()
    if not text:
        raise CantDo(f"{what} is missing.")
    if len(text) > longest:
        raise CantDo(f"{what} is too long.")
    return text


def number_of(step: dict, field: str, what: str, highest: int) -> float:
    try:
        number = float(step.get(field))
    except (TypeError, ValueError):
        raise CantDo(f"{what} needs a number.") from None
    if not 0 <= number <= highest:
        raise CantDo(f"{what} goes from 0 to {highest}.")
    return number


def clean_spot(spot) -> dict:
    try:
        clean = {**{field: int(spot[field]) for field in ("x", "y", "width", "height")},
                 "program": str(spot["program"]), "title": str(spot["title"])[:100],
                 "maximized": bool(spot["maximized"])}
        if spot.get("name"):
            across, down = spot["inside"]
            clean |= {"name": str(spot["name"])[:hands.LONGEST_NAME], "kind": int(spot["kind"]),
                      "inside": [min(max(float(across), 0), 1), min(max(float(down), 0), 1)]}
        return clean
    except (TypeError, KeyError, ValueError):
        raise CantDo("Choose the spot to click.") from None


def condition_of(step: dict, field: str = "test") -> str:
    test = text_of(step, field, "The condition", conditions.LONGEST)
    try:
        conditions.parse(test)
    except ConditionError as problem:
        raise CantDo(str(problem)) from None
    return test


def clean_steps(steps, depth: int = 0) -> list[dict]:
    """A list of steps, each checked (branches too). CantDo names the step that is wrong."""
    if not isinstance(steps, list):
        raise CantDo("The steps must be a list.")
    clean = []
    for position, step in enumerate(steps, 1):
        try:
            clean.append(clean_step(step if isinstance(step, dict) else {}, depth))
        except CantDo as problem:
            inner = re.match(r"Step ([\d.]+): (.*)", str(problem), re.DOTALL)
            raise CantDo(f"Step {position}.{inner[1]}: {inner[2]}" if inner
                         else f"Step {position}: {problem}") from None
    return clean


def clean_step(step: dict, depth: int = 0) -> dict:
    """Only the fields this kind of step has, checked. CantDo says what is wrong."""
    kind = step.get("do")
    clean = {"do": kind}
    if step.get("ask"):
        clean["ask"] = True
    for field, pattern, what in (("id", VARIABLE, "The step's id"),
                                 ("save_as", VARIABLE, "The variable's name"),
                                 ("on_error", ON_ERROR, "What to do on an error")):
        if step.get(field):
            if not pattern.fullmatch(str(step[field])):
                raise CantDo(f"{what} isn't valid.")
            clean[field] = str(step[field])
    if "save_as" in clean and kind not in SAVES:
        raise CantDo("This kind of step has no result to save.")
    if kind in ("open_app", "switch", "wait_window"):
        clean["name"] = text_of(step, "name", "The app's name")
    elif kind == "open_site":
        url = text_of(step, "url", "The address", 1000)
        clean["url"] = url if "://" in url else f"https://{url}"
        if not clean["url"].startswith("https://"):
            raise CantDo("Only https addresses can be opened.")
    elif kind in ("arrange", "music"):
        field = "how" if kind == "arrange" else "action"
        if step.get(field) not in CHOICES[field]:
            raise CantDo("Choose what to do.")
        clean[field] = step[field]
    elif kind == "volume":
        clean["level"] = round(number_of(step, "level", "The volume", 100))
    elif kind == "song":
        clean["query"] = text_of(step, "query", "What to play")
    elif kind == "click":
        button = step.get("button")
        clean |= {"spot": clean_spot(step.get("spot")),
                  "label": text_of(step, "label", "What you click on", 60),
                  "button": button if button in CHOICES["button"] else "left"}
    elif kind == "type":
        if step.get("private") and SECRET.fullmatch(str(step.get("secret") or "")) \
                and not step.get("text"):
            clean |= {"private": True, "secret": step["secret"]}
        else:
            clean["text"] = text_of(step, "text", "The text to type", MAX_TYPED)
            if step.get("private"):
                clean["private"] = True
    elif kind == "keys":
        keys = text_of(step, "keys", "Which keys to press", 40)
        hands.parse_keys(keys)
        clean["keys"] = "+".join(hands.key_names(keys))
    elif kind == "n8n":
        clean |= {"name": text_of(step, "name", "The workflow's name", 60),
                  "url": n8n.check_address(text_of(step, "url", "The workflow's address", 1000))}
        if str(step.get("text") or "").strip():
            clean["text"] = text_of(step, "text", "The text to send", MAX_TYPED)
    elif kind == "wait":
        clean["seconds"] = number_of(step, "seconds", "The waiting time", MAX_WAIT_SECS)
    elif kind == "tool":
        name = text_of(step, "tool", "The tool", 80)
        if not TOOL_NAME.fullmatch(name) or (name.startswith(NOT_A_STEP)
                                             and name not in STEP_ANYWAY):
            raise CantDo(f"{name} can't be a step.")
        args = step.get("args") or {}
        if not isinstance(args, dict) or len(str(args)) > MAX_TYPED:
            raise CantDo("The tool's details aren't valid.")
        clean |= {"tool": name, "args": args}
    elif kind == "say":
        clean["text"] = text_of(step, "text", "What to say", 500)
    elif kind == "ai":
        clean["prompt"] = text_of(step, "prompt", "What to ask Claude", MAX_TYPED)
        clean["max_cost"] = number_of(step, "max_cost", "The cost limit", 1) \
            if step.get("max_cost") is not None else 0.05
    elif kind == "if":
        if depth >= MAX_NESTING:
            raise CantDo("Too many “if” blocks inside each other.")
        clean["test"] = condition_of(step)
        clean["then"] = clean_steps(step.get("then") or [], depth + 1)
        if step.get("else"):
            clean["else"] = clean_steps(step["else"], depth + 1)
        if not clean["then"] and not clean.get("else"):
            raise CantDo("The “if” block has no steps.")
    elif kind == "parallel":
        inner = clean_steps(step.get("steps") or [], depth + 1)
        if len(inner) < 2:
            raise CantDo("Doing things at the same time needs at least two steps.")
        if any(one["do"] not in PARALLEL_KINDS or one.get("ask") for one in inner):
            raise CantDo("Only tools and AI steps can run at the same time.")
        clean["steps"] = inner
    elif kind == "check":
        clean["test"] = condition_of(step)
        clean["else"] = "tell" if step.get("else") == "tell" else "stop"
    elif kind == "wait_until":
        clean["time"] = text_of(step, "time", "The time", 5)
        if not CLOCK.fullmatch(clean["time"]):
            raise CantDo("The time must be like 17:30.")
    elif kind == "ask_user":
        clean["question"] = text_of(step, "question", "The question", 300)
    elif kind == "run_protocol":
        clean["name"] = text_of(step, "name", "The protocol's name", 40)
    elif kind == "start_job":
        clean["goal"] = text_of(step, "goal", "The job", MAX_TYPED)
    else:
        raise CantDo("I don't know this kind of step.")
    return clean


def flat(steps: list[dict]):
    """Every step, also the ones inside branches and parallel blocks."""
    for step in steps:
        yield step
        for field in ("then", "else", "steps"):
            if isinstance(step.get(field), list):
                yield from flat(step[field])


def count(steps: list[dict]) -> int:
    return sum(1 for _ in flat(steps))


def check_names(steps: list[dict], known: set[str]):
    """Every variable a condition reads must be saved by some step (or be an input or the
    event that started it). Catches typos at saving time."""
    saved = known | {step["save_as"] for step in flat(steps) if step.get("save_as")}
    for step in flat(steps):
        if step["do"] in ("if", "check"):
            unknown = conditions.names_in(step["test"]) - saved
            if unknown:
                raise CantDo(f"The condition “{step['test']}” uses {', '.join(sorted(unknown))}, "
                             "which no step saves.")


def describe(step: dict, typed: bool = True) -> str:
    """The step in plain words. typed: also the text it types, for the yes card and the page; Claude, the voice and
    what went wrong get the words without it."""
    kind = step["do"]
    if kind == "click":
        how = {"left": "Click", "right": "Right-click", "double": "Double-click"}[step["button"]]
        return f"{how} “{step['label']}” in {step['spot']['title']}"
    if kind == "type":
        if step.get("private"):
            return "Type your private text"
        if not typed:
            return "Type the saved text"
        text = " ".join(step["text"].split())
        return f"Type “{text[:60]}{'…' if len(text) > 60 else ''}”"
    if kind == "arrange":
        return {"left": "Put the window on the left half",
                "right": "Put the window on the right half",
                "restore": "Give the window its normal size"}.get(
                    step["how"], f"{step['how'].capitalize()} the window")
    if kind == "music":
        return {"play": "Play the music", "pause": "Pause the music", "next": "Next song",
                "previous": "Previous song"}[step["action"]]
    if kind == "tool":
        return step_title(step["tool"])
    if kind == "say":
        return f"Say “{short(step['text'])}”"
    if kind == "ai":
        return f"Ask Claude: “{short(step['prompt'])}”"
    if kind == "if":
        text = f"If {step['test']}: " + "; ".join(describe(one, typed) for one in step["then"])
        if step.get("else"):
            text += "; otherwise: " + "; ".join(describe(one, typed) for one in step["else"])
        return text
    if kind == "parallel":
        return "At the same time: " + ", ".join(describe(one, typed) for one in step["steps"])
    if kind == "check":
        return f"Check that {step['test']}"
    if kind == "start_job":
        return f"Start a background job: “{short(step['goal'])}”"
    return {"open_app": "Open {name}", "open_site": "Open {url}", "switch": "Switch to {name}",
            "volume": "Volume {level}", "song": "Play {query}", "keys": "Press {keys}",
            "wait": "Wait {seconds:g} s", "wait_window": "Wait until {name} is open",
            "n8n": "Run {name} in n8n", "wait_until": "Wait until {time}",
            "ask_user": "Ask you: “{question}”", "run_protocol": "Run the {name} protocol",
            }[kind].format(**step)


def short(text: str, longest: int = 60) -> str:
    text = " ".join(text.split())
    return text if len(text) <= longest else text[:longest] + "…"


def uses_hands(steps: list[dict]) -> bool:
    return any(step["do"] in HANDS for step in flat(steps))


def asks_first(steps: list[dict]) -> bool:
    """Whether starting it by voice needs a yes: an n8n workflow can do anything too."""
    return uses_hands(steps) or any(step["do"] == "n8n" for step in flat(steps))


def must_ask(step: dict, name_there: str = "", window_title: str = "") -> bool:
    """Whether this step needs its own yes: the user wants it, or it could send, delete or pay.
    name_there: what is really under the mouse now, which can differ from the saved name."""
    if step.get("ask"):
        return True
    if step["do"] == "click":
        return bool(RISKY_NAME.search(step["label"]) or RISKY_NAME.search(name_there))
    if step["do"] == "n8n":
        return bool(RISKY_NAME.search(step["name"]))
    if step["do"] == "keys":
        return step["keys"] in RISKY_KEYS or (
            step["keys"] == "enter" and bool(CHAT_WINDOWS.search(window_title)))
    return False


class Guard:
    """Notices that the user wants the mouse back, pressed Esc or said stop."""

    def __init__(self, on: bool):
        self.on = on
        self.mouse = hands.mouse_position() if on else (0, 0)
        self.said_stop = False
        self.waited_for: dict | None = None

    async def wait_until_still(self):
        """The hand that just clicked Run or Yes may still be moving."""
        began = still_since = time.monotonic()
        while self.on and time.monotonic() - began < MOUSE_STILL_WAIT_SECS:
            if hands.mouse_position() != self.mouse:
                self.mouse, still_since = hands.mouse_position(), time.monotonic()
            if time.monotonic() - still_since > MOUSE_STILL_SECS:
                return
            await asyncio.sleep(LOOK_EVERY_SECS)

    def check(self):
        if self.said_stop:
            raise Stopped("You said stop.")
        if not self.on:
            return
        if hands.is_down(hands.VK_ESCAPE):
            raise Stopped("You pressed Esc.")
        x, y = hands.mouse_position()
        if abs(x - self.mouse[0]) + abs(y - self.mouse[1]) > MOUSE_MOVED_PIXELS:
            raise Stopped("You moved the mouse.")

    async def sleep(self, seconds: float):
        until = time.monotonic() + seconds
        while True:
            self.check()
            left = until - time.monotonic()
            if left <= 0:
                return
            await asyncio.sleep(min(left, LOOK_EVERY_SECS if self.on else 0.5))

    async def during(self, job):
        """Wait for a job (opening an app) and give up on it when the user takes over."""
        task = asyncio.ensure_future(job)
        try:
            while not task.done():
                await asyncio.wait([task], timeout=LOOK_EVERY_SECS)
                self.check()
            return task.result()
        finally:
            task.cancel()
