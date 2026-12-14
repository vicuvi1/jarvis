"""Self-check: "run a check" tests what Jarvis depends on and says what is fine and what is
broken. Nothing here costs money: Claude's server is only connected to, never asked anything.
"""
import asyncio
import shutil
from dataclasses import dataclass
from pathlib import Path

from core.loops import loop_health
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult
from core.settings import env_var
from voice.audio import input_devices

CLAUDE_SERVER = ("api.anthropic.com", 443)
CONNECT_TIMEOUT_SECS = 3
HUGGING_FACE_MODELS = Path.home() / ".cache" / "huggingface" / "hub"
PIPECAT_MODELS = Path.home() / ".cache" / "pipecat"
PARAKEET_FOLDER = "models--istupakov--parakeet-tdt-0.6b-v2-onnx"
KOKORO_FILES = {"kokoro": "kokoro-v1.0.int8.onnx", "natural": "kokoro-v1.0.onnx"}


LOW_DISK_GB = 5


@dataclass
class Check:
    """One thing that was tested: is it fine, a short phrase to say, and the technical
    reason (only Claude gets that, in the tool result)."""

    fine: bool
    text: str
    detail: str = ""


async def online() -> bool:
    """True when Claude's server accepts a connection. Nothing is sent to it."""
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(*CLAUDE_SERVER), CONNECT_TIMEOUT_SECS)
    except (OSError, TimeoutError):
        return False
    writer.close()
    return True


def stt_folder(stt: str, language: str) -> Path | None:
    """Where the chosen speech recognition keeps its downloaded model. None when there is
    nothing to look for: Deepgram runs online and Moonshine keeps its own cache."""
    if language != "en":
        stt = "whisper-small" if stt in ("parakeet", "moonshine-base") else stt.removesuffix(".en")
    if stt == "parakeet":
        return HUGGING_FACE_MODELS / PARAKEET_FOLDER
    if stt.startswith("whisper-"):
        return HUGGING_FACE_MODELS / f"models--Systran--faster-{stt}"
    return None


def voice_files(tts: str, language: str) -> list[Path]:
    """The downloaded voice model files for the chosen voice and language."""
    if tts in KOKORO_FILES and language == "en":
        return list((PIPECAT_MODELS / "kokoro-onnx").glob(KOKORO_FILES[tts]))
    return list((PIPECAT_MODELS / "piper").glob(f"{language}_*.onnx"))


def speech_checks(stt: str, tts: str, language: str) -> list[Check]:
    checks = []
    folder = stt_folder(stt, language)
    if folder:
        checks.append(Check(True, "the speech recognition model is here") if folder.exists()
                      else Check(False, "the speech recognition model is not downloaded yet",
                                 f"{stt}: missing {folder}"))
    checks.append(Check(True, "the voice model is here") if voice_files(tts, language)
                  else Check(False, "the voice model is not downloaded yet",
                             f"{tts}, language {language}: nothing in {PIPECAT_MODELS}"))
    return checks


def microphone_check() -> Check:
    try:
        count = len(input_devices())
    except OSError as error:
        return Check(False, "I can't list the microphones", str(error))
    if not count:
        return Check(False, "no microphone is plugged in")
    return Check(True, "a microphone is there", f"{count} input devices")


