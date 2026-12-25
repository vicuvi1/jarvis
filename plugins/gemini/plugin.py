"""Pictures (Nano Banana) and videos (Veo) from the user's own Gemini subscription.

Claude develops the user's idea into a full prompt; chrome.py opens Gemini in the user's own
Chrome (their main profile, already signed in) in an invisible window, asks for the picture or
video, downloads it and closes the window.
The file is moved into Documents\\Jarvis and opened, and Jarvis says it is ready. One job at a
time, in the background. Claude only ever gives a prompt: the window only goes to Gemini.
"""
import asyncio
import shutil

from core.open_file import open_file
from core.plugin import BasePlugin, Tool, ToolResult
from plugins.documents.plugin import documents_folder, free_path
from plugins.gemini import chrome
from plugins.gemini.chrome import GaveUp

WORDS = {"image": "picture", "video": "video"}
PROMPT = ("Not the user's words as they are: develop their idea into one rich, specific prompt "
          "for Gemini. Say the subject, setting, style, colours, light and mood; for a video "
          "also the camera movement, what happens second by second, and the sound. Keep "
          "everything the user asked for; add no text to show unless they want it.")


def first_sentences(text: str, limit: int = 220) -> str:
    text = " ".join(text.replace("Gemini said", " ").split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


class GeminiPlugin(BasePlugin):
    """make_picture / make_video tools that work in the background."""

    async def setup(self):
        self.job: asyncio.Task | None = None

    async def teardown(self):
        if self.job:
            self.job.cancel()

    def not_ready(self) -> str | None:
        return None if chrome.chrome_path() else "Google Chrome isn't installed."

    def tools(self) -> list[Tool]:
        schema = {"type": "object",
                  "properties": {"prompt": {"type": "string", "description": PROMPT},
                                 "title": {"type": "string",
                                           "description": "A short name for the file."}},
                  "required": ["prompt"]}
        return [
            Tool(name="make_picture",
                 description="Make a picture (photo-like, art, a logo...) with the user's "
                             "Gemini subscription (Nano Banana), in their own Chrome. Runs in "
                             "the background, about a minute; the file is saved, opened, and "
                             "Jarvis says when.",
                 input_schema=schema, handler=self.make_picture, risk="confirm",
                 confirm_prompt="Make a picture with your Gemini subscription: {prompt}?"),
            Tool(name="make_video",
                 description="Make a short video (about 8 seconds, with sound) with the user's "
                             "Gemini subscription (Veo), in their own Chrome. Runs in the "
                             "background for a few minutes; the file is saved, opened, and "
                             "Jarvis says when. The subscription allows only a few a day.",
                 input_schema=schema, handler=self.make_video, risk="confirm",
                 confirm_prompt="Make a video with your Gemini subscription: {prompt}?"),
        ]

    async def make_picture(self, args: dict) -> ToolResult:
        return self.start("image", args)

    async def make_video(self, args: dict) -> ToolResult:
        return self.start("video", args)

    def start(self, kind: str, args: dict) -> ToolResult:
        if self.job and not self.job.done():
            return ToolResult("Gemini is still making the last one. Ask again when it's ready.",
                              is_error=True)
        prompt = " ".join(str(args.get("prompt", "")).split())
        if not prompt:
            return ToolResult("Say what to make.", is_error=True)
        title = str(args.get("title") or prompt[:60]).strip()
        self.job = asyncio.create_task(self.run(kind, prompt, title, self.ctx.current_request()))
        wait = "a few minutes" if kind == "video" else "about a minute"
        return ToolResult(f"Gemini is making the {WORDS[kind]} in a hidden Chrome window. It takes "
                          f"{wait}; Jarvis will say when it's ready and open it. Tell the user "
                          f"briefly how you developed their idea. The prompt sent: {prompt}")

    async def make(self, kind: str, prompt: str, title: str):
        """Make it in Chrome, then move the download into Documents\\Jarvis."""
        profile = chrome.main_profile(self.ctx.settings.get("chrome_profile"))
        downloaded = await asyncio.to_thread(chrome.make, kind, prompt, profile)
        folder = documents_folder() / "Jarvis"
        folder.mkdir(parents=True, exist_ok=True)
        path = free_path(folder, title, downloaded.suffix.lower())
        await asyncio.to_thread(shutil.move, downloaded, path)
        return path

    async def run(self, kind: str, prompt: str, title: str, request: dict | None = None):
        """The background job: make it, open it, say so. request: the turn that asked, so the
        result goes only to the device that asked for it."""
        try:
            path = await self.make(kind, prompt, title)
        except GaveUp as answer:
            text = f"Gemini didn't make the {WORDS[kind]}. {first_sentences(str(answer))}"
        except Exception as error:  # noqa: BLE001  (Chrome or Windows said no)
            self.ctx.log.warning(f"Gemini job failed: {error!r}")
            text = f"Making the {WORDS[kind]} in Gemini didn't work: {first_sentences(str(error), 160)}"
        else:
            try:
                await open_file(path)
            except OSError:
                pass
            await self.ctx.bus.publish("show_media", {"path": str(path), "kind": kind,
                                                      "request_id": (request or {}).get("request_id", "")})
            text = f"Your {WORDS[kind]} is ready: {path.name}, in Documents, Jarvis."
        await self.ctx.bus.publish("announce", text)
