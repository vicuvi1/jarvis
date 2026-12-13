"""Media control through Windows' media sessions: the same controls as the media overlay
that appears when you press a keyboard's play or volume key.

Songs the user names are played on YouTube: Claude's web search, limited to youtube.com, finds
the video (YouTube doesn't allow programs to read its own search page), the browser opens it,
and the media controls tell whether it really plays. Found videos are remembered.
"""
import asyncio
import re
import webbrowser

import anthropic
from pynput.keyboard import Controller, Key
from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager as SessionManager,
)
from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status,
)

from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult
from core.settings import env_var

NOTHING_PLAYING = "Nothing is playing right now."
ACTIONS = {
    "play": ("try_play_async", "Playing."),
    "pause": ("try_pause_async", "Paused."),
    "next": ("try_skip_next_async", "Next one."),
    "previous": ("try_skip_previous_async", "Going back."),
}
SEARCH_MODEL = "claude-haiku-5-5"
SEARCH_SYSTEM = "Search once for the song, artist or music the user names, then answer only OK."
VIDEO = re.compile(r"^https://(?:www\.)?youtube\.com/watch\?(?:.*&)?v=([\w-]{11})(?:&|$)")
STARTS_WITHIN_SECS = 15
CHECK_EVERY_SECS = 0.5
NOT_FOUND = "I couldn't find that on YouTube."
NEEDS_A_CLICK = "I opened it on YouTube, but it isn't playing yet. It may need a click on play."
ANY_MUSIC = r"(?:(?:some|any|the|my) )?(?:music|songs?|tunes)|something"
MEDIA = r"(?:the |my |this )?(?:music|song|track|video|podcast|audio|spotify|youtube)"


def same_title(shown: str, wanted: str) -> bool:
    """The player may shorten the title: half of the shorter one's words are enough."""
    a, b = (set(re.findall(r"\w+", title.lower())) for title in (shown, wanted))
    return bool(a and b) and len(a & b) * 2 >= min(len(a), len(b))


