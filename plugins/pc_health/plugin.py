"""How the PC is doing: processor, memory, disk, battery, and which apps use the most.

One look takes a second (processor use is a difference between two moments) and runs in a
thread. What to say comes from plain rules, not from Claude. Only reads, never closes anything.
"""
import asyncio
import os
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import psutil

from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult

LOOK_SECS = 1.0
GB = 1024 ** 3
BUSY_CPU = 80
FULL_MEMORY = 85
LITTLE_DISK_GB = 10
LITTLE_DISK_PERCENT = 5
LONG_ON_DAYS = 7
TOP_APPS = 5
# The names people know for the program files that show up most.
APP_NAMES = {"chrome": "Chrome", "msedge": "Edge", "firefox": "Firefox", "code": "VS Code",
             "explorer": "Windows Explorer", "svchost": "Windows services", "system": "Windows",
             "registry": "Windows", "dwm": "Windows", "memcompression": "Windows",
             "memory compression": "Windows", "msmpeng": "Windows Defender",
             "searchindexer": "Windows Search", "tiworker": "Windows Update",
             "jarvis": "Jarvis", "winword": "Word", "powerpnt": "PowerPoint", "excel": "Excel",
             "ms-teams": "Teams", "msedgewebview2": "Edge pages inside other apps"}
IDLE_PIDS = {0}


@dataclass
class Look:
    """What one look at the PC found. The apps are (name, amount), the biggest first."""

    cpu: float
    memory_percent: float
    memory_used_gb: float
    memory_total_gb: float
    disk_free_gb: float
    disk_percent_free: float
    on_secs: float
    battery: float | None = None
    plugged_in: bool = True
    cpu_apps: list[tuple[str, float]] = field(default_factory=list)
    memory_apps: list[tuple[str, float]] = field(default_factory=list)


def app_name(program: str) -> str:
    name = program[:-4] if program.lower().endswith(".exe") else program
    if not name:
        return "Windows"
    return APP_NAMES.get(name.lower(), name[:1].upper() + name[1:])


def biggest(totals: dict[str, float]) -> list[tuple[str, float]]:
    return sorted(totals.items(), key=lambda item: item[1], reverse=True)[:TOP_APPS]


def look(secs: float = LOOK_SECS) -> Look:
    """Measure for a second. A program that ends meanwhile, or that Windows hides, is left out."""
    programs = []
    psutil.cpu_percent(None)
    for process in psutil.process_iter(["name"]):
        if process.pid in IDLE_PIDS:
            continue  # "System Idle Process": the unused part of the processor
        try:
            process.cpu_percent(None)
            programs.append(process)
        except psutil.Error:
            continue
    time.sleep(secs)
    cpu, memory = defaultdict(float), defaultdict(float)
    total_cpu, cores = psutil.cpu_percent(None), psutil.cpu_count() or 1
    for process in programs:
        try:
            name = app_name(process.info["name"] or "")
            cpu[name] += process.cpu_percent(None) / cores
            memory[name] += process.memory_info().rss / GB
        except psutil.Error:
            continue
    ram, disk = psutil.virtual_memory(), psutil.disk_usage(system_disk())
    battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    return Look(cpu=total_cpu, memory_percent=ram.percent, memory_used_gb=(ram.total - ram.available) / GB,
                memory_total_gb=ram.total / GB, disk_free_gb=disk.free / GB,
                disk_percent_free=100 * disk.free / disk.total, on_secs=time.time() - psutil.boot_time(),
                battery=battery.percent if battery else None,
                plugged_in=bool(battery.power_plugged) if battery else True,
                cpu_apps=biggest(cpu), memory_apps=biggest(memory))


def system_disk() -> str:
    return os.environ.get("SystemDrive", "C:") + "\\" if os.name == "nt" else Path.home().anchor


def gigabytes(amount: float) -> str:
    return f"{amount:.0f}" if amount >= 10 else f"{amount:.1f}".removesuffix(".0")


