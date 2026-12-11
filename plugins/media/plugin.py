"""Media control through Windows' media sessions: the same controls as the media overlay
that appears when you press a keyboard's play or volume key."""
from pynput.keyboard import Controller, Key
from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager as SessionManager,
)
from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status,
)

from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult

NOTHING_PLAYING = "Nothing is playing right now."
ACTIONS = {
    "play": ("try_play_async", "Playing."),
    "pause": ("try_pause_async", "Paused."),
    "next": ("try_skip_next_async", "Next one."),
    "previous": ("try_skip_previous_async", "Going back."),
}
MEDIA = r"(?:the |my |this )?(?:music|song|track|video|podcast|audio|spotify|youtube)"


class MediaPlugin(BasePlugin):
    """Controls the app that is currently playing media."""

    async def session(self):
        manager = await SessionManager.request_async()
        return manager.get_current_session()

    async def control(self, action: str) -> str:
        session = await self.session()
        if session is None:
            if action == "play":
                Controller().tap(Key.media_play_pause)
                return "Playing."
            return NOTHING_PLAYING
        method, reply = ACTIONS[action]
        await getattr(session, method)()
        return reply

    async def now_playing(self) -> str:
        session = await self.session()
        if session is None:
            return NOTHING_PLAYING
        info = await session.try_get_media_properties_async()
        if not info.title:
            return NOTHING_PLAYING
        paused = session.get_playback_info().playback_status != Status.PLAYING
        by = f" by {info.artist}" if info.artist else ""
        return f"{'Paused' if paused else 'Playing'}: {info.title}{by}."

    def intents(self) -> list[Intent]:
        def run(action):
            async def handler(match: IntentMatch) -> str:
                return await self.control(action)
            return handler

        return [
            Intent(patterns=[rf"pause(?: {MEDIA})?", rf"stop {MEDIA}"],
                   handler=run("pause"), examples=["Pause the music"]),
            Intent(patterns=[rf"(?:resume|continue|unpause)(?: {MEDIA})?", rf"play(?: {MEDIA})?(?: again)?"],
                   handler=run("play"), examples=["Resume the music", "Play"]),
            Intent(patterns=[r"(?:next|skip)(?: (?:the |this )?(?:song|track|video))?", r"skip (?:it|this)"],
                   handler=run("next"), examples=["Next song", "Skip"]),
            Intent(patterns=[r"previous", r"(?:previous|last) (?:song|track|video)", r"go back(?: a (?:song|track))?",
                             r"play the (?:previous|last) (?:song|track|video)"],
                   handler=run("previous"), examples=["Previous song"]),
            Intent(patterns=[r"what(?:'s| is) (?:playing|this song|the song)(?: now)?", r"what song is (?:this|playing)", r"who(?:'s| is) (?:singing|playing)(?: this)?"],
                   handler=lambda match: self.now_playing(), examples=["What's playing?"]),
        ]

    def tools(self) -> list[Tool]:
        return [
            Tool(
                name="control",
                description="Play, pause, skip to the next or go back to the previous song/video in whatever app is playing media.",
                input_schema={"type": "object",
                              "properties": {"action": {"type": "string", "enum": list(ACTIONS)}},
                              "required": ["action"]},
                handler=self.control_tool,
            ),
            Tool(
                name="now_playing",
                description="What song or video is playing right now, and whether it is paused.",
                input_schema={"type": "object", "properties": {}},
                handler=self.now_playing_tool,
            ),
        ]

    async def control_tool(self, args: dict) -> ToolResult:
        return ToolResult(await self.control(args["action"]))

    async def now_playing_tool(self, args: dict) -> ToolResult:
        return ToolResult(await self.now_playing(), untrusted=True)