class MediaPlugin(BasePlugin):
    """Controls the app that is currently playing media, and plays songs on YouTube."""

    async def setup(self):
        self.client = anthropic.AsyncAnthropic(api_key=env_var("ANTHROPIC_API_KEY"), timeout=8,
                                               max_retries=0)
        self.ctx.store.execute(
            "CREATE TABLE IF NOT EXISTS songs (query TEXT PRIMARY KEY, video TEXT, title TEXT)")

    async def teardown(self):
        await self.client.close()

    async def find_song(self, query: str) -> tuple[str, str] | None:
        """(video id, title) of the first YouTube video for the words. Found once, it comes
        from memory the next time."""
        key = " ".join(query.lower().split())
        saved = self.ctx.store.execute("SELECT video, title FROM songs WHERE query = ?",
                                       (key,)).fetchone()
        if saved:
            return saved
        if self.ctx.pause_reason():
            return None
        response = await self.client.messages.create(
            model=SEARCH_MODEL, max_tokens=300, system=SEARCH_SYSTEM,
            output_config={"effort": "low"},
            tools=[{"type": "web_search_20250305", "name": "web_search", "max_uses": 1,
                    "allowed_domains": ["youtube.com"]}],
            messages=[{"role": "user", "content": f"youtube video: {query}"}])
        self.ctx.log_usage(SEARCH_MODEL, response.usage.input_tokens, response.usage.output_tokens)
        for block in response.content:
            results = block.content if block.type == "web_search_tool_result" else []
            for result in results if isinstance(results, list) else []:
                video = VIDEO.match(result.url)
                if video:
                    title = result.title.removesuffix(" - YouTube")
                    self.ctx.store.execute("INSERT OR REPLACE INTO songs VALUES (?, ?, ?)",
                                           (key, video[1], title))
                    return video[1], title
        return None

    async def play_song(self, query: str) -> tuple[bool, str]:
        """Open the song on YouTube and wait until it really plays: (playing, what to say)."""
        song = await self.find_song(query)
        if not song:
            return False, NOT_FOUND
        video, title = song
        before = await self.session()
        if before and before.get_playback_info().playback_status == Status.PLAYING:
            await before.try_pause_async()
        webbrowser.open(f"https://www.youtube.com/watch?v={video}")
        if await self.starts_playing(title):
            return True, f"Playing {query}."
        return False, NEEDS_A_CLICK

    async def starts_playing(self, title: str) -> bool:
        """Windows shows the video's title once it plays. If it loaded paused, press play."""
        for _ in range(int(STARTS_WITHIN_SECS / CHECK_EVERY_SECS)):
            await asyncio.sleep(CHECK_EVERY_SECS)
            session = await self.session()
            info = await session.try_get_media_properties_async() if session else None
            if not info or not same_title(info.title, title):
                continue
            if session.get_playback_info().playback_status == Status.PLAYING:
                return True
            await session.try_play_async()
        return False

    async def some_music(self, match: IntentMatch) -> str:
        """ "Put some music": go on with what is open, or play the user's usual music."""
        if await self.session():
            return await self.control("play")
        return (await self.play_song(self.ctx.settings.get("usual_music")))[1]

    async def song_intent(self, match: IntentMatch) -> str:
        song = match.groups["song"]
        if re.fullmatch(ANY_MUSIC, song, re.IGNORECASE):
            song = self.ctx.settings.get("usual_music")
        return (await self.play_song(song))[1]

    async def another_one(self, match: IntentMatch) -> str | None:
        """ "One more" is only about music while something plays."""
        return await self.control("next") if await self.session() else None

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

    async def playing(self) -> dict | None:
        """What the window's player shows: {title, artist, paused}, or None."""
        session = await self.session()
        info = await session.try_get_media_properties_async() if session else None
        if not info or not info.title:
            return None
        return {"title": info.title, "artist": info.artist or "",
                "paused": session.get_playback_info().playback_status != Status.PLAYING}

    async def now_playing(self) -> str:
        now = await self.playing()
        if not now:
            return NOTHING_PLAYING
        by = f" by {now['artist']}" if now["artist"] else ""
        return f"{'Paused' if now['paused'] else 'Playing'}: {now['title']}{by}."

    def intents(self) -> list[Intent]:
        def run(action):
            async def handler(match: IntentMatch) -> str:
                return await self.control(action)
            return handler

        return [
            Intent(patterns=[rf"pause(?: {MEDIA})?", rf"stop {MEDIA}"],
                   handler=run("pause"), quick=True, examples=["Pause the music"]),
            Intent(patterns=[rf"(?:resume|continue|unpause)(?: {MEDIA})?", rf"play(?: {MEDIA})?(?: again)?"],
                   handler=run("play"), quick=True, examples=["Resume the music", "Play"]),
            Intent(patterns=[r"(?:next|skip)(?: (?:the |this )?(?:song|track|video))?", r"skip (?:it|this)",
                             r"skip to the next (?:song|track|video)",
                             r"(?:change|switch) (?:the |this )?(?:music|song|track)",
                             r"(?:play )?(?:another|a different) (?:song|track)"],
                   handler=run("next"), quick=True, examples=["Next song", "Skip"]),
            Intent(patterns=[r"previous", r"(?:previous|last) (?:song|track|video)", r"go back(?: (?:a|one) (?:song|track))?",
                             r"play the (?:previous|last) (?:song|track|video)"],
                   handler=run("previous"), quick=True, examples=["Previous song"]),
            Intent(patterns=[r"what(?:'s| is) (?:playing|this song|the song)(?: (?:right )?now)?",
                             r"what song is (?:this|playing(?: (?:right )?now)?)",
                             r"what(?:'s| is) the name of this song", r"who(?:'s| is) (?:singing|playing)(?: this)?"],
                   handler=lambda match: self.now_playing(), examples=["What's playing?"]),
            Intent(patterns=[r"(?:the )?next one", r"one more|another one"],
                   handler=self.another_one, quick=True, examples=["Next one"]),
            Intent(patterns=[rf"(?:play|put|put on|start) (?:{ANY_MUSIC})(?: on)?"],
                   handler=self.some_music, examples=["Put some music"]),
            Intent(patterns=[r"(?:play|put on|put) (?P<song>.+?) (?:on|from|in) youtube"],
                   handler=self.song_intent, examples=["Play Get Lucky on YouTube"]),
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
                name="play_song",
                description="Find a song, artist or kind of music on YouTube and play it in "
                            "the browser. Use it whenever the user wants to hear something "
                            "particular, or music from YouTube (then use their taste, or "
                            "'music mix'); don't open a YouTube search page for that. The "
                            "result says whether it really plays. Takes a few seconds.",
                input_schema={"type": "object",
                              "properties": {"query": {"type": "string"}},
                              "required": ["query"]},
                handler=self.play_song_tool,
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

    async def play_song_tool(self, args: dict) -> ToolResult:
        playing, said = await self.play_song(args["query"])
        return ToolResult(said, is_error=not playing)

    async def now_playing_tool(self, args: dict) -> ToolResult:
        return ToolResult(await self.now_playing(), untrusted=True)