def spoken_list(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + f", and {parts[-1]}"


def summary(checks: list[Check]) -> str:
    """Two or three sentences: the problems first, or what was checked when all is fine."""
    problems = [check.text for check in checks if not check.fine]
    fine = [check.text for check in checks if check.fine]
    if not problems:
        return f"Everything is fine. I checked {len(checks)} things: {spoken_list(fine)}."
    count = "one problem" if len(problems) == 1 else f"{len(problems)} problems"
    rest = " Everything else is fine." if fine else ""
    return f"I found {count}: {spoken_list(problems)}.{rest}"


class SelfCheckPlugin(BasePlugin):
    """ "Run a check" as an instant intent, and the same check with details as a tool."""

    def intents(self) -> list[Intent]:
        return [Intent(
            patterns=[r"(?:run|do) a (?:self[- ]?|system )?check(?: on yourself)?(?: please)?",
                      r"check yourself(?: please)?",
                      r"(?:run a )?self[- ]?check",
                      r"is everything (?:working|okay|ok|fine)",
                      r"are you (?:working|okay|ok)"],
            handler=self.check_intent,
            examples=["Run a check", "Check yourself", "Is everything working?"],
        )]

    def tools(self) -> list[Tool]:
        return [Tool(
            name="run",
            description="Test what Jarvis depends on: internet, the Claude key, every "
                        "plugin's state, Google sign-in, the weather city, the microphone "
                        "and the speech model files. One line per check, starting with OK "
                        "or PROBLEM, with the reason. Use it when the user asks what is "
                        "wrong with Jarvis or why something doesn't work.",
            input_schema={"type": "object", "properties": {}},
            handler=self.run_tool,
        )]

    def app_setting(self, key: str, default=None):
        """An app setting (speech engine, language) or another plugin's setting. Read only."""
        return self.ctx.settings.app_settings.get(key, default)

    def plugin_checks(self) -> list[Check]:
        """One line for the loaded plugins, one for each that is off or broken. A plugin
        the user switched off is not a problem."""
        states = self.ctx.plugin_status()
        loaded = [name for name, status, _ in states if status == "loaded"]
        checks = [Check(True, f"{len(loaded)} plugins are loaded", ", ".join(loaded))]
        for name, status, error in states:
            if status == "disabled":
                checks.append(Check(True, f"the {name} plugin is switched off"))
            elif status != "loaded":
                checks.append(Check(False, f"the {name} plugin is broken", f"{status}: {error}"))
        for name, problem in self.ctx.plugin_problems():
            checks.append(Check(False, f"the {name} plugin has a problem", problem))
        return checks

    async def google_check(self) -> Check:
        """Reads today's calendar without opening the sign-in page."""
        result = await self.ctx.run_tool("google__calendar_today", {"background": True})
        if result.is_error:
            return Check(False, "Google is not connected", result.content)
        return Check(True, "Google is connected")

    def weather_check(self) -> Check:
        if self.app_setting("plugin.weather.city", ""):
            return Check(True, "a weather city is set")
        return Check(False, "no weather city is set")

    async def check(self) -> list[Check]:
        internet = await online()
        checks = [Check(True, "the internet works") if internet
                  else Check(False, "I can't reach Claude's server, so the internet may be down")]
        checks.append(Check(True, "the Claude key is set") if env_var("ANTHROPIC_API_KEY")
                      else Check(False, "the Claude key is missing", "ANTHROPIC_API_KEY is not set"))
        checks += self.plugin_checks()
        tools = self.ctx.safe_tools()
        if "google__calendar_today" in tools and internet:
            checks.append(await self.google_check())
        if "weather__forecast" in tools:
            checks.append(self.weather_check())
        checks.append(await asyncio.to_thread(microphone_check))
        checks += speech_checks(self.app_setting("stt"), self.app_setting("tts"),
                                self.app_setting("language"))
        checks += await asyncio.to_thread(self.upkeep_checks)
        return checks

    def upkeep_checks(self) -> list[Check]:
        """The database is whole, the disk has room, the background loops run."""
        checks = []
        db = self.ctx.main_db
        if db is not None:
            state = db.execute("PRAGMA quick_check").fetchone()[0]
            checks.append(Check(True, "the database is fine") if state == "ok"
                          else Check(False, "the database is damaged", state))
            folder = Path(db.execute("PRAGMA database_list").fetchone()[2] or ".").parent
            free = shutil.disk_usage(folder).free / 1e9
            checks.append(Check(True, f"{free:.0f} GB free on the disk") if free >= LOW_DISK_GB
                          else Check(False, f"only {free:.1f} GB free on the disk"))
        stopped = [loop["name"] for loop in loop_health() if not loop["alive"]]
        checks.append(Check(False, "some background loops stopped", ", ".join(stopped)) if stopped
                      else Check(True, "the background loops are running"))
        return checks

    async def check_intent(self, match: IntentMatch) -> str:
        return summary(await self.check())

    async def run_tool(self, args: dict) -> ToolResult:
        lines = [("OK: " if check.fine else "PROBLEM: ") + check.text
                 + (f" ({check.detail})" if check.detail else "")
                 for check in await self.check()]
        return ToolResult("\n".join(lines), untrusted=True)
