"""How fast can Claude do small jobs on a screen? Compares models and ways of working on four
pretend apps (screen_speed.html) in an invisible Microsoft Edge: nothing happens on the real
screen. The "live"
ways run the real loop of plugins/tasks/live.py. Makes paid Claude calls (a full round costs well under a dollar).

    .venv\\Scripts\\python.exe scripts\\screen_speed.py                   (all ways, once)
    .venv\\Scripts\\python.exe scripts\\screen_speed.py --runs 3 --ways "jarvis live"
"""
import argparse
import asyncio
import base64
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from playwright.async_api import async_playwright

from core import llm
from plugins.tasks import live
from plugins.tasks.computer import TOOLSET

PAGE = Path(__file__).with_suffix(".html")
WIDTH, HEIGHT = 1366, 768
OPUS, SONNET, HAIKU = "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"
TASKS = {
    "note": ("In Notes, make a new note titled 'Trip' with the text 'Pack the charger' and save it.",
             "s => s.note && s.note.title === 'Trip' && s.note.text.trim() === 'Pack the charger'"),
    "settings": ("In Settings, under Display, turn night light on, set the scale to 125% and apply.",
                 "s => s.display.night === 'Night light: On' && s.display.scale === '125%'"),
    "contact": (("In Contacts, open Mihai Lupu, change the phone to 0712 345 678, keep the city, "
                "and save."), ("s => s.people['Mihai Lupu']?.phone === '0712 345 678' && "
                             "s.people['Mihai Lupu']?.city === 'Iasi'")),
    "bills": ("In Bills, tick Rent, Internet and Gas (only those) and press the Archive button.",
              "s => s.bills?.did === 'Archive' && s.bills.rows.join() === 'Rent,Internet,Gas'"),
}
TODAY = ("You carry out one job on the user's screen. Take a screenshot before you act and after "
         "every few actions to check what happened. When done, say so in one short sentence.")
WAYS = {
    "opus today": {"model": OPUS, "effort": "medium"},
    "haiku today": {"model": HAIKU, "effort": "low"},
    "opus live": {"model": OPUS, "effort": "low", "live": True},
    "sonnet live": {"model": SONNET, "effort": "low", "live": True},
    "haiku live": {"model": HAIKU, "effort": "low", "live": True},
    "jarvis live": {"model": live.MODEL, "thinking": live.THINKING, "live": True, "names": True},
}
CONTROLS = """() => [...document.querySelectorAll('button,input,textarea,[role=option]')].flatMap(e => {
  const r = e.getBoundingClientRect();
  if (!r.width || !r.height || r.bottom > innerHeight) return [];
  return [`${e.getAttribute('aria-label') || e.textContent.trim()} [${Math.round(r.x + r.width / 2)}, ${Math.round(r.y + r.height / 2)}]`];
}).join("\\n")"""
KEY_NAMES = {"return": "Enter", "ctrl": "Control", "tab": "Tab", "escape": "Escape",
             "delete": "Delete", "backspace": "Backspace", "shift": "Shift", "alt": "Alt"}


async def picture(page) -> dict:
    data = base64.b64encode(await page.screenshot(type="png")).decode()
    return {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}}


async def act(page, name: str, args: dict):
    """One computer action in the pretend desktop: the content of its tool result."""
    if name in ("screenshot", "zoom"):
        return [await picture(page)]
    point = args.get("coordinate")
    if name.endswith("click"):
        count = {"double_click": 2, "triple_click": 3}.get(name, 1)
        button = {"right_click": "right", "middle_click": "middle"}.get(name, "left")
        await page.mouse.click(*point, click_count=count, button=button)
    elif name == "mouse_move":
        await page.mouse.move(*point)
    elif name == "type":
        await page.keyboard.type(args["text"])
    elif name == "key":
        keys = [KEY_NAMES.get(key.lower(), key) for key in args["text"].split("+")]
        for _ in range(args.get("repeat") or 1):
            await page.keyboard.press("+".join(keys))
    elif name == "scroll":
        await page.mouse.wheel(0, 100 * (args.get("scroll_amount") or 3)
                               * (1 if args["scroll_direction"] == "down" else -1))
    elif name == "wait":
        await asyncio.sleep(min(args.get("duration") or 1, 2))
    return "OK"