def on_for(secs: float) -> str:
    """ "3 days", "5 hours", "12 minutes"."""
    for size, name in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if secs >= size:
            count = int(secs // size)
            return f"{count} {name}{'s' if count != 1 else ''}"
    return "less than a minute"


def problems(found: Look) -> list[str]:
    """What can make this PC slow, the likeliest first; empty when nothing stands out."""
    said = []
    if found.memory_percent >= FULL_MEMORY:
        text = f"The memory is {found.memory_percent:.0f} percent full"
        if found.memory_apps:
            name, amount = found.memory_apps[0]
            text += f"; {name} uses the most, about {gigabytes(amount)} gigabytes"
        said.append(text + ".")
    if found.cpu >= BUSY_CPU:
        text = f"The processor is {found.cpu:.0f} percent busy"
        if found.cpu_apps and found.cpu_apps[0][1] >= 10:
            name, share = found.cpu_apps[0]
            text += f", mostly with {name} at {share:.0f} percent"
        said.append(text + ".")
    if found.disk_free_gb < LITTLE_DISK_GB or found.disk_percent_free < LITTLE_DISK_PERCENT:
        said.append(f"The disk is almost full: {gigabytes(found.disk_free_gb)} gigabytes free.")
    if found.battery is not None and not found.plugged_in and found.battery <= 20:
        said.append(f"The battery is at {found.battery:.0f} percent, and Windows slows down to save it.")
    return said


def advice(found: Look) -> str:
    if found.memory_percent >= FULL_MEMORY:
        app = next((name for name, _ in found.memory_apps if not name.startswith("Windows") and name != "Jarvis"), "")
        return f" Closing {app} would help most." if app else ""
    if found.on_secs >= LONG_ON_DAYS * 86400:
        return f" It has been on for {on_for(found.on_secs)}, so a restart may help too."
    return ""


class PcHealthPlugin(BasePlugin):
    """Answers questions about how the PC is doing."""

    def intents(self) -> list[Intent]:
        pc = r"(?:my |the |this )?(?:pc|computer|laptop)"
        return [
            Intent(
                patterns=[rf"why(?:'s| is) {pc} (?:so |running )?(?:so )?(?:slow|laggy|lagging|loud|hot)(?: today| now)?",
                          rf"how(?:'s| is) {pc}(?: doing| running)?",
                          rf"what(?:'s| is) (?:slowing down {pc}|slowing {pc} down)"],
                handler=self.slow_intent,
                examples=["Why is my PC slow?", "How's my computer doing?"],
            ),
            Intent(
                patterns=[r"what(?:'s| is) (?:using|eating|taking)(?: up)? (?:all )?(?:my |the |so much )?"
                          r"(?P<what>memory|ram|cpu|processor)",
                          r"(?:which|what) app(?:s)? (?:is|are|uses?|using)(?: using)? (?:the )?most "
                          r"(?P<what>memory|ram|cpu|processor)"],
                handler=self.using_intent,
                examples=["What's using my memory?", "What's eating my CPU?"],
            ),
            Intent(
                patterns=[r"how much (?:disk |free |storage )*space (?:do i have|is)(?: left| free)?(?: on my (?:pc|computer|disk))?",
                          r"how full is my (?:disk|drive|pc)"],
                handler=self.disk_intent,
                examples=["How much disk space do I have left?"],
            ),
            Intent(
                patterns=[r"how(?:'s| is) (?:my |the )?battery(?: doing)?", r"how much battery (?:do i have|is)(?: left)?",
                          r"(?:what(?:'s| is) (?:my |the ))?battery(?: level| percentage)"],
                handler=self.battery_intent,
                examples=["How much battery is left?"],
            ),
            Intent(
                patterns=[rf"how long has {pc} been (?:on|running)"],
                handler=self.on_intent,
                examples=["How long has my PC been on?"],
            ),
        ]

    def tools(self) -> list[Tool]:
        return [Tool(name="look",
                     description="How the user's PC is doing right now: processor, memory, free disk space, "
                                 "battery, how long it has been on, and the apps using the most. For "
                                 "questions about a slow, loud or full PC.",
                     input_schema={"type": "object", "properties": {}},
                     handler=self.look_tool)]

    async def look(self) -> Look:
        return await asyncio.to_thread(look)

    async def slow_intent(self, match: IntentMatch) -> str:
        found = await self.look()
        wrong = problems(found)
        if wrong:
            return " ".join(wrong) + advice(found)
        text = (f"Nothing stands out: the processor is at {found.cpu:.0f} percent and the memory at "
                f"{found.memory_percent:.0f}, with {gigabytes(found.disk_free_gb)} gigabytes free on the disk.")
        return text + advice(found)

    async def using_intent(self, match: IntentMatch) -> str:
        found = await self.look()
        if match.groups["what"].lower() in ("cpu", "processor"):
            apps = [f"{name} at {share:.0f} percent" for name, share in found.cpu_apps[:3] if share >= 1]
            return (f"The processor is {found.cpu:.0f} percent busy"
                    + (f": {', '.join(apps)}." if apps else ", and no app stands out."))
        apps = [f"{name} with about {gigabytes(amount)}" for name, amount in found.memory_apps[:3]]
        return (f"{gigabytes(found.memory_used_gb)} of {gigabytes(found.memory_total_gb)} gigabytes are in use. "
                f"The most: {', '.join(apps)}.")

    async def disk_intent(self, match: IntentMatch) -> str:
        disk = await asyncio.to_thread(psutil.disk_usage, system_disk())
        return f"{gigabytes(disk.free / GB)} of {gigabytes(disk.total / GB)} gigabytes are free on the system disk."

    async def battery_intent(self, match: IntentMatch) -> str:
        battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
        if not battery:
            return "This PC has no battery."
        return f"{battery.percent:.0f} percent, {'charging' if battery.power_plugged else 'on battery'}."

    async def on_intent(self, match: IntentMatch) -> str:
        return f"It has been on for {on_for(time.time() - psutil.boot_time())}."

    async def look_tool(self, args: dict) -> ToolResult:
        found = await self.look()
        lines = [f"Processor: {found.cpu:.0f}% busy",
                 "Most processor: " + ", ".join(f"{name} {share:.0f}%" for name, share in found.cpu_apps),
                 f"Memory: {found.memory_used_gb:.1f} of {found.memory_total_gb:.1f} GB ({found.memory_percent:.0f}%)",
                 "Most memory: " + ", ".join(f"{name} {amount:.1f} GB" for name, amount in found.memory_apps),
                 f"System disk: {found.disk_free_gb:.0f} GB free ({found.disk_percent_free:.0f}%)",
                 f"On for: {on_for(found.on_secs)}"]
        if found.battery is not None:
            lines.append(f"Battery: {found.battery:.0f}%{', charging' if found.plugged_in else ''}")
        return ToolResult("\n".join(lines))
