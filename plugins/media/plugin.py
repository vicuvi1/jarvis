"""Media control through Windows' media sessions: the same controls as the media overlay
that appears when you press a keyboard's play or volume key.

Songs the user names are played on YouTube: Claude's web search, limited to youtube.com, finds
the video (YouTube doesn't allow programs to read its own search page), the browser opens it,
and the media controls tell whether it really plays. Found videos are remembered.
"""
import asyncio
import ctypes
import functools
import re
import sys
import threading
import webbrowser

from pynput.keyboard import Controller, Key
from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager as SessionManager,
)
from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status,
)

from core import llm
from core.loops import run_loop
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult

NOTHING_PLAYING = "Nothing is playing right now."
NOTHING_OPEN = "No player is open. Say “put some music on” for your usual music."
DIDNT_START = "I pressed play, but nothing started."
STILL_PLAYS = "I pressed pause, but it still plays."
NO_ANSWER = "Windows' media controls don't answer right now, so I couldn't do that."
FLIPS_WITHIN_SECS = 1.5  # a player shows that it plays or paused a moment after the button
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
CANT_TELL = "I opened it on YouTube, but Windows isn't telling me if it plays."
NEEDS_A_CLICK = "I opened it on YouTube, but it isn't playing yet. It may need a click on play."
ANY_MUSIC = r"(?:(?:some|any|the|my) )?(?:music|songs?|tunes)|something"
MEDIA = r"(?:the |my |this )?(?:music|song|track|video|podcast|audio|spotify|youtube)"
SOUND = r"(?:the |my |this )?(?:music|song|track|podcast|audio)"  # "close Spotify" closes the app


WINDOWS_SECS = 3


async def within(operation, secs: float = WINDOWS_SECS):
    """The answer of a Windows media call, or TimeoutError. asyncio.wait_for isn't enough: a
    cancelled call goes on waiting until Windows confirms it, and a stuck media service never
    does. A second cancel gives up on that too."""
    call = asyncio.ensure_future(operation)
    done, _ = await asyncio.wait({call}, timeout=secs)
    if done:
        return call.result()
    call.cancel()
    await asyncio.sleep(0)
    call.cancel()
    raise TimeoutError("Windows' media controls didn't answer")


def run_media_loop(loop: asyncio.AbstractEventLoop):
    """The thread of Windows' media calls. The voice engine's thread also works the speakers, which
    makes it a COM "single-threaded apartment"; there every media call raises RPC_E_WRONG_THREAD
    inside Windows, stops answering now and then and fills logs/crash.log."""
    if sys.platform == "win32":
        ctypes.windll.ole32.CoInitializeEx(None, 0)  # 0: the multithreaded apartment
    run_loop(loop, "the media controls")


def on_media_thread(method):
    """Runs a method of the plugin on the thread above, and waits for its answer."""
    @functools.wraps(method)
    async def run(self, *args):
        if asyncio.get_running_loop() is self.media_loop:
            return await method(self, *args)
        return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(method(self, *args), self.media_loop))
    return run


def same_title(shown: str, wanted: str) -> bool:
    """The player may shorten the title: half of the shorter one's words are enough."""
    a, b = (set(re.findall(r"\w+", title.lower())) for title in (shown, wanted))
    return bool(a and b) and len(a & b) * 2 >= min(len(a), len(b))