async def one(page, client, way: dict, goal: str, check: str) -> dict:
    await page.goto(PAGE.as_uri())
    waits, counts, began = [], {"actions": 0, "dollars": 0.0}, time.perf_counter()
    system, tools = TODAY, [TOOLSET]
    if way.get("live"):
        system, tools = live.SYSTEM, live.TOOLS

    async def ask(messages):
        asked = time.perf_counter()
        reply = await llm.complete(messages, system=system, model=way["model"], max_tokens=4000,
                                   tools=tools, effort=way.get("effort"), cache=True,
                                   thinking=way.get("thinking"), client=client)
        waits.append(time.perf_counter() - asked)
        counts["dollars"] += reply.dollars or 0
        return reply

    async def do(call):
        args = call.input if isinstance(call.input, dict) else call.input.model_dump(exclude_none=True)
        if call.name == live.OPEN_APP["name"]:
            return "No such app here: use the taskbar.", True
        counts["actions"] += call.name not in ("screenshot", "zoom")
        return await act(page, call.name, args), False

    async def look():
        """What Claude sees without asking: nothing today, the settled screen in live mode."""
        if not way.get("live"):
            return []
        names = ([{"type": "text", "text": "Controls:\n" + await page.evaluate(CONTROLS)}]
                 if way.get("names") else [])
        await live.settled(lambda: picture(page))
        return [await picture(page), *names]

    live.PAUSES = {"wait", "screenshot"} if way.get("live") else set()
    await live.carry_out(goal, ask, do, look, lambda: live.changed(lambda: picture(page)))
    return {"ok": bool(await page.evaluate(f"() => ({check})(state)")),
            "secs": time.perf_counter() - began, "waits": waits, **counts}


async def main(runs: int, ways: list[str], details: bool):
    client, total = llm.claude_client(), 0.0
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="msedge", headless=True)
        page = await browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
        print(f"{'way':<16}{'right':<8}{'s/job':<8}{'s/call':<8}{'calls':<8}{'actions':<9}$/job")
        for name in ways:
            done = []
            for _ in range(runs):
                for task, (goal, check) in TASKS.items():
                    try:
                        done.append(await one(page, client, WAYS[name], goal, check))
                        if details:
                            job = done[-1]
                            print(f"  {task}: {'right' if job['ok'] else 'WRONG'}, "
                                  f"{job['secs']:.1f} s, Claude {sum(job['waits']):.1f} s, "
                                  f"slowest call {max(job['waits']):.1f} s", flush=True)
                    except llm.LLMError as error:
                        print(f"{name}, {task}: {error}")
            if not done:
                continue
            total += sum(job["dollars"] for job in done)

            def mean(key, done=done):
                return statistics.mean(key(job) for job in done)

            print(f"{name:<16}{sum(job['ok'] for job in done)}/{len(done):<6}"
                  f"{mean(lambda j: j['secs']):<8.1f}"
                  f"{statistics.median(wait for job in done for wait in job['waits']):<8.2f}"
                  f"{mean(lambda j: len(j['waits'])):<8.1f}{mean(lambda j: j['actions']):<9.1f}"
                  f"{mean(lambda j: j['dollars']):.4f}", flush=True)
        await browser.close()
    await client.close()
    print(f"\nThis test cost about ${total:.2f}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--ways", default=",".join(WAYS), help="comma separated")
    parser.add_argument("--details", action="store_true", help="a line for every job")
    chosen = parser.parse_args()
    asyncio.run(main(chosen.runs, [way.strip() for way in chosen.ways.split(",")], chosen.details))