class MediaPlugin(BasePlugin):
    """Controls the app that is currently playing media, and plays songs on YouTube."""

    async def setup(self):
        self.client = llm.claude_client(timeout=8, retries=0)
        self.media_loop = asyncio.new_event_loop()
        threading.Thread(target=run_media_loop, args=(self.media_loop,), daemon=True, name="media").start()
        self.ctx.store.execute(
            "CREATE TABLE IF NOT EXISTS songs (query TEXT PRIMARY KEY, video TEXT, title TEXT)")

    async def teardown(self):
        self.media_loop.call_soon_threadsafe(self.media_loop.stop)
        await self.client.close()

    async def test_connection(self) -> str | None:
        """Only asks Windows which player is open; nothing is played."""
        try:
            await self.session()
        except TimeoutError:
            return NO_ANSWER
        return None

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
        response = await llm.complete(
            [{"role": "user", "content": f"youtube video: {query}"}], system=SEARCH_SYSTEM,
            model=SEARCH_MODEL, max_tokens=300, effort="low", client=self.client,
            tools=[{"type": "web_search_20250305", "name": "web_search", "max_uses": 1,
                    "allowed_domains": ["youtube.com"]}], log_usage=self.ctx.log_usage)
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
            return False, self.ctx.pause_reason() or NOT_FOUND
        video, title = song
        try:
            await self.pause_what_plays()
        except TimeoutError:
            self.ctx.log.warning("Windows' media controls don't answer; opening the song anyway")
        webbrowser.open(f"https://www.youtube.com/watch?v={video}")
        try:
            if await self.starts_playing(title):
                return True, f"Playing {query}."
        except TimeoutError:
            return False, CANT_TELL
        return False, NEEDS_A_CLICK

    @on_media_thread
    async def pause_what_plays(self):
        session = await self.session()
        if session and session.get_playback_info().playback_status == Status.PLAYING:
            await within(session.try_pause_async())

    @on_media_thread
    async def starts_playing(self, title: str) -> bool:
        """Windows shows the video's title once it plays. If it loaded paused, press play."""
        for _ in range(int(STARTS_WITHIN_SECS / CHECK_EVERY_SECS)):
            await asyncio.sleep(CHECK_EVERY_SECS)
            session = await self.session()
            info = await within(session.try_get_media_properties_async()) if session else None
            if not info or not same_title(info.title, title):
                continue
            if session.get_playback_info().playback_status == Status.PLAYING:
                return True
            await within(session.try_play_async())
        return False

    async def some_music(self, match: IntentMatch) -> str:
        """ "Put some music": go on with what is open, or play the user's usual music."""
        try:
            if await self.session() and await self.control("play") == ACTIONS["play"][1]:
                return ACTIONS["play"][1]
        except TimeoutError:
            pass  # play_song says itself that it can't tell
        return (await self.play_song(self.ctx.settings.get("usual_music")))[1]

    async def song_intent(self, match: IntentMatch) -> str:
        song = match.groups["song"]
        if re.fullmatch(ANY_MUSIC, song, re.IGNORECASE):
            song = self.ctx.settings.get("usual_music")
        return (await self.play_song(song))[1]

    async def another_one(self, match: IntentMatch) -> str | None:
        """ "One more" is only about music while something plays."""
        return await self.control("next") if await self.session() else None

    @on_media_thread
    async def session(self):
        manager = await within(SessionManager.request_async())
        return manager.get_current_session()

    @on_media_thread
    async def control(self, action: str) -> str:
        """Presses the button and says what then really happened."""
        try:
            session = await self.session()
            if session is None:
                if action != "play":
                    return NOTHING_PLAYING
                Controller().tap(Key.media_play_pause)
                return ACTIONS["play"][1] if await self.plays_now(True) else NOTHING_OPEN
            method, reply = ACTIONS[action]
            if action == "pause" and session.get_playback_info().playback_status != Status.PLAYING:
                return NOTHING_PLAYING
            if await within(getattr(session, method)()) is False:
                return "The player didn't react to that."
            if action in ("play", "pause") and not await self.plays_now(action == "play"):
                return DIDNT_START if action == "play" else STILL_PLAYS
            return reply
        except TimeoutError:
            self.ctx.log.warning("Windows' media controls don't answer")
            return NO_ANSWER

    async def plays_now(self, wanted: bool) -> bool:
        """Whether something plays (or nothing does), looked at until it is as wanted."""
        for _ in range(int(FLIPS_WITHIN_SECS / 0.1)):
            session = await self.session()
            playing = bool(session) and session.get_playback_info().playback_status == Status.PLAYING
            if playing == wanted:
                return True
            await asyncio.sleep(0.1)
        return False

    @on_media_thread
    async def playing(self) -> dict | None:
        """What the window's player shows: {title, artist, paused}, or None."""
        session = await self.session()
        info = await within(session.try_get_media_properties_async()) if session else None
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
            Intent(patterns=[rf"pause(?: {MEDIA})?", rf"stop {MEDIA}",
                             rf"(?:close|end) {SOUND}", rf"(?:turn|switch|shut) (?:off {SOUND}|{SOUND} off)"],
                   handler=run("pause"), quick=True, examples=["Pause the music"]),
            Intent(patterns=[rf"(?:resume|unpause)(?: {MEDIA})?", rf"continue {MEDIA}", rf"play(?: {MEDIA})?(?: again)?"],
                   handler=run("play"), quick=True, examples=["Resume the music", "Play"]),
            Intent(patterns=[r"(?:next|skip)(?: (?:the |this )?(?:song|track|video))?", r"skip (?:it|this)",
                             r"skip to the next (?:song|track|video)",
                             r"(?:change|switch) (?:the |this )?(?:music|song|track)",
                             r"(?:play )?(?:another|a different) (?:song|track)"],
                   handler=run("next"), quick=True, examples=["Next song", "Skip"]),
            Intent(patterns=[r"previous", r"(?:previous|last) (?:song|track|video)", r"go back (?:a|one) (?:song|track)",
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
        said = await self.control(args["action"])
        return ToolResult(said, is_error=said not in (ACTIONS[args["action"]][1], NOTHING_PLAYING))

    async def play_song_tool(self, args: dict) -> ToolResult:
        playing, said = await self.play_song(args["query"])
        return ToolResult(said, is_error=not playing)

    async def now_playing_tool(self, args: dict) -> ToolResult:
        return ToolResult(await self.now_playing(), untrusted=True)
