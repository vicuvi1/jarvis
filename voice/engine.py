"""Voice engine: the Pipecat pipeline, run in a background thread, reporting events to the UI.

Pipeline:
    mic -> PushToTalkGate -> STT -> CustomWords -> DictationSwitch -> RouterProcessor -> user aggregator
        -> Haiku (plugin tools) -> Piper or Kokoro -> speakers -> assistant aggregator

The router answers plugin intents itself (no Haiku); see brain/pipeline.py. A recording made
with the dictation key stops at the DictationSwitch and is typed instead (voice/dictation.py).
"""
import asyncio
import contextlib
import ctypes
import os
import re
import sys
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from contextlib import suppress
from difflib import SequenceMatcher
from functools import partial

import aiohttp
from loguru import logger
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    ErrorFrame,
    FunctionCallResultFrame,
    FunctionCallsStartedFrame,
    InputAudioRawFrame,
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMMessagesAppendFrame,
    LLMRunFrame,
    LLMTextFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    TTSSpeakFrame,
    TTSTextFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineWorker, ProcessorUnusablePolicy
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.transports.local.audio import LocalAudioTransportParams
from pipecat.workers.runner import WorkerRunner

from brain.confirm import (
    PendingAction,
    interruption_stop,
    is_backchannel,
    is_no,
    is_stop,
    is_yes,
    words_only,
)
from brain.mcp_servers import McpManager
from brain.pipeline import add_mcp_tools, build_brain, ends_with_question
from brain.romanian import language_of
from brain.tool_bridge import ANOTHER_ACTION_WAITING, was_parked
from brain.unfinished import Action, Unfinished, is_lookup
from core import log, offline, providers
from core.alerts import Alert, allowed
from core.approvals import Approvals, new_id
from core.build import build_id
from core.failures import code_of
from core.latency import MARKERS, NEW_TURN_MARKERS
from core.loops import run_loop, spawn
from core.plugin import as_data, result_text
from core.plugin_manager import PluginManager
from core.replies import listed_sources, spoken_part, without_next_steps
from core.turns import TurnLog
from core.usage import log_usage
from core.work import Work, step_title
from voice import room
from voice.audio import (
    CHECK_SILENT_DB,
    ENDPOINT_IDENTITY,
    PORTAUDIO,
    MicRecovery,
    input_devices,
    is_bluetooth_handsfree,
    is_real_microphone,
    microphone_by_endpoint,
    non_bluetooth_microphone,
    real_microphone,
    resolve_microphone,
)
from voice.corrections import apply_corrections
from voice.custom_words import CustomWords, fix_words, parse_words
from voice.delivery import speak_names
from voice.dictation import DictationSwitch, clean_up, edit_command, spoken_commands
from voice.ducking import MusicDucker
from voice.echo import EchoCancellingTransport, QuietAudio, answer_audio
from voice.edge import HOST, EdgeVoice, LocalReplayFrame, Online, plan_speech
from voice.errors import CLAUDE_UNREACHABLE, KEY_REJECTED, OFFLINE, ErrorCategory, describe_error  # noqa: F401
from voice.live_words import head_start, show_words
from voice.my_voice import MyVoice
from voice.name import says_name, without_name
from voice.parakeet import ParakeetSTTService, load_parakeet, transcribe, transcribe_any
from voice.profiles import (
    device_pair,
    is_speaker_output,
    microphone_endpoints,
    microphones_connected,
    same_microphone,
)
from voice.push_to_talk import PushToTalkGate
from voice.room import LIVE_VOICE
from voice.silence import SilentReply
from voice.speech import (
    WARM_CONTEXT,
    change_voice,
    in_pieces,
    make_tts,
    online_for,
    phrases_to_warm,
    pronounce_english,
    takes_voice,
    voice_for,
    warm_phrases,
    warm_up,
    without_signs,
)
from voice.stt import make_stt
from voice.wake_word import (
    BARGE_IN_VAD,
    SPEAKER_BARGE_IN_VAD,
    WakeWordGate,
    join_sentences,
    load_ears,
    load_turn_model,
    unfinished,
)
from voice.written import WrittenPart

EARLY_LOOK_SECS = 0.1
EARLY_PAUSE_MS = 350  # longer than the pause that can end a turn, so the last words are not heard twice
NO_TRANSCRIPT_TIMEOUT_SECS = 10
ANSWER_KEPT_SECS = 0.5  # the most a question waits for the answer it interrupts to be remembered
JOIN_CALL_SECS = 20  # how long Jarvis, who rang, waits for the call's line before it says why
KEPT_CONTEXTS = 64
MIC_SILENT_RESTART_SECS = 8
WATCH_EVERY_SECS = 4
RESTART_DELAY_SECS = 3
RETRY_AFTER_FAILURE_SECS = 30
QUICK_RESTARTS_BEFORE_SLOWING_DOWN = 3
PRIVATE_ON_PC = "Jarvis is in private mode on the PC, so it can't answer the phone now."
NOTHING_TO_SAY = "(Nothing to answer.)"
CUT_ON_PHONE = "(You went on before I answered.)"
HEARD_AT_THE_PC = "(The PC heard you too and answers there.)"
HEARD_TWICE_SECS = 8
SAME_WORDS = 0.8
ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x1
REMOTE_CHANNELS = ("telegram", "phone")
REPLY_PART_SECS = 0.15  # how often the phone gets the answer so far
CHANNEL_OF = {"typed": "typed", "button": "window", "jarvis": "jarvis", "key": "voice", "voice": "voice"}
NO_MICROPHONE = "No microphone found. Plug one in: Jarvis tries again every 30 seconds."
KEEPS_STOPPING = "The voice engine keeps stopping. Trying again every 30 seconds; see logs\\jarvis.log."
GO_ON_NOTE = ("[The user only said \"{said}\" to show they're listening. Go on from where you "
              "were cut off, without repeating what you already said.]")
WRITE_AGAIN_NOTE = ("[A noise cut off your answer before the written part was complete. Give only "
                    "the written part again, from its start: a line with --- and then the text.]")
SPOKEN_ERROR_EVERY_SECS = 20
OWN_WORK = "tasks__"
READ_AFTER_REPLY_SECS = 0.4
LANGUAGE_CHANGED = {"ro": "Bine, vorbim în română.", "en": "Okay, English it is."}
FALSE_CUTS_ALLOWED = 2
# A noise cut off an answer that was not written yet: Claude goes on with it, because a tool that began
# is never cancelled but finishes (brain/unfinished.py). After a third noise the user is told instead.
NOISE_NOTE = ("[A noise cut you off; the user said nothing. Go on with their last request. Never repeat a tool "
              "call that already has a result.]")
QUIET_WAIT_SECS = 30  # how long the outcome of an action waits for a quiet moment
NOISE_CUT_ANSWER = "A noise cut off my answer. Please ask again."
NOT_HEARD = "Didn't catch that. Try again."
STILL_STARTING = "Jarvis is still starting. Try again."
JOIN_SECS = 2.5  # talking again this soon, before the answer began, goes on with the same sentence
WAIT_FOR_REST_SECS = 1.5  # how long "So don't" waits for its other half
TELL_PLAYING_EVERY_SECS = 60
SHORT_PRESS_SECS = 1.0
SHORT_PRESS = "That was very short. Hold the key until you've finished talking."
SILENT_MICROPHONE = ("No sound came from “{mic}”. Check its mute switch, or choose another microphone "
                     "in Settings > Basics.")
WRONG_MICROPHONE = ("I can't hear you: I'm listening to “{mic}”, which isn't a real microphone. "
                    "Connect yours, or choose it in Settings > Basics.")
MAY_HAVE_RUN = "Interrupted while a step was running: it may have finished. Check before asking again."
SAME_CLICK_SECS = 10
CONVERSATION_ENDS_AFTER_SECS = 180
CONVERSATION_OVER = "I'll stop listening now. Say let's talk when you need me."


class NoMicrophone(Exception):
    """Windows lists no input device."""


class EventTap(FrameProcessor):
    """Passes every frame on, and hands frames of the given types to a callback. A callback
    that returns False keeps its frame from going on."""

    def __init__(self, types: tuple, callback: Callable):
        super().__init__()
        self.types = types
        self.callback = callback

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, self.types) and self.callback(frame) is False:
            return
        await self.push_frame(frame, direction)


QUOTES_OTHERS = {"approval", "calendar", "email", "job_done"}


def as_said(text: str) -> dict:
    """An announcement for Claude's conversation. One that can quote an email, an event or a web
    page is marked as data; the others are Jarvis's own words."""
    if getattr(text, "category", "") not in QUOTES_OTHERS:
        return {"role": "assistant", "content": text}
    return {"role": "user", "content": f"[Jarvis told the user this by itself]\n{as_data(text)}"}


class VoiceEngine:
    """Starts, stops and talks to the voice pipeline. Safe to call from any thread.

    Events sent to on_event (dicts): status (loading / idle / listening / thinking /
    speaking), user (transcript), assistant (streamed text), assistant_end, latency, error,
    level (mic volume in dBFS while listening), confirm (prompt waiting for a yes, or None),
    dictation (text to type into the app in front).
    Plugins and MCP servers are loaded on the engine's own event loop the first time it starts.
    """

    def __init__(
        self, on_event: Callable[[dict], None], manager: PluginManager, mcp: McpManager
    ):
        self.send_event = on_event
        self.ducker = MusicDucker()
        self.manager = manager
        self.mcp = mcp
        self.manager.bus.subscribe("announce", self._notification)
        if getattr(manager, "approvals", None) is None:
            manager.approvals = Approvals()
        self.approvals = manager.approvals
        self.manager.bus.subscribe("ask_yes", self._ask_yes)
        self.manager.bus.subscribe("answer_approval", self._approval_from_phone)
        self.manager.bus.subscribe("withdraw_yes", self._withdraw_yes)
        self.manager.bus.subscribe("conversation", self._on_conversation)
        self.conversation = False
        self.conversation_timer: asyncio.TimerHandle | None = None
        self.manager.bus.subscribe("ask", self._on_ask)
        self.manager.bus.subscribe("night_voice", self._on_night_voice)
        self.manager.bus.subscribe("read_aloud", self._on_read_aloud, background=True)
        self.manager.bus.subscribe("call_start", self._on_call_start)
        self.manager.bus.subscribe("live_call", self._on_live_call)
        self.manager.bus.subscribe("live_call_end", self._on_live_call_end)
        self.live_calls: dict[int, object] = {}  # paired phone → its voice/live_call.py LiveCall
        self.heard_by_name = {"pc": ("", 0.0), "phone": ("", 0.0)}
        self.remote_queue: deque[dict] = deque()
        self.asking: asyncio.Future | None = None  # the phone question that is just being asked
        self.remote_turn: dict | None = None
        # From a phone question until Jarvis is done with it: nothing in it opens the
        # microphone here, and its answer isn't heard here unless the user wants that.
        self.answering_phone = False
        self.quiet_contexts: set[str] = set()
        self.answer_marks = 0  # one number per answer whose first write is waited for
        self.request: dict = {}
        self.work: Work | None = None
        self.left_works: list[Work] = []  # talked over, with an action that still runs
        self.tool_cut_off = False
        self.acting: list[Action] = []  # what ran when the user began to talk
        self.turns = TurnLog(manager.db, lambda: manager.app_settings.get("keep_recordings"),
                             keep_text=lambda: manager.app_settings.get("keep_history") is not False)
        self.private = False
        self.switching_privacy = False
        self.turn_opened_by = "key"
        self.headphones = False  # what I say can't come back through the microphone
        self.provider: dict | None = None
        self.plugins_loaded = False
        self.stages: dict[str, float] = {}  # seconds after the start began, for Settings > Speed
        self.status = "loading"
        self.checking = self.cancel_check = False
        self.device_index = None
        self.captures: deque[dict] = deque(maxlen=50)  # see _note_capture
        self.mic_reason = "default"
        self.default_mic = ""  # Windows' default microphone when the engine started
        # The last sentence that went to the router, and one the next words go on with (_join). Both:
        # {"text", "raw", "turn", "turn_id", "ended", "metadata", "held"}; held: it waits here.
        self.sent: dict | None = None
        self.went_on: dict | None = None
        self.rest_timer: asyncio.TimerHandle | None = None
        self.told_playing_at = float("-inf")
        self.starting = False  # the voice pipeline is being built: nothing can be heard yet
        self.mic_recovery = MicRecovery()  # see _recover
        self.mics_at_give_up: list[str] | None = None
        self.pair = ""
        self.muted = False
        self.brain = None
        self.coming_back = False  # see _loop_broke
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=run_loop, args=(self.loop, "the voice engine", self._loop_broke), daemon=True).start()
        self.runner: WorkerRunner | None = None
        self.run_task: asyncio.Task | None = None
        self.session: aiohttp.ClientSession | None = None
        self.gate: PushToTalkGate | None = None
        self.dictation: DictationSwitch | None = None
        self.clean_dictation = False
        self.transcript_tap: EventTap | None = None
        self.turn: dict = {}
        self.turn_seq = 0
        self.contexts: OrderedDict[str, dict] = OrderedDict()
        self.tts = None
        self.speech_plan = None  # voice/edge.py SpeechPlan of the running engine
        # Phase 09/J: how replies are cut for the voice (setting speech_chunking), and the task
        # that makes a few generic replies ahead of time when first_clause is on.
        self.chunking = "first_clause"
        self.warming: asyncio.Task | None = None
        self.live_words_task: asyncio.Task | None = None
        self.stt = None
        self.language = "en"
        self.both = False
        self.hear: Callable | None = None  # Parakeet, when it is the chosen speech recognition
        self.output = None
        self.transport = None
        self.night_volume: int | None = None
        self.cpu_started = 0.0
        self.started_with: tuple[dict, str] | None = None
        self.watch_task: asyncio.Task | None = None
        self.transcript_timeout: asyncio.TimerHandle | None = None
        self.error_spoken_at = 0.0
        self.restart_lock = asyncio.Lock()
        self.restarts_in_a_row = 0
        self.unspoken: list[str] = []
        self.follow_up = False
        self.barge_in = False
        self.asked = ""
        self.reply_given = False
        self.claude_busy = False
        self.tools_running = False
        self.reply_text = ""
        self.part_due: asyncio.TimerHandle | None = None
        self.sources: list[dict] = []
        self.words_spoken = 0
        self.claude_silent = False
        self.speaking = False
        self.writing = False
        self.write_again = False
        self.cut_off = ""
        self.ask_again = False
        self.interrupted_speech = False
        self.false_cuts = 0
        self.last_sent = ("", "")
        self.last_sent_at = 0.0
        self.cut_at: float | None = None
        self.last_talk = None  # gives the end of the conversation before (ui/app.py)
        self.left_unsaid = ""  # the part of Claude's answer that was shown and not said
        self.was_cut = False  # because the user talked on
        self.answer_kept = asyncio.Event()  # no answer is on its way into Claude's memory
        self.answer_kept.set()
        self.rest = ""
        self.go_on_writing = False
        # The phrase the online voice cut short, kept in memory only until it is replayed,
        # a new turn starts or the user stops; and the turn that may no longer offer one.
        self.replay = ""
        self.no_replay_turn: dict | None = None
        # Phase 10. inputs: turns opened so far; waiting_for_words: for each recording sent to
        # speech recognition, the turn number it belongs to and whether it was dictated (results
        # come back in order); words_dictated: the same for the words that came back last.
        # stopped_contexts: speech requests of what the user stopped; their audio is dropped.
        # played_by: who started what is playing (model, instant, question, announcement,
        # recovery, replay).
        self.inputs = 0
        self.answering: Work | None = None  # the request Claude is writing the answer to
        self.waiting_for_words: deque[tuple[int, bool]] = deque(maxlen=8)
        self.words_dictated = False
        # Which press the words being handled belong to, and up to which press Mute threw
        # dictation away before its words came back.
        self.words_input = 0
        self.cancelled_dictation = -1
        self.stopped_contexts: set[str] = set()
        self.played_by = ""

    def on_event(self, event: dict):
        if event["type"] == "status":
            self.status = event["value"]
            self.ducker.follow("listening" if self.conversation else event["value"])
            if event["value"] == "idle":
                if self.gate and not self.speaking and getattr(self.gate, "follow_up_until", 0) == float("inf"):
                    self.gate.close_follow_up()
                if (self.remote_turn or self.remote_queue or self.answering_phone or self.unspoken
                        or self.live_calls):
                    self.loop.call_soon_threadsafe(self._remote_idle)
        if self.private and event["type"] in ("user", "assistant", "assistant_end", "work",
                                              "latency", "performance"):
            event = {**event, "private": True}
        if event["type"] == "status" or (event["type"] == "user" and not self.private):
            self.loop.call_soon_threadsafe(self._tell_plugins, event)
        self.send_event(event)

    def _tell_plugins(self, event: dict):
        """Bus topic "engine": status changes and what the user said (the presenter of the
        report board waits for Jarvis to finish speaking, and stops when the user talks)."""
        asyncio.ensure_future(self.manager.bus.publish("engine", event))

    def start(self, settings: dict, api_key: str):
        self.mic_recovery.reset()  # the user (or the app) asked: automatic recovery may try again
        asyncio.run_coroutine_threadsafe(self._restart(settings, api_key), self.loop)

    def stop(self):
        asyncio.run_coroutine_threadsafe(self.shutdown(), self.loop).result(timeout=10)

    def apply_live(self, settings: dict):
        """Settings the running engine takes without a restart (ui/app.py LIVE)."""
        asyncio.run_coroutine_threadsafe(self._apply_live(settings), self.loop)

    def takes_voice(self, settings: dict) -> bool:
        """Whether the running voice can take these settings of the voice room without a restart."""
        tts = self.tts
        return bool(tts and self.started_with and hasattr(tts, "order") and takes_voice(tts, settings, self._speaks_both(settings)))

    @staticmethod
    def _speaks_both(settings: dict) -> bool:
        return bool(settings.get("both_languages")) and settings["language"] in ("en", "ro")

    @staticmethod
    def _give_second(tts, settings: dict, plan, both: bool):
        """English and Romanian together: Microsoft's voice for the other language speaks what is in it."""
        if not hasattr(tts, "second_for"):
            return
        tts.second = EdgeVoice(plan.second, settings["edge_rate"], settings["edge_pitch"]) if both and plan.second else None
        if tts.second:
            other_language = "ro" if settings["language"] == "en" else "en"
            tts.second_for = lambda text: language_of(text) == other_language
            tts.online = getattr(tts, "online", None) or Online(HOST)

    async def _change_voice(self):
        """The voice room's newest settings, once nobody speaks: a reply keeps the voice it began with."""
        tts = self.tts
        while self.status != "idle" or self.checking:
            if self.tts is not tts:
                return
            await asyncio.sleep(0.1)
        if self.tts is not tts:
            return  # the voice started again meanwhile, with the newest settings
        settings = self.started_with[0]  # several changes can wait here; the last one counts
        if not self.takes_voice(settings):
            return
        both = self._speaks_both(settings)
        old = {*change_voice(tts, settings, both), tts.second} - {None}
        self.speech_plan = plan_speech(settings, both)
        self._give_second(tts, settings, self.speech_plan, both)
        logger.info(f"Voice changed: {', then '.join(self.speech_plan.places)}")
        for voice in old:
            await voice.aclose()

    async def _apply_live(self, settings: dict):
        if self.started_with and any(self.started_with[0].get(key) != settings.get(key) for key in LIVE_VOICE) and self.takes_voice(settings):
            self.started_with = (self.started_with[0] | {key: settings[key] for key in LIVE_VOICE if key in settings}, self.started_with[1])
            spawn(self._change_voice(), "voice change")
        self.follow_up = settings["follow_up"]
        self.barge_in = settings["barge_in"]
        self._set_voice_volume()
        self.ducker.enabled = settings["quiet_music"]
        if not self.ducker.enabled:
            self.ducker.restore()
        if self.started_with:
            self.started_with = ({**self.started_with[0], "follow_up": self.follow_up,
                                  "barge_in": self.barge_in,
                                  "quiet_music": settings["quiet_music"]}, self.started_with[1])

    async def _on_night_voice(self, event: dict):
        self.night_volume = event["volume"]
        self._set_voice_volume()

    def _set_voice_volume(self):
        """The quieter of the setting and the night voice."""
        if self.output:
            percent = min(self.manager.app_settings.get("voice_volume") or 100, self.night_volume or 100)
            self.output.volume = percent / 100

    def run(self, coroutine, timeout: float = 30):
        """Run a coroutine on the engine's loop (where the plugins live) and return its result."""
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop).result(timeout=timeout)

    def submit(self, coroutine):
        """Run a coroutine on the engine's loop without waiting for it (the window's buttons)."""
        asyncio.run_coroutine_threadsafe(coroutine, self.loop)

    def press(self, dictate: bool = False):
        """The talk key went down, or the dictation key (the words are typed, not answered)."""
        asyncio.run_coroutine_threadsafe(self._press(dictate), self.loop)

    def set_muted(self, muted: bool):
        """Mute: the microphone audio is dropped completely, wake word included."""
        self.muted = muted
        asyncio.run_coroutine_threadsafe(self._apply_mute(), self.loop)

    async def _apply_mute(self):
        if not self.gate:
            return
        self.gate.muted = self.muted or self.checking
        if self.muted:
            await self._cancel_turn()

    async def _cancel_turn(self):
        """Mute is not Send: a turn that is still open is thrown away, never transcribed or
        acted on, and dictation whose words are not back yet is not typed. A question that was
        already sent (the key was released) goes on; Stop is what ends an answer."""
        self._cancel_live_words()
        if self._drop_held():
            self._answer_is_over()
            self.on_event({"type": "status", "value": "idle"})
        self.cancelled_dictation = self.inputs
        dictated = self.gate.dictated
        if not await self.gate.cancel():
            return
        if dictated:
            self._note_capture(False)
            await self._after_dictation(False)
        else:
            self._after_turn(False)

    def set_conversation(self, on: bool):
        """Talk freely, without the key or the name, or go back to normal."""
        asyncio.run_coroutine_threadsafe(self.manager.bus.publish("conversation", on), self.loop)

    async def _on_conversation(self, on: bool):
        self.conversation = on
        if self.gate:
            self.gate.always_open = on
        self._conversation_goes_on()
        self.ducker.follow("listening" if on else "idle")
        self.on_event({"type": "conversation", "value": on})

    def _conversation_goes_on(self):
        """Somebody spoke: start counting the silence that ends an open conversation again."""
        if self.conversation_timer:
            self.conversation_timer.cancel()
            self.conversation_timer = None
        if self.conversation:
            self.conversation_timer = self.loop.call_later(
                CONVERSATION_ENDS_AFTER_SECS,
                lambda: asyncio.create_task(self._end_quiet_conversation()))

    async def _end_quiet_conversation(self):
        await self.manager.bus.publish("conversation", False)
        await self._announce(CONVERSATION_OVER)

    def release(self):
        asyncio.run_coroutine_threadsafe(self._release(), self.loop)

    def send_text(self, text: str):
        """A typed question: handled exactly like a spoken one, from the transcript on."""
        asyncio.run_coroutine_threadsafe(self._send_text(text), self.loop)

    def answer_button(self, answer: str):
        if answer in ("yes", "no"):
            asyncio.run_coroutine_threadsafe(self._send_text(answer, how="button"), self.loop)

    def recall(self, note: str):
        """The user opened an old conversation: Claude gets it with the next question."""
        if self.brain and not self.private:
            self.brain.router.recalled = note
            self.brain.router.router.forecast = None

    def set_language(self, language: str):
        """ "Speak Romanian": saved as the language setting, then the engine starts again with
        it (speech recognition, voice, Claude's reply language); the conversation is recalled."""
        asyncio.run_coroutine_threadsafe(self._change_language(language), self.loop)

    async def _change_language(self, language: str):
        if not self.started_with:
            return
        settings, api_key = self.started_with
        said = LANGUAGE_CHANGED[language]
        if settings["language"] == language:
            await self._announce(said)
            return
        self.manager.app_settings.set("language", language)
        self._on_say(said)
        self.unspoken.append(said)
        await self._restart({**settings, "language": language}, api_key)

    def set_private(self, enabled: bool):
        asyncio.run_coroutine_threadsafe(self._change_privacy(enabled), self.loop)

    async def _change_privacy(self, enabled: bool):
        if self.switching_privacy or not self.started_with:
            return
        if enabled == self.private:
            self.on_event({"type": "status", "value": "idle"})
            return
        self.switching_privacy = True
        await self._on_live_call_end({})
        try:
            await self._restart(*self.started_with, privacy=enabled)
        finally:
            self.switching_privacy = False

    async def _restart(self, settings: dict, api_key: str, *, privacy=None, recovery=False):
        """One restart at a time: two at once would leave two pipelines listening. A recovery
        that waited here while Jarvis was stopped does nothing."""
        async with self.restart_lock:
            if recovery and not self.started_with:
                return
            await self._stop()
            if privacy is not None:
                log.PRIVATE_SESSION = self.private = self.manager.private = privacy
                self.turns = TurnLog(None if privacy else self.manager.db,
                                     lambda: self.manager.app_settings.get("keep_recordings"),
                                     self.turns.folder,
                                     lambda: self.manager.app_settings.get("keep_history") is not False)
                self.work = None
                self.turn = {}
                self._new_reply()
                self.rest = ""
                self.last_sent = ("", "")
                self._on_confirm(None)
                self.on_event({"type": "privacy", "enabled": privacy})
            self.claude_busy = self.speaking = self.writing = self.tools_running = False
            self.started_with = (settings, api_key)
            self.on_event({"type": "status", "value": "loading"})
            began = time.perf_counter()
            self.starting = True
            try:
                await self._start(settings, api_key)
            except Exception as error:  # noqa: BLE001
                logger.exception("Voice engine failed to start")
                if isinstance(error, NoMicrophone):
                    self.on_event({"type": "error", "message": str(error)})
                else:
                    self.on_event({"type": "broken", "error": f"{type(error).__name__}: {error}"})
                self.watch_task = asyncio.create_task(self._heal(RETRY_AFTER_FAILURE_SECS))
                return
            finally:
                self.starting = False
            self.stages["ready"] = round(time.perf_counter() - began, 1)
            logger.info(f"Startup: voice engine ready in {self.stages['ready']:.1f} s ({self.stages})")
            self.on_event({"type": "status", "value": "idle"})
            tts = self.tts
            if tts and getattr(tts, "skip_warm_up", False):
                spawn(self._warm_local_fallback(tts), "warming fallback voice")
            if self.chunking == "first_clause" and not self.private:
                self.warming = spawn(warm_phrases(tts, lambda: self._idle_for_warming(tts),
                                                  phrases_to_warm(self.language, self.both)),
                                     "warming generic replies")
            await self._say_unspoken()

    async def _warm_local_fallback(self, tts):
        """Warm the local Kokoro/Piper fallback model once while idle so any online fallback
        answers in ~0.3 s instead of a 1.8 s cold start."""
        await asyncio.sleep(2.0)
        if self.tts is not tts or self.status != "idle" or self.claude_busy:
            return
        try:
            async for _ in tts.run_tts("Done.", "warm-up"):
                if self.tts is not tts or self.status != "idle":
                    break
        except Exception as exc:  # noqa: BLE001 - best-effort background warm-up
            logger.debug(f"Background fallback voice warm-up skipped: {type(exc).__name__}")

    async def _start_mcp(self):
        """The servers are separate programs and can take many seconds: nobody waits for them."""
        await self.mcp.start_all()
        if self.brain and not self.private and self.mcp.tools():
            add_mcp_tools(self.brain, self.manager, self.mcp, self._on_reply)

    def _stt_words(self) -> list[str]:
        """Custom words plus active project, project names, and people with per-bucket quotas."""
        raw = self.manager.app_settings.get("custom_words") or ""
        proj_info = self.manager.plugins.get("projects")
        proj_plugin = getattr(proj_info, "plugin", None) if proj_info and proj_info.status == "loaded" else None
        active_project = str(proj_plugin.current_project_name() or "") if proj_plugin and hasattr(proj_plugin, "current_project_name") else ""
        now = time.monotonic()
        cached = getattr(self, "_stt_words_cache", None)
        if cached and cached[1] == (raw, active_project) and now - cached[0] < 30.0:
            return cached[2]
        words = list(parse_words(raw))
        seen = {w.lower() for w in words}

        def add_word(candidate: str) -> bool:
            cleaned = str(candidate or "").strip()
            if len(cleaned) >= 3 and cleaned.lower() not in seen and len(words) < 50:
                seen.add(cleaned.lower())
                words.append(cleaned)
                return True
            return False

        if active_project:
            add_word(active_project)
        for plugin_name, query, quota in (
            ("projects", "SELECT name FROM projects", 20),
            ("people", "SELECT name FROM people", 25),
        ):
            info = self.manager.plugins.get(plugin_name)
            store = getattr(info, "store", None) if info and info.status == "loaded" else None
            if not store:
                continue
            added = 0
            try:
                for (name,) in store.execute(query):
                    if add_word(name):
                        added += 1
                        if added >= quota or len(words) >= 50:
                            break
            except Exception as error:  # noqa: BLE001
                logger.debug(f"Skipping STT keyterms from {plugin_name}: {type(error).__name__}")
                continue
            if len(words) >= 50:
                break
        self._stt_words_cache = (now, (raw, active_project), words)
        return words

    async def _start(self, settings: dict, api_key: str):
        if providers.missing(settings):
            # Never Claude in its place: the user chose where their words go.
            raise ValueError(providers.GONE)
        # The models load in threads while the plugins start.
        began, self.stages = time.perf_counter(), {}
        both = self.both = bool(settings.get("both_languages")) and settings.get("language") in ("en", "ro")
        wake_word = settings.get("listen_mode") == "wake_word"
        multi_parakeet = (
            both
            or settings.get("stt") == "parakeet-multi"
            or (settings.get("stt") == "parakeet" and settings.get("language") == "ro")
        )
        parakeet = wake_word or multi_parakeet or (settings.get("stt") == "parakeet" and settings.get("language") == "en")
        ears = asyncio.create_task(asyncio.to_thread(load_ears, parakeet and not multi_parakeet))
        if not self.plugins_loaded:
            await self.manager.load_all()
            self.plugins_loaded = True
            self.stages["plugins"] = round(time.perf_counter() - began, 1)
            spawn(self._start_mcp(), "MCP servers")
        devices = await asyncio.to_thread(input_devices)
        if not devices:
            raise NoMicrophone(NO_MICROPHONE)
        self.session = aiohttp.ClientSession()
        self.device_index = await asyncio.to_thread(self._microphone, settings)
        self.pair = await asyncio.to_thread(device_pair, self.device_index)
        self.default_mic = (await asyncio.to_thread(device_pair, None) or "").split(" / ")[0]
        mic_name = self._microphone_name()
        avoided = ""
        if mic_name and not is_real_microphone(mic_name):
            if real := real_microphone(devices, self.default_mic):
                logger.info(f"Audio: '{mic_name}' isn't a real microphone; using '{real['name']}'")
                self.device_index, self.mic_reason, avoided = real["index"], "avoided_virtual", mic_name
                self.pair = await asyncio.to_thread(device_pair, self.device_index)
                mic_name = self._microphone_name()
            else:
                self.mic_reason = "only_virtual"
                self.on_event({"type": "error", "message": WRONG_MICROPHONE.format(mic=mic_name),
                               "reason": "wrong_microphone"})
        bt_hfp = is_bluetooth_handsfree(mic_name)
        pc_mic = non_bluetooth_microphone(devices) if bt_hfp else None
        if bt_hfp and pc_mic and settings["input_device"] is None and not (settings.get("favourite_mic") or ""):
            logger.info(
                f"Audio: avoiding Bluetooth Hands-Free mic '{mic_name}'; using '{pc_mic['name']}' "
                "so earbuds stay in high-quality A2DP stereo"
            )
            self.device_index = pc_mic["index"]
            self.mic_reason = "avoided_handsfree"
            self.pair = await asyncio.to_thread(device_pair, self.device_index)
            bt_hfp = False
            pc_mic = None
        language = self.language = settings["language"]
        self.speech_plan, online = online_for(settings, both)
        plan = self.speech_plan
        transport = self.transport = EchoCancellingTransport(
            LocalAudioTransportParams(
                audio_in_enabled=True,
                audio_out_enabled=True,
                # Pipecat buffers 10 ms blocks before each hardware write.
                audio_out_10ms_chunks=4,
                input_device_index=self.device_index,
            )
        )
        self.follow_up = settings["follow_up"]
        self.barge_in = settings["barge_in"]
        self.ducker.enabled = settings["quiet_music"]
        self.ducker.restore()
        turn_model = await ears
        self.stages["ears"] = round(time.perf_counter() - began, 1)
        hear = transcribe_any if multi_parakeet else transcribe
        self.hear = hear if parakeet else None
        self.gate = WakeWordGate(settings["gain"], hear if wake_word else None, turn_model,
                                 self._on_wake, self._after_turn, on_level=self._on_level,
                                 echo_lost_db=transport.echo.lost_db,
                                 hear=self.hear)
        self.gate.something_plays = self.ducker.plays
        self.gate.on_ignored = self._on_playing
        if settings.get("only_my_voice"):
            self.gate.is_me = (await asyncio.to_thread(MyVoice)).is_me
            self.gate.on_stranger = lambda: self.on_event({"type": "stranger"})
        self.gate.apply_profile(self.manager.app_settings.get("audio_profiles").get(self.pair, {}))
        self.gate.on_speakers = is_speaker_output(self.pair)
        self.headphones = not self.gate.on_speakers and bool(self.pair)
        transport.echo.set_headset_mode(self.headphones)
        self.on_event({
            "type": "audio_profile",
            "speakers": self.gate.on_speakers,
            "pair": self.pair,
            "bluetooth_hfp": bt_hfp,
            "pc_mic": pc_mic["name"] if pc_mic else "",
            # Why this microphone (voice/audio.py resolve_microphone, "avoided_handsfree",
            # "avoided_virtual" or "only_virtual"), and the virtual one that was left alone
            "reason": self.mic_reason,
            "avoided": avoided,
        })
        self.gate.always_open = self.conversation
        self.gate.muted = self.muted
        logger.info("Voice: " + ", then ".join([f"{one.place} ({one.sounds()})" for one in online]
                                               + ([] if plan.online_only else ["this PC"])))
        self.chunking = settings.get("speech_chunking", "first_clause")
        stt, tts = await asyncio.gather(
            asyncio.to_thread(make_stt, settings["stt"], self.session, language, both,
                              self._stt_words()),
            asyncio.to_thread(make_tts, language, settings["tts"], voice_for(settings), online,
                              plan.online_only, self.chunking, room.knobs(settings, "local"), both),
        )
        self.stt = stt
        if isinstance(stt, ParakeetSTTService):
            stt.on_nothing_heard = self._on_nothing_heard
        if hasattr(tts, "add_text_transformer"):
            tts.add_text_transformer(without_signs)
        if language == "en" and hasattr(tts, "add_text_transformer"):
            tts.add_text_transformer(pronounce_english)
        self._give_second(tts, settings, plan, both)
        if hasattr(tts, "style"):
            def style():
                prefs = self.manager.app_settings
                if not prefs.get("plugin.personality.enabled", True):
                    return "friendly"
                return prefs.get("plugin.personality.style", "friendly")

            tts.style = style
        if settings.get("pronunciations") and hasattr(tts, "add_text_transformer"):
            pronounce = speak_names(settings["pronunciations"])

            async def names(text, text_type):
                if self.asked:
                    return text
                return await pronounce(text, text_type)

            tts.add_text_transformer(names)
        await warm_up(tts)
        self.stages["voice"] = round(time.perf_counter() - began, 1)
        if hasattr(tts, "on_speech_failed"):
            tts.on_speech_failed = self._on_speech_failed
        self.tts = tts
        self.contexts.clear()
        self.output = transport.output()
        self._set_voice_volume()
        self.output.on_level = lambda db: self.on_event({"type": "output_level", "value": db})
        self.output.on_gap = lambda: self.on_event({"type": "audio_event", "kind": "gap"})

        @tts.event_handler("on_tts_request")
        async def mark_synthesis(service, context_id, text):
            self._on_synthesis(context_id)

        self.provider = providers.chosen(settings)
        brain = self.brain = build_brain(
            self.manager, api_key, self._on_reply, language, self.mcp, self._on_confirm,
            self.provider, self._on_handled, lambda: self.conversation, both=both,
        )
        brain.router.confirm.unfinished.on_over = self._action_over
        brain.llm.on_writing = lambda draft: self.on_event({"type": "draft", "job": "now", "draft": draft})
        self.answer_kept.set()

        @brain.assistant_aggregator.event_handler("on_assistant_turn_started")
        async def answer_begins(aggregator):
            self.answer_kept.clear()

        @brain.assistant_aggregator.event_handler("on_assistant_turn_stopped")
        async def answer_over(aggregator, message):
            self.answer_kept.set()

        brain.router.change_privacy = self.set_private
        brain.router.take_rest = self.take_rest
        brain.router.last_talk = self.last_talk
        brain.router.interrupt_on_stop = True
        brain.router.change_language = self.set_language
        self.dictation = DictationSwitch(self._on_dictated)
        self.clean_dictation = settings["dictation_cleanup"] and not self.private
        self.transcript_tap = EventTap((TranscriptionFrame,), self._on_transcript)
        pipeline = Pipeline([
            transport.input(),
            self.gate,
            EventTap((ErrorFrame,), self._on_error),
            EventTap((InputAudioRawFrame,), self._on_recording),
            stt,
            EventTap((TranscriptionFrame,), self._on_heard),
            CustomWords(self._stt_words,
                        lambda: self.manager.app_settings.get("corrections")),
            self.dictation,
            self.transcript_tap,
            brain.router,
            brain.user_aggregator,
            EventTap((LLMContextFrame,), lambda frame: self._mark("request")),
            brain.llm,
            SilentReply(self._on_silent),
            EventTap((LLMFullResponseStartFrame, FunctionCallsStartedFrame, LLMTextFrame,
                      LLMFullResponseEndFrame), self._on_llm),
            EventTap((FunctionCallsStartedFrame, FunctionCallResultFrame), self._on_tool),
            WrittenPart(self._on_written),
            tts,
            EventTap(
                (TTSAudioRawFrame, BotStartedSpeakingFrame, BotStoppedSpeakingFrame),
                self._on_audio,
            ),
            self.output,
            EventTap((TTSTextFrame,), self._on_spoken),
            brain.assistant_aggregator,
        ])
        self.runner = WorkerRunner(handle_sigint=False)
        await self.runner.add_workers(PipelineWorker(
            pipeline, cancel_on_idle_timeout=False, idle_timeout_secs=None,
            processor_unusable_policy=ProcessorUnusablePolicy.CANCEL,
        ))
        self.run_task = asyncio.create_task(self.runner.run())
        self.run_task.add_done_callback(self._pipeline_ended)
        self.watch_task = asyncio.create_task(self._watch_mic())

    def _loop_broke(self):
        """The thread everything here runs on stopped for a moment (core/loops.py run_loop) and is about
        to go on. The microphone's and the speakers' streams may not have survived it, so the voice
        part starts again, once. The window says "loading" at once: it must not look ready while it
        can't hear."""
        if self.started_with and not self.coming_back:
            self.coming_back = True
            self.on_event({"type": "status", "value": "loading"})
            self.loop.call_soon(lambda: spawn(self._come_back(), "starting the voice part again"))

    async def _come_back(self):
        try:
            await self._heal()
        finally:
            self.coming_back = False

    def _pipeline_ended(self, task: asyncio.Task):
        """The pipeline stopped without us asking (a part broke): start it again."""
        if task is self.run_task:
            logger.warning("Voice pipeline ended unexpectedly; restarting")
            asyncio.create_task(self._heal())

    async def _watch_mic(self):
        """No audio from the mic for a while (device unplugged, PC woke from sleep), or another
        microphone or output than the one in use: one recovery (_recover)."""
        while True:
            await asyncio.sleep(WATCH_EVERY_SECS)
            if self.status == "idle" and not self.checking:
                pair = await asyncio.to_thread(device_pair, self.device_index)
                changed = await asyncio.to_thread(self._favourite_came) or await asyncio.to_thread(
                    self._real_default_came) or (
                    pair and pair != self.pair and self.started_with and self.status == "idle"
                    and not self.checking and not self.conversation)
                if changed and await self._recover("changed"):
                    return
            silent = self.gate and time.monotonic() - self.gate.last_audio_at > MIC_SILENT_RESTART_SECS
            if silent and await self._recover("silent"):
                return

    async def _recover(self, why: str) -> bool:
        """The one way the microphone is opened again by itself. False: not now (Jarvis was
        stopped or is muted, privacy is switching, a phone has the line, an answer is being
        worked on or spoken, Windows only repeated itself, or the tries ran out). When they
        ran out the window is told once and only the user, or a device that came or went,
        starts it again."""
        if self.mic_recovery.gave_up:
            now = await asyncio.to_thread(microphones_connected)
            if now != self.mics_at_give_up:
                self.mic_recovery.reset()
        answer = self.mic_recovery.may(
            time.monotonic(), stopped=not self.started_with, muted=self.muted,
            private=self.switching_privacy, phone_line=bool(self.live_calls),
            busy=self.checking or self.status not in ("idle", "listening"))
        if answer == "give_up":
            self.mics_at_give_up = await asyncio.to_thread(microphones_connected)
            logger.warning("The audio devices keep changing; waiting for the user")
            self.on_event({"type": "mic_recovery", "state": "gave_up"})
        if answer != "go":
            return False
        if why == "silent":
            logger.warning("No audio from the microphone; restarting the voice engine")
            await self._heal()
        else:
            await self._restart(*self.started_with, recovery=True)
        return True

    def _microphone(self, settings: dict) -> int | None:
        """The device to listen with: the favourite one while it is connected."""
        devices = input_devices()
        saved_id = settings.get("favourite_mic_id") if ENDPOINT_IDENTITY else ""
        if saved_id:
            index, why = microphone_by_endpoint(saved_id, microphone_endpoints(), devices)
            if index is not None:
                self.mic_reason = why
                return index
        index, self.mic_reason = resolve_microphone(
            settings["input_device"], settings.get("favourite_mic") or "", devices)
        return index

    def _microphone_name(self) -> str:
        return (getattr(self, "pair", None) or "").split(" / ")[0]

    def _favourite_came(self) -> bool:
        """The favourite microphone was just connected, and Jarvis is listening with another one."""
        favourite = self.manager.app_settings.get("favourite_mic")
        if not favourite or not self.pair or self.conversation or not self.started_with:
            return False
        now = self._microphone_name()
        return not same_microphone(now, favourite) and any(
            same_microphone(name, favourite) for name in microphones_connected())

    def _real_default_came(self) -> bool:
        """Jarvis picked a microphone itself because Windows' default was a virtual cable; now
        the default is another one, a real one. Only a change counts, so this can't repeat itself."""
        if self.mic_reason != "avoided_virtual" or self.conversation or not self.started_with:
            return False
        now = (device_pair(None) or "").split(" / ")[0]
        return (bool(now) and now != self.default_mic and is_real_microphone(now)
                and not is_bluetooth_handsfree(now))

    async def _heal(self, delay: float = RESTART_DELAY_SECS):
        """Restart after a delay; slower after several quick restarts with nothing heard between."""
        self.restarts_in_a_row += 1
        if self.restarts_in_a_row > QUICK_RESTARTS_BEFORE_SLOWING_DOWN:
            if delay < RETRY_AFTER_FAILURE_SECS:
                self.on_event({"type": "broken", "error": KEEPS_STOPPING})
            delay = max(delay, RETRY_AFTER_FAILURE_SECS)
        await asyncio.sleep(delay)
        if self.started_with:
            await self._restart(*self.started_with, recovery=True)

    async def shutdown(self):
        self.started_with = None
        await self._on_live_call_end({})
        async with self.restart_lock:
            await self._stop()
            log.PRIVATE_SESSION = False
        await asyncio.wrap_future(self.ducker.restore())
        await self.manager.teardown_all()
        await self.mcp.stop_all()

    async def _stop(self):
        self._cancel_transcript_timeout()
        self._cancel_live_words()
        self._stop_waiting_for_rest()
        self.sent = self.went_on = None
        self.waiting_for_words.clear()
        if self.warming:
            self.warming.cancel()
            self.warming = None
        if self.watch_task and self.watch_task is not asyncio.current_task():
            self.watch_task.cancel()
        self.watch_task = None
        if self.runner:
            run_task, self.run_task = self.run_task, None
            await self.runner.cancel()
            await run_task
        self._close_audio()
        if self.remote_turn and not self.remote_turn.get("asked_again"):
            self.remote_turn["asked_again"] = True
            self._remote_waits()
        if self.session:
            await self.session.close()
        for voice in {*getattr(self.tts, "order", ()), getattr(self.tts, "edge", None), getattr(self.tts, "second", None)}:
            if voice and hasattr(voice, "aclose"):
                await voice.aclose()
        if self.brain:
            self.brain.router.confirm.detach()
        self.runner = self.run_task = self.session = self.gate = self.brain = None
        self.dictation = None
        self.transcript_tap = None

    def _prepare_voice(self, text: str = ""):
        """Open the connection of the online voice that will speak while Claude thinks."""
        tts = self.tts
        if not tts or self._phone_is_quiet() or not hasattr(tts, "voice_for"):
            return
        if voice := tts.voice_for("", text):
            voice.prepare()

    def _prepare_brain(self):
        """Open the connection to Claude while the user talks (another provider has no such step)."""
        if prepare := getattr(self.brain and self.brain.llm, "prepare", None):
            prepare()

    def _close_audio(self):
        """PortAudio lists the devices once, when it starts. Ended here, the next start sees a
        microphone that was plugged in since. Never while a stream is still open."""
        transport, self.transport = self.transport, None
        audio = getattr(transport, "_pyaudio", None)
        if not audio:
            return
        if (getattr(getattr(transport, "_input", None), "_in_stream", None)
                or getattr(getattr(transport, "_output", None), "_out_stream", None)):
            return
        try:
            with PORTAUDIO:
                audio.terminate()
        except Exception:  # noqa: BLE001 - a restart must go on
            logger.warning("Couldn't close the audio devices")

    async def _press(self, dictate: bool = False):
        if self.starting:
            self.on_event({"type": "error", "message": STILL_STARTING})
        elif self.gate and not self.checking and not self.switching_privacy:
            self._begin_input(dictate)
            self.reply_given = False
            self._new_reply()
            self.turn_opened_by = "key"
            self.gate.dictated = dictate
            self._stop_work()
            self.on_event({"type": "status", "value": "listening"})
            await self.gate.press()
            if not dictate:
                spawn(self._hear_early(), "early words")
            self._show_live_words(dictate)

    def _cancel_live_words(self):
        if self.live_words_task and not self.live_words_task.done():
            self.live_words_task.cancel()
        self.live_words_task = None

    def _show_live_words(self, dictate: bool):
        """The window (and the bubble while dictating) shows the words while they are said. They
        are made on this PC and never kept or sent; only those of the last pause can become the
        turn's words (voice/live_words.py)."""
        self._cancel_live_words()
        gate, turn = self.gate, self.inputs
        shown = self.manager.app_settings.get("live_words")
        hear, paused = getattr(gate, "hear", None) if shown else None, head_start(gate, self.stt)
        if not hear and not paused:
            return
        self.live_words_task = spawn(
            show_words(gate.so_far, hear,
                       lambda: gate.held and self.gate is gate and self.inputs == turn,
                       lambda text: shown and self.on_event({"type": "hearing", "text": text, "dictate": dictate}), paused),
            "live words")

    async def _hear_early(self):
        """Live mode plans while the user still talks: at each pause it gets the words so far
        (bus topic "early_words"). They are never a turn, and never shown or logged."""
        gate, turn = self.gate, self.inputs
        bus, prefs = self.manager.bus, self.manager.app_settings
        said = {"text": "", "wanted": False}
        await bus.publish("early_words", said)
        if not said["wanted"] or not gate.hear or self.private:
            return
        heard = 0
        while gate.held and self.gate is gate and self.inputs == turn:
            await asyncio.sleep(EARLY_LOOK_SECS)
            samples, heard = gate.at_pause(heard, EARLY_PAUSE_MS)
            if samples is None:
                continue
            text = await asyncio.to_thread(gate.hear, samples)
            text = apply_corrections(fix_words(text, parse_words(prefs.get("custom_words"))),
                                     prefs.get("corrections"))
            if gate.held and self.gate is gate and self.inputs == turn and not self.private:
                await bus.publish("early_words", {"text": text, "wanted": False})

    async def _release(self):
        if not self.gate or not self.gate.held:
            return
        self._cancel_live_words()
        had_speech = await self.gate.release()
        if self.gate.dictated:
            self._note_capture(had_speech)
            await self._after_dictation(had_speech)
        else:
            self._after_turn(had_speech)

    async def _after_dictation(self, had_speech: bool):
        """Wait for the words to be typed; if the STT heard none, go back to idle quietly.
        The key cut off whatever Claude was doing, and dictation asks nothing new."""
        self._answer_is_over()
        if had_speech:
            recording = (self.inputs, True)
            self.waiting_for_words.append(recording)
            self.on_event({"type": "status", "value": "thinking"})
            for _ in range(NO_TRANSCRIPT_TIMEOUT_SECS * 10):
                await asyncio.sleep(0.1)
                # The words came, or they pressed a key again: that turn decides now
                if recording not in self.waiting_for_words or self.inputs != recording[0]:
                    return
            self.waiting_for_words.remove(recording)
            self.words_input, self.words_dictated = recording[0], True
        self.on_event({"type": "status", "value": "idle"})

    def _dictation_over(self):
        """The words were typed. Another turn that already began keeps its own status."""
        if not self.waiting_for_words and not (self.gate and self.gate.held):
            self.on_event({"type": "status", "value": "idle"})

    def _on_dictated(self, text: str):
        if self.words_input <= self.cancelled_dictation:
            self._dictation_over()
            return
        if command := edit_command(text):
            self.on_event({"type": "dictation", "text": "", "command": command})
            self._dictation_over()
            return
        text = spoken_commands(text)
        if self.clean_dictation and self.started_with and self.started_with[1]:
            asyncio.run_coroutine_threadsafe(self._type_cleaned(text), self.loop)
        else:
            self._type(text)

    async def _type_cleaned(self, text: str):
        if not self.started_with:
            self._type(text)
            return
        settings, api_key = self.started_with
        self._type(await clean_up(text, api_key, parse_words(settings["custom_words"]),
                                  on_usage=partial(log_usage, self.manager.db, "dictation")))

    def _type(self, text: str):
        self.on_event({"type": "dictation", "text": text})
        self._dictation_over()

    async def _on_ask(self, data):
        """Bus topic "ask": a plugin asks as if the user had said it (a plain string), or a
        question from the phone ({"text", "request_id", "channel"}). Phone questions wait in
        line: one at a time, never over a conversation at the PC."""
        if isinstance(data, str):
            await self._send_text(data, how="jarvis")
            return
        request = {"text": str(data.get("text", "")).strip(),
                   "request_id": data.get("request_id") or new_id(),
                   "channel": data.get("channel") if data.get("channel") in REMOTE_CHANNELS else "phone",
                   "call": data.get("call"), "late": bool(data.get("late"))}
        if not request["text"]:
            return
        if self.private or self.switching_privacy:
            await self._publish_reply(PRIVATE_ON_PC, request)
            return
        if self._listens_by_name(request["call"]) and self._heard_twice(request["text"], "phone"):
            await self._publish_reply(HEARD_AT_THE_PC, request)
            return
        self.remote_queue.append(request)
        self._next_remote()

    def _listens_by_name(self, device) -> bool:
        return bool(getattr(self.live_calls.get(device), "by_name", None))

    def _heard_twice(self, text: str, where: str) -> bool:
        """The PC's microphone and a phone next to it both hear "Jarvis, set a timer": it runs once.
        where: "pc" or "phone". True: the other one just heard these words too."""
        now = time.monotonic()
        self.heard_by_name[where] = (text, now)
        words, when = self.heard_by_name["phone" if where == "pc" else "pc"]
        return (now - when < HEARD_TWICE_SECS
                and SequenceMatcher(None, words_only(text), words_only(words)).ratio() >= SAME_WORDS)

    def _done_by_phone(self, text: str) -> bool:
        """The PC's microphone heard this sentence. True: a listening phone heard it too and it already
        runs from there. While the phone's one still waits in line, the PC takes it over."""
        if not any(map(self._listens_by_name, self.live_calls)) or not self._heard_twice(text, "pc"):
            return False
        copies = [one for one in self.remote_queue if self._listens_by_name(one["call"])]
        for copy in copies:
            self.remote_queue.remove(copy)
            asyncio.ensure_future(self._publish_reply(HEARD_AT_THE_PC, copy))
        return not copies

    def _next_remote(self):
        """Ask the next phone question if Jarvis is free."""
        if self.private and self.remote_queue:
            for request in list(self.remote_queue):
                asyncio.ensure_future(self._publish_reply(PRIVATE_ON_PC, request))
            self.remote_queue.clear()
            return
        if (self.remote_turn or (self.asking and not self.asking.done())
                or not self.remote_queue or not self.transcript_tap
                or self.status != "idle" or self.claude_busy or self.switching_privacy
                or (self.gate and self.gate.held)):
            return
        request = self.remote_queue.popleft()
        self.asking = asyncio.ensure_future(self._send_text(request["text"], how="phone", request=request))

    def _remote_idle(self):
        """Jarvis is idle: a phone turn that ended without a reply (stop, nothing to say)
        is answered with that, then the next one may go."""
        if self.claude_busy or self.status != "idle":
            return
        if self.remote_turn:
            asyncio.ensure_future(self._publish_reply(self.reply_text.strip() or NOTHING_TO_SAY,
                                                      self.remote_turn))
            self.remote_turn = None
        if call := self.live_calls.get(self.turn.get("call")):
            call.answered(self.turn["request_id"])
        self.answering_phone = False
        if self.unspoken and self.brain:
            # The next phone question waits until these are said: it would make them quiet too.
            asyncio.ensure_future(self._say_unspoken())
            return
        self._next_remote()

    async def _say_unspoken(self):
        """What Jarvis had to say on its own while it couldn't be heard."""
        unspoken, self.unspoken = self.unspoken, []
        for text in unspoken:
            await self.brain.router.push_frame(TTSSpeakFrame(text, append_to_context=False))

    def _remote_waits(self):
        """The user talks or types at the PC during a phone turn: the PC goes first and the
        phone question is asked again after it, unless something was already done for it: that must
        not happen twice, so the phone is told how it went."""
        self.answering_phone = False
        cut, self.remote_turn = self.remote_turn, None
        if not cut:
            return
        going_on = self._unfinished().of_request(cut["request_id"])
        gate = getattr(getattr(self.brain, "router", None), "confirm", None)
        done = [step_title(name).lower() for name, _, result in getattr(gate, "ran", [])
                if not is_lookup(name) and not result.is_error]
        if going_on:
            going_on[-1].tell_phone = True
        elif done:
            spawn(self._publish_reply(self.reply_text.strip() or f"Done: {', '.join(done)}.", cut), "phone reply")
        else:
            self.remote_queue.appendleft(cut)

    def _phone_is_quiet(self) -> bool:
        """The answer to the phone's question is written there, not spoken at the PC."""
        return self.answering_phone and not self.manager.app_settings.get("speak_phone_questions")

    async def _publish_reply(self, text: str, request: dict):
        await self.manager.bus.publish("reply", {"text": text, "request_id": request.get("request_id", ""),
                                                 "channel": request.get("channel", "")})
        answered = getattr(getattr(self.brain, "router", None), "answered", None)
        if answered:
            await answered()

    async def _send_text(self, text: str, how: str = "typed", request: dict | None = None):
        if self.switching_privacy or (self.private and how not in ("typed", "button")):
            return
        if not self.transcript_tap:
            self.on_event({"type": "error", "message": STILL_STARTING})
            return
        now = time.monotonic()
        if (how != "phone" and (how, text) == self.last_sent and not self.reply_given
                and now - self.last_sent_at < SAME_CLICK_SECS):
            return
        if how == "phone":
            self.remote_turn = request
            self.answering_phone = True
            self.quiet_contexts.clear()
        else:
            self._remote_waits()
            request = {"request_id": new_id(), "channel": CHANNEL_OF.get(how, how)}
        self._set_request(request)
        self._cancel_transcript_timeout()
        self._drop_held()
        self.last_sent, self.last_sent_at = (how, text), now
        self._note_unsaid()
        self.turn = self._new_turn(released=time.perf_counter(), typed=True,
                                   read=how == "phone" and not request.get("call"))
        if request.get("call"):
            self.turn.update(call=request["call"], request_id=request["request_id"])
        self._new_reply()
        self.turns.begin(how)
        self.turn["turn_id"] = self.turns.current_id()
        self.turns.set(text=text)
        self._stop_work()
        self._begin_work(text)
        user = {"type": "user", "text": text}
        if how == "phone":
            user["channel"] = request["channel"]
        self.on_event(user)
        self.on_event({"type": "status", "value": "thinking"})
        self._prepare_voice(text)
        self._listen_while_thinking()
        frame = TranscriptionFrame(text=text, user_id="", timestamp=str(time.time()),
                                   finalized=True)
        frame.metadata["origin"] = how
        frame.metadata["request_id"] = request["request_id"]
        frame.metadata["channel"] = request["channel"]
        self.sent = None
        await self._push_turn(frame)

    async def _push_turn(self, frame: TranscriptionFrame):
        """Words that don't come out of speech recognition right now, as a turn of their own. What was
        said of the answer they interrupt goes into Claude's memory first: after the question, Claude
        wouldn't know what "that" is."""
        await self.transcript_tap.broadcast_interruption()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self.answer_kept.wait(), ANSWER_KEPT_SECS)
        await self.transcript_tap.push_frame(ProposedUserStartedSpeakingFrame())
        await self.transcript_tap.push_frame(frame)
        await self.transcript_tap.push_frame(ProposedUserStoppedSpeakingFrame())

    def _set_request(self, request: dict):
        """The turn being answered; plugins see it (ctx.current_request)."""
        self.request = {"request_id": request["request_id"], "channel": request["channel"]}
        if request.get("late"):
            self.request["late"] = True
        self.manager.current_request = dict(self.request)

    def _note_capture(self, had_speech: bool):
        """How this turn was taken, for "Why wasn't I heard?": the way it opened and ended and
        a few lengths, kept for the last 50 in memory only. Never words, sound or a voice
        print, and nothing at all in private chat."""
        gate = self.gate
        if self.private or not gate:
            return
        capture = {"mode": "dictation" if getattr(gate, "dictated", False) else self.turn_opened_by,
                   "ended_by": getattr(gate, "ended_by", "") or "key", "had_speech": had_speech,
                   "waited_ms": getattr(gate, "trailing_ms", None),
                   "asked_again": bool(getattr(gate, "extended", False))}
        self.captures.append(capture)

    def _after_turn(self, had_speech: bool):
        self._note_capture(had_speech)
        self._cancel_live_words()
        if not had_speech:
            if self._send_held():
                return
            # A noise can be too short even to reach recognition. Resume only
            # already generated speech, never start a new tool or model request.
            if self.turn_opened_by == "voice" and self.cut_off and not self.muted and not self.write_again:
                self._nothing_heard()
                return
            self._answer_is_over()
            self._back_to_window()
            self.on_event({"type": "status", "value": "idle"})
            return
        self.waiting_for_words.append((self.inputs, False))
        self.cpu_started = time.process_time()
        self.turn = self._new_turn(released=self.gate.released_at,
                                   endpoint=getattr(self.gate, "trailing_ms", None))
        if self.turn["endpoint"] is not None:
            self.turns.set(endpoint_ms=self.turn["endpoint"])
        self.on_event({"type": "status", "value": "thinking"})
        self._listen_while_thinking()
        self._cancel_transcript_timeout()
        self.transcript_timeout = self.loop.call_later(
            NO_TRANSCRIPT_TIMEOUT_SECS, self._transcript_missing, self.turn)

    def _on_level(self, dbfs: float):
        self.on_event({"type": "level", "value": dbfs})

    def _clear_echo(self):
        echo = getattr(self.output, "echo", None)
        if echo and hasattr(echo, "clear_played"):
            echo.clear_played()

    def _begin_input(self, dictate: bool, lead_secs: float = 0.0):
        """lead_secs: how long the user had been talking before the gate noticed it."""
        self._stop_waiting_for_rest()
        if dictate:
            self._send_held()  # dictated words are never the other half of a question
        self.inputs += 1
        self._cancel_live_words()
        self._cancel_transcript_timeout()
        self.no_replay_turn = self.turn
        self._forget_replay()
        if not dictate:
            self._remote_waits()
            # An instant answer comes right after the words: too late to connect only then.
            self._prepare_voice()
            self._prepare_brain()
        self._note_unsaid()
        self.interrupted_speech = self.speaking and not dictate
        if self.speaking:
            self._clear_echo()
            self.on_event({"type": "audio_event", "kind": "cut", "by": self.played_by})
            self.cut_at = time.perf_counter() - lead_secs
            if not self.claude_busy and self._unspoken():
                self.rest = self._unspoken()
        if self.output:
            self.output.on_first_write = None
            self.output.on_answer_write = None

    def _on_wake(self):
        lead = (SPEAKER_BARGE_IN_VAD if getattr(self.gate, "on_speakers", False) else BARGE_IN_VAD).start_secs
        self._begin_input(False, lead)
        self._remember_cut_off()
        sent = self.sent
        if sent and self.ask_again and time.perf_counter() - lead - sent["ended"] < JOIN_SECS:
            self.went_on = sent
        self.reply_given = False
        self.turn_opened_by = "voice"
        self.gate.dictated = False
        self._stop_work()
        self.on_event({"type": "status", "value": "listening"})
        spawn(self._hear_early(), "early words")
        self._show_live_words(False)

    def _note_unsaid(self):
        """Claude's memory keeps of its answer what was said. The window shows more when the user cut it off, or
        when no voice could say it."""
        self.was_cut = self.status in ("thinking", "speaking") and not self.turn.get("read")
        if (self.was_cut or not self.words_spoken) and self.played_by in ("model", "recovery") and not self.private:
            self.left_unsaid = self._unspoken()

    def _new_reply(self):
        """The user really said something: whatever was cut off no longer matters."""
        if self.left_unsaid and self.brain:
            self.brain.router.left_unsaid, self.brain.router.was_cut = self.left_unsaid, self.was_cut
            self.left_unsaid = ""
        self.reply_text, self.words_spoken = "", 0
        self.sources = []
        self.cut_off, self.ask_again, self.write_again, self.false_cuts = "", False, False, 0
        self.tool_cut_off, self.acting = False, []
        for action in self._unfinished().left:
            action.together = []
        self._forget_replay()

    def _on_speech_failed(self, context_id: str, text: str, category: str, replay: bool):
        """The voice couldn't say a phrase (voice/edge.py). The written answer stays as it is.
        If some of it was heard, the window offers to say it again with the local voice; a
        failure of an older turn, one after the user stopped, or of a phrase made ahead of
        time (warming, never played) offers nothing."""
        if (context_id or "").startswith(WARM_CONTEXT):
            return
        turn = self.contexts.get(context_id or "", self.turn)
        if turn is not self.turn or turn is self.no_replay_turn:
            return
        self.replay = text if replay else ""
        self.on_event({"type": "speech_failed", "category": category, "replay": replay})

    def _forget_replay(self):
        if self.replay:
            self.replay = ""
            self.on_event({"type": "replay_gone"})

    def replay_speech(self):
        """The window's "Say it again": speak the cut phrase once, with the local voice."""
        asyncio.run_coroutine_threadsafe(self._replay_speech(), self.loop)

    async def _replay_speech(self):
        """Only the text already written is spoken again: no command, tool, model request
        or yes runs a second time."""
        text = self.replay
        if not text or not self.brain:
            return
        self._forget_replay()
        self.played_by = "replay"
        await self.brain.router.push_frame(LocalReplayFrame(text, append_to_context=False))

    def say_aloud(self, text: str):
        """The window's "Say it again" under any answer: the spoken part, nothing else."""
        asyncio.run_coroutine_threadsafe(self._say_aloud(spoken_part(text).strip()), self.loop)

    def read_aloud(self, text: str):
        """Read a text the user chose to them, whole. "Stop" ends it like any answer."""
        asyncio.run_coroutine_threadsafe(self._read_aloud(text), self.loop)

    async def _read_aloud(self, text: str):
        if not self.brain or not text.strip():
            return
        await self.brain.router.broadcast_interruption()
        self.played_by = "replay"
        for part in in_pieces(text):
            await self.brain.router.push_frame(TTSSpeakFrame(part, append_to_context=False))

    async def _on_read_aloud(self, event: dict):
        """Asked by voice: the text comes after the short reply, which must not be cut."""
        await asyncio.sleep(READ_AFTER_REPLY_SECS)
        if self.brain:
            for part in in_pieces(event["text"]):
                await self.brain.router.push_frame(TTSSpeakFrame(part, append_to_context=False))

    async def _say_aloud(self, text: str):
        if text and self.brain and not self.speaking:
            self.played_by = "replay"
            await self.brain.router.push_frame(TTSSpeakFrame(text, append_to_context=False))

    def _on_spoken(self, frame: TTSTextFrame):
        """A sentence (or the first few words) was played to the end."""
        self.words_spoken += len(frame.text.split())

    def _remember_cut_off(self):
        """A sound is about to interrupt Jarvis: keep what is needed to go on if it was only
        noise. Either the part of a finished reply that wasn't spoken yet, or that Claude
        hadn't begun to answer, or was still writing. Not while a tool runs: it could do
        something twice."""
        unspoken = self._unspoken()
        self.write_again = self.writing
        self.cut_off = "" if self.claude_busy else unspoken
        self.ask_again = (self.claude_busy and self.claude_silent and not self.tools_running
                          and not unspoken)
        self.tool_cut_off = self.claude_busy and self.tools_running
        self.acting = [action for action in self._unfinished().actions if not action.left]
        self.go_on_writing = (self.claude_busy and not self.claude_silent and not self.tools_running
                              and self.speaking)

    def take_rest(self) -> str:
        """ "Go on": the part of the last answer the user cut off, once."""
        rest, self.rest = self.rest, ""
        return rest

    def _unspoken(self) -> str:
        return " ".join(spoken_part(self.reply_text).split()[self.words_spoken:])

    def _on_nothing_heard(self):
        """Speech recognition found no words in a recording (a cough, a door, music). If the
        user opened another turn since that recording, this result is stale: the newer turn
        decides what happens (it may be a Stop), so nothing is resumed."""
        waiting = self.waiting_for_words
        if waiting and waiting[-1][0] != self.inputs:
            waiting.popleft()
            return
        # The newest recording is in: one before it that a new turn cut off never answers.
        self.words_dictated = bool(waiting) and waiting[-1][1]
        waiting.clear()
        if self.words_dictated:
            self._dictation_over()
            return
        self._nothing_heard()

    def _say_not_heard(self):
        """Trying again doesn't help when Windows gives us a virtual cable for a microphone, when
        the microphone is silent or when the key was let go too soon: say which it was."""
        mic = self._microphone_name()
        event = {"type": "error", "message": NOT_HEARD, "outcome": "not_heard"}
        if mic and not is_real_microphone(mic):
            event |= {"message": WRONG_MICROPHONE.format(mic=mic), "reason": "wrong_microphone"}
        elif self.gate and self.gate.raw_peak is not None and self.gate.raw_peak < CHECK_SILENT_DB:
            event |= {"message": SILENT_MICROPHONE.format(mic=mic or "the microphone"),
                      "reason": "silent_microphone"}
        elif self.turn_opened_by == "key" and self.gate and 0 < self.gate.secs < SHORT_PRESS_SECS:
            event["message"] = SHORT_PRESS
        self.on_event(event)

    def _nothing_heard(self):
        """The sound had no words in it."""
        self._cancel_transcript_timeout()
        if self._send_held():
            return
        self.went_on = None
        self.turn = {}
        if self.turn_opened_by == "key":
            self._say_not_heard()
        elif not self.cut_off:
            self.on_event({"type": "ignored", "why": "no_words"})
        self._go_on()

    def _go_on(self, said: str = ""):
        """Carry on with the answer that was cut off: after a noise (a false cut), or after
        "mm-hmm" (said), which is real speech and doesn't count as a false cut. Text that was already
        written is spoken; else Claude goes on, once the action that still runs is over."""
        cut_off, ask_again, write_again = self.cut_off, self.ask_again, self.write_again
        tool_cut_off, go_on_writing = self.tool_cut_off, said and self.go_on_writing
        self.cut_off, self.ask_again, self.write_again, self.go_on_writing = "", False, False, False
        acting, self.acting, self.tool_cut_off = self.acting, [], False
        self.left_unsaid = ""
        for action in acting:
            action.together = acting
        if any(not action.running.done() for action in acting):
            if not said:
                self.false_cuts += 1
            self._answer_is_over()
            self._back_to_window()
            self.on_event({"type": "status", "value": "idle"})
            return  # _action_over goes on from there
        if not said and (ask_again or write_again or tool_cut_off) and self.false_cuts >= FALSE_CUTS_ALLOWED:
            self.on_event({"type": "error", "message": NOISE_CUT_ANSWER, "outcome": "incomplete"})
            ask_again = write_again = tool_cut_off = False
        ask_again = ask_again or tool_cut_off
        if ask_again:
            for action in acting:
                action.left = False  # Claude tells how it went
        if not cut_off and not ask_again and not write_again and not go_on_writing:
            self._answer_is_over()
            self._back_to_window()
            self.on_event({"type": "status", "value": "idle"})
            return
        if said:
            self.on_event({"type": "audio_event", "kind": "backchannel"})
        else:
            self.false_cuts += 1
            self.on_event({"type": "audio_event", "kind": "false_cut"})
        self.reply_given = True
        self.rest = ""
        if ask_again or write_again:
            self._work_goes_on()
        frame = LLMRunFrame() if said and not tool_cut_off else LLMMessagesAppendFrame(
            messages=[{"role": "user", "content": NOISE_NOTE}], run_llm=True)
        if go_on_writing and not write_again and not cut_off:
            frame = LLMMessagesAppendFrame(
                messages=[{"role": "user", "content": GO_ON_NOTE.format(said=said)}], run_llm=True)
        elif write_again:
            self.brain.router.written = ""
            frame = LLMMessagesAppendFrame(
                messages=[{"role": "user", "content": WRITE_AGAIN_NOTE}], run_llm=True)
        elif cut_off:
            self.reply_text, self.words_spoken = cut_off, 0
            frame = TTSSpeakFrame(cut_off, append_to_context=True)
        self.played_by = "recovery"
        asyncio.create_task(self.brain.router.push_frame(frame))

    def _cancel_transcript_timeout(self):
        if self.transcript_timeout:
            self.transcript_timeout.cancel()
            self.transcript_timeout = None

    def _transcript_missing(self, turn: dict):
        self.transcript_timeout = None
        self.waiting_for_words.clear()
        self.words_dictated = False
        if self.turn is turn and "stt" not in turn:
            if self._send_held():
                return
            self._answer_is_over()
            self.on_event({"type": "status", "value": "idle"})
            self._say_not_heard()

    def _new_turn(self, **values) -> dict:
        """The timings of one turn (core/latency.py MARKERS), counted from its start. Callbacks
        that arrive later hold on to their own turn's dict, so they can never time a newer one."""
        self.turn_seq += 1
        return {"seq": self.turn_seq, **values}

    def _mark(self, name: str):
        if self.turn.get("released") and name not in self.turn and "audio" not in self.turn:
            self.turn[name] = self._ms_since_release()
            if name in NEW_TURN_MARKERS:
                self._save_markers()

    def _save_markers(self):
        self.turns.set(**{f"{name}_ms": self.turn.get(name) for name in NEW_TURN_MARKERS},
                       route=self.turn.get("route"))

    def _markers(self, turn: dict) -> dict:
        """What the window and the latency tables get: the markers and the end-of-speech wait."""
        return {name: turn[name] for name in (*MARKERS, "endpoint", "turn_id", "route") if name in turn}

    def _on_synthesis(self, context_id: str):
        """A request to make speech. Its context belongs to the turn being answered now: sound
        of an older turn's context that arrives late is not this turn's. The first request made
        once the useful answer's text exists starts the answer's voice."""
        turn = self.turn
        if context_id and self._phone_is_quiet():
            self.quiet_contexts.add(context_id)
        if not turn.get("released") or turn.get("over"):
            return
        if context_id and context_id not in self.contexts:
            self.contexts[context_id] = turn
            while len(self.contexts) > KEPT_CONTEXTS:
                self.contexts.popitem(last=False)
        self._mark("synthesis")
        if "answer_text" in turn and "answer_synthesis" not in turn and "answer" not in turn:
            turn["answer_synthesis"] = self._ms_since_release()
            self._save_markers()

    def _before_tool(self):
        """Claude calls a tool: what it said before was an acknowledgement ("Let me check."),
        not the answer, so the answer's timer starts again with the text after the tool."""
        turn = self.turn
        if not turn.get("released"):
            return
        turn.setdefault("tool", self._ms_since_release())
        if "answer" in turn:
            turn.setdefault("filler", turn.pop("answer"))
            self._forget_answer_write(turn)
        turn.pop("answer_text", None)
        turn.pop("answer_synthesis", None)
        turn["route"] = "model+tools"
        self._save_markers()

    def _after_tool(self):
        if self.turn.get("released"):
            self.turn["tool_done"] = self._ms_since_release()
            self._save_markers()

    def _answer_begins(self, route: str):
        """The text of the useful answer exists: an instant reply, or Claude's first words that
        are not followed by a tool."""
        turn = self.turn
        if not turn.get("released"):
            return
        turn.setdefault("route", route)
        if "answer_text" not in turn and "answer" not in turn:
            turn["answer_text"] = self._ms_since_release()
        self._save_markers()

    def mark(self, name: str):
        """The window drew its first sign of having heard the user ("ack")."""
        if name == "ack":
            self.loop.call_soon_threadsafe(self._mark_ack, self.turn)

    def _mark_ack(self, turn: dict | None = None):
        if turn is not None and turn is not self.turn:
            return
        if self.turn.get("released") and "ack" not in self.turn:
            self.turn["ack"] = self._ms_since_release()
            self.turns.set(ack_ms=self.turn["ack"])

    def _forget_answer_write(self, turn: dict):
        """What was taken for the answer was an acknowledgement, or the turn was cut: its sound
        no longer counts as the answer reaching the sound device."""
        for name in ("answer_context", "answer_class", "answer_output"):
            turn.pop(name, None)
        if self.output:
            self.output.on_answer_write = None
        if self.turn is turn:
            self.turns.set(answer_output_ms=None)

    def _answer_written(self, turn: dict, answer_class: type):
        """The first piece of the useful answer's own sound was written to the sound device."""
        if self.turn is not turn or turn.get("answer_class") is not answer_class or "answer_output" in turn:
            return
        turn["answer_output"] = self._ms_since_release()
        self.turns.set(answer_output_ms=turn["answer_output"])

    def _first_write(self, turn: dict):
        if self.turn is not turn or "output" in turn:
            return
        elapsed = turn["output"] = self._ms_since_release()
        self.turns.set(output_ms=elapsed)
        if turn.get("typed"):
            return
        cpu_ms = (time.process_time() - self.cpu_started) * 1000
        cpu = min(100, round(100 * cpu_ms / max(elapsed, 1) / (os.cpu_count() or 1), 1))
        self.on_event({"type": "performance", **self._markers(turn), "cpu": cpu})

    def _ms_since_release(self) -> int:
        return round((time.perf_counter() - self.turn["released"]) * 1000)

    def _on_error(self, frame: ErrorFrame):
        """Shows every error. One from Claude is also spoken: no connection (said after
        every question that needed Claude), a rejected key, no credit, or anything else."""
        from_claude = self.brain is not None and frame.processor is self.brain.llm
        message, spoken, offline = describe_error(frame, self.provider, from_claude)
        from_voice = self.tts is not None and frame.processor is self.tts
        if self.private:
            logger.error("Private chat pipeline error (details omitted)")
        else:
            logger.error(f"Pipeline error: {frame.error}")
        self.turns.set(error=message)
        if from_claude and self.work and self.work.open:
            self.work.finish("failed", message)
            self._show_work()
        error = {"type": "error", "message": message}
        if from_claude or self.claude_busy or self.speaking or self.writing:
            error["turn"] = True
        if offline:
            error["reason"] = "offline"
        self.on_event(error)
        if from_voice and self.status == "thinking" and not (self.claude_busy or self.speaking):
            self._after_speaking()  # nothing will be heard, and the answer is there
        if not from_claude:
            return
        self.writing = False
        self._answer_is_over()
        if self.remote_turn and not self.reply_text.strip():
            self.reply_text = spoken
        self.on_event({"type": "status", "value": "idle"})
        now = time.monotonic()
        if offline or now - self.error_spoken_at > SPOKEN_ERROR_EVERY_SECS:
            self.error_spoken_at = now
            asyncio.create_task(self._answer_offline(spoken) if offline and not self.provider else self._announce(spoken))

    def _on_recording(self, frame: InputAudioRawFrame):
        """What the gate lets through is one whole recording: a new turn in the talk log.
        Dictation is typed, not answered, so it isn't logged."""
        if not frame.metadata.get("dictated"):
            self.turns.begin(self.turn_opened_by, frame.audio, frame.sample_rate)
            self.turns.set(mic=self._microphone_name() or None, stt=self.manager.app_settings.get("stt"))

    def _on_heard(self, frame: TranscriptionFrame):
        """The words exactly as speech recognition heard them, before anything fixes them."""
        if self.waiting_for_words:
            # Pipecat marks the words of the newest recording: one before it that got no answer is over.
            self.words_input, self.words_dictated = self.waiting_for_words[-1 if frame.finalized else 0]
            if frame.finalized:
                self.waiting_for_words.clear()
            else:
                self.waiting_for_words.popleft()
        frame.metadata["dictated"] = self.words_dictated
        if not self.words_dictated:
            frame.finalized = True
            frame.metadata.update(origin="mic", raw=without_name(frame.text.strip()),
                                  named=says_name(frame.text.strip()) or getattr(self.gate, "by_name", False))
            if gate := getattr(getattr(self.brain, "router", None), "confirm", None):
                gate.unsure = frame.metadata.get("unsure", [])
            self.turns.set(heard=frame.text.strip())

    def _on_handled(self, kind: str, detail: str):
        """The router dealt with it without Claude. "ran" follows "confirmed", with the result; "ran
        later" the same, when the user talked while it ran."""
        if kind == "ran later":
            failed = detail.startswith("Error: ")
            self._end_left_step(lambda step: step.get("asked"), "error" if failed else "ok",
                                detail[7:307] if failed else "")
            return
        if kind == "ran":
            failed = detail.startswith("Error: ")
            status, problem = ("error", detail[7:307]) if failed else ("ok", "")
            self.turns.action_result("confirmed", status, problem)
            if self.work:
                self.work.end_running_step(status, problem)
                self._show_work()
            return
        self.turns.answered_by(f"instant: {detail}" if kind == "instant" else kind)
        if kind == "stop":
            self._drop_stopped_speech()
            if detail == "listening":
                self._stop_listening()
        if kind == "quiet":
            self._after_stop()
        if kind == "confirmed":
            self.turns.action("confirmed", "confirmed", {})
        if self.work and self.work.status == "needs_you" and kind in ("confirmed", "declined"):
            self.work.answered(kind == "confirmed")
            if kind == "declined":
                self.work.finish("done", "Left as it was.")
            self._show_work()

    def _begin_work(self, text: str):
        """A new request, unless it is the yes or no the current work is waiting for."""
        if self.work and self.work.status == "needs_you":
            if is_yes(text, self.asked) or is_no(text):
                return
            self.work.finish("cancelled")
            self._show_work()
        self.work = Work("now", text)

    def _stop_work(self):
        """The user speaks or types again, which interrupts what Claude was doing. Looking something up
        ends with that; an action goes on, and its step ends when it does (_action_over). One we can't
        follow is never shown as not done."""
        if not self.work or self.work.status != "working":
            return
        running = [step for step in self.work.steps if step["status"] == "running"]
        going_on = [step for step in running if step.get("asked") or self._unfinished().goes_on(step["id"])]
        for step in running:
            if step not in going_on:
                step["status"] = "stopped" if is_lookup(step["tool"]) else "unknown"
        if going_on:
            self.left_works.append(self.work)
        elif any(step["status"] == "unknown" for step in running):
            self.work.finish("uncertain", MAY_HAVE_RUN)
        else:
            self.work.finish("cancelled")
        self._show_work()

    def _show_work(self):
        """The window shows the steps under the request, from the first one on."""
        if self.work and self.work.steps:
            self.on_event({"type": "work", "work": self.work.snapshot()})
            self._reply_grows()

    def _on_tool(self, frame):
        """The tools Claude uses, and how each one went, for the talk log."""
        if isinstance(frame, FunctionCallsStartedFrame):
            for call in frame.function_calls:
                args = dict(call.arguments or {})
                self.turns.action(call.tool_call_id, call.function_name, args)
                if self.work and not call.function_name.startswith(OWN_WORK):
                    self.work.add_step(call.tool_call_id, call.function_name, args)
            self._show_work()
            return
        self._after_tool()
        result = str(frame.result)
        status, problem, reason = "ok", "", ""
        if was_parked(result):
            status = "asked for a yes"
        elif result == ANOTHER_ACTION_WAITING:
            status, problem = "error", "Not done: one question at a time."
        elif result.startswith("Error: "):
            status, problem, reason = "error", result[7:307], code_of(result[7:])
        if status == "ok" and frame.function_name.startswith("web__"):
            self.sources = [*self.sources, *(one for one in listed_sources(result) if one not in self.sources)][:8]
        self.turns.action_result(frame.tool_call_id, status, problem)
        self._end_left_step(lambda step: step["id"] == frame.tool_call_id, status, problem)
        if self.work:
            self.work.end_step(frame.tool_call_id, "asking" if was_parked(result) else status, problem,
                               reason=reason)
            self._show_work()

    def _on_transcript(self, frame: TranscriptionFrame) -> bool:
        """False: the words were only "mm-hmm" while Jarvis spoke, or a phone next to the PC heard them
        too and does it; they go no further."""
        self._cancel_transcript_timeout()
        self._stop_waiting_for_rest()
        frame.text = without_name(frame.text.strip())
        if frame.metadata.get("origin") == "mic":
            raw = frame.metadata["raw"]
            asked_question = bool(
                self.brain and getattr(self.brain, "context", None)
                and ends_with_question(self.brain.context.messages)
            )
            # "Okay" while Claude thinks (ask_again) must not throw the question away either.
            if ((self.interrupted_speech or self.ask_again) and self.turn_opened_by == "voice" and is_backchannel(raw)
                    and not self.approvals.open and not asked_question):
                self.interrupted_speech = False
                self.turn = {}
                self.turns.set(text=raw, answered_by="backchannel")
                self.went_on = None
                self._go_on(raw)
                return False
            if is_stop(raw):
                frame.text = raw
            elif self.interrupted_speech and interruption_stop(raw):
                frame.text = "Stop."
            elif is_self_echo(
                frame.text,
                getattr(self, "_last_spoken_text", "") or getattr(self, "reply_text", ""),
                time.monotonic() - getattr(self, "_last_spoke_ended", 0.0),
                speaking=getattr(self, "speaking", False),
            ):
                return self._ignore(raw, "echo")
            elif is_noise_filler(frame.text) and not self.approvals.open and not asked_question:
                return self._ignore(raw, "noise")
            if self.interrupted_speech and self.turn_opened_by == "voice" and not self.headphones:
                frame.metadata["over_speech"] = True  # may be my own voice from the speakers
            if self._done_by_phone(frame.text):
                return self._ignore(raw, "phone")
            if self.turn_opened_by == "voice" and not frame.metadata.get("named") and not (
                    asked_question or self.approvals.open):
                frame.metadata["overheard"] = True  # nobody said the name: Claude may stay quiet
            if self._half_a_sentence(frame, asked_question):
                return False
        self._take(frame)
        return True

    def _ignore(self, raw: str, why: str) -> bool:
        """Words that aren't a request ("echo", "noise", "phone"): they go no further, the window
        says why, and they never make the time for a follow-up longer."""
        self.interrupted_speech = False
        self.turns.set(text=raw, answered_by=why)
        self.on_event({"type": "ignored", "why": why})
        if self._send_held():
            return False
        self.went_on = None
        self.turn = {}
        self._back_to_window()
        self.on_event({"type": "status", "value": "idle"})
        return False

    def _back_to_window(self):
        if isinstance(self.gate, WakeWordGate) and not self.gate.held and not self.speaking:
            self.gate.back_to_window()

    def _on_playing(self, why: str):
        """Another app plays and the sentence had no name in it. Said once a minute at most."""
        if time.monotonic() - self.told_playing_at >= TELL_PLAYING_EVERY_SECS:
            self.told_playing_at = time.monotonic()
            self.on_event({"type": "ignored", "why": why})

    def _half_a_sentence(self, frame: TranscriptionFrame, asked_question: bool) -> bool:
        """Puts the half that came before in front of these words. True: these are only a half
        themselves, because the user talks on already or stopped after a word like "just". They
        wait here for the rest. An instant command never waits, and neither does "I don't" after
        Jarvis asked something."""
        before, self.went_on = self.went_on, None
        if is_stop(frame.text):
            if before:
                self.turns.went_on(before["turn_id"], before["text"])
            return False
        if self.approvals.open or not self.gate:  # these words may be the yes or the no
            return False
        if before:
            self._join(before, frame)
        talks_on = (self.gate.held and self.words_input != self.inputs
                    and not getattr(self.gate, "dictated", False))
        stopped = (not talks_on and not asked_question and self.turn_opened_by == "voice" and self.barge_in
                   and not self.answering_phone and unfinished(frame.text))
        router = getattr(getattr(self.brain, "router", None), "router", None)
        if not (talks_on or stopped) or (router and router.route(frame.text) != "ai"):
            return False
        self.went_on = self._sentence(frame, held=True)
        if stopped:
            self.rest_timer = self.loop.call_later(WAIT_FOR_REST_SECS, self._send_held)
        return True

    def _sentence(self, frame: TranscriptionFrame, held: bool) -> dict:
        ended = self.turn.get("released", float("-inf")) - (self.turn.get("endpoint") or 0) / 1000
        return {"text": frame.text, "raw": frame.metadata.get("raw", frame.text), "turn": self.turn,
                "turn_id": self.turns.current_id(), "ended": ended, "metadata": dict(frame.metadata),
                "held": held}

    def _join(self, before: dict, frame: TranscriptionFrame):
        """One sentence out of two halves. When Claude has the first half already (it hadn't begun
        to answer), the router takes that message out: "instead_of"."""
        first = before["metadata"]
        frame.text = join_sentences(before["text"], frame.text)
        frame.metadata["raw"] = join_sentences(before["raw"], frame.metadata.get("raw", ""))
        frame.metadata["unsure"] = [*first.get("unsure", []), *frame.metadata.get("unsure", [])]
        instead_of = first.get("instead_of") if before["held"] else before["text"]
        if instead_of:
            frame.metadata["instead_of"] = instead_of
        if not first.get("overheard"):
            frame.metadata.pop("overheard", None)
        self.turns.went_on(before["turn_id"], before["text"])

    def _send_held(self) -> bool:
        """No other half came after the words that wait: they are the whole request."""
        self._stop_waiting_for_rest()
        if not self.went_on or not self.went_on["held"]:
            return False
        before, self.went_on = self.went_on, None
        if self.turns.current_id() != before["turn_id"]:
            self.turns.went_on(before["turn_id"], before["text"])
        self.turn = before["turn"]
        frame = TranscriptionFrame(text=before["text"], user_id="", timestamp=str(time.time()), finalized=True)
        frame.metadata.update(before["metadata"])
        self._take(frame)
        self.on_event({"type": "status", "value": "thinking"})
        self._listen_while_thinking()
        spawn(self._push_turn(frame), "the held words")
        return True

    def _drop_held(self) -> bool:
        """Stop, mute or another question: the half that waits for the rest is never sent."""
        self._stop_waiting_for_rest()
        held, self.went_on = self.went_on, None
        if not held or not held["held"]:
            return False
        self.turns.set(text=held["text"], answered_by="stop")
        return True

    def _stop_waiting_for_rest(self):
        if self.rest_timer:
            self.rest_timer.cancel()
            self.rest_timer = None

    def _take(self, frame: TranscriptionFrame):
        """These words are a request: the window, the talk log and Jarvis's own state know it."""
        self.interrupted_speech = False
        self.restarts_in_a_row = 0
        if frame.metadata.get("origin") == "mic":
            self._set_request({"request_id": new_id(), "channel": "voice"})
            frame.metadata["request_id"] = self.request["request_id"]
        self._conversation_goes_on()
        self._new_reply()
        if self.turn.get("released") and "stt" not in self.turn:
            self.turn["stt"] = self._ms_since_release()
            self.turn["turn_id"] = self.turns.current_id()
            self.turns.set(stt_ms=self.turn["stt"])
        self.turns.set(text=frame.text)
        self._begin_work(frame.text)
        user = {"type": "user", "text": frame.text, "spoken": True}
        if frame.metadata.get("instead_of"):
            user["went_on"] = True  # the message before it was the first half of this one
        self.on_event(user)
        self.sent = None if is_stop(frame.text) else self._sentence(frame, held=False)
        if is_stop(frame.text):
            self._drop_stopped_speech()
            self._after_stop()
        else:
            self._prepare_voice(frame.text)

    def _unfinished(self) -> Unfinished:
        gate = getattr(getattr(self.brain, "router", None), "confirm", None)
        return getattr(gate, "unfinished", None) or Unfinished()

    async def _action_over(self, action: Action):
        """An action the user talked over has ended (brain/unfinished.py): the talk log, the window and
        Claude hear how, then the user, if it matters. After a noise the answer goes on from here."""
        result = action.result
        status = "unknown" if action.stopped else "error" if result.is_error else "ok"
        self.turns.late_result(action.call_id, status)
        self._end_left_step(lambda step: step["id"] == action.call_id, status,
                            result.content[:300] if status == "error" else "")
        router = getattr(self.brain, "router", None)
        if self.private or not router:
            return
        if action.call_id:
            await router.put_results({action.call_id: result_text(result)})
        if action.stopped:
            return
        if action.tell_phone:
            text = action.told() or f"Done: {step_title(action.name).lower()}."
            await self._publish_reply(text, action.request)
        elif await self._quiet_moment() and action.left:
            if action.said and result.content:
                if action.together:
                    self.reply_given, self.played_by = True, "recovery"
                    await router.say(action.said, result.content)
                else:
                    await router.add_to_context(action.said, result.content)
                    self._on_say(result.content, append_reply=False)
            elif action.together:
                await self._answer_after(action.together)
            elif told := action.told():
                await self.manager.bus.publish("announce", Alert(told, "job_done"))

    async def _answer_after(self, actions: list[Action]):
        """A noise cut off the answer while these ran, and nobody spoke: the last one asks Claude to go on."""
        if any(not action.running.done() for action in actions):
            return
        for action in actions:
            action.left = False
        self.reply_given, self.rest, self.played_by = True, "", "recovery"
        self._work_goes_on()
        await self.brain.router.push_frame(LLMMessagesAppendFrame(
            messages=[{"role": "user", "content": NOISE_NOTE}], run_llm=True))

    def _work_goes_on(self):
        if self.work and not self.work.open:
            self.work.status = "working"

    async def _quiet_moment(self) -> bool:
        """Waits until nobody talks. False when that takes too long, or private chat began."""
        for _ in range(QUIET_WAIT_SECS * 2):
            if self.private or not self.brain:
                return False
            if self.status == "idle" and not self.claude_busy:
                return True
            await asyncio.sleep(0.5)
        return False

    def _end_left_step(self, which: Callable[[dict], bool], status: str, problem: str = ""):
        """A step of a request the user talked over ended after all."""
        for work in list(self.left_works):
            ended = [step for step in work.steps if step["status"] == "running" and which(step)]
            if not ended:
                continue
            for step in ended:
                work.end_step(step["id"], status, problem)
            if not any(step["status"] == "running" for step in work.steps):
                self.left_works.remove(work)
                states = {step["status"] for step in work.steps}
                work.finish("uncertain" if "unknown" in states else "failed" if "error" in states else "done",
                            MAY_HAVE_RUN if "unknown" in states else "")
            if not self.private:
                self.on_event({"type": "work", "work": work.snapshot()})

    def _after_stop(self):
        """The user said "stop", or "okay, thanks": Jarvis is silent already; listen for what they want instead."""
        self.no_replay_turn = self.turn
        self.turn["over"] = True  # a timer that rings minutes later is not this turn's answer
        self._forget_replay()
        self._answer_is_over()
        if not self.gate.held:
            self.on_event({"type": "status", "value": "idle"})
            if self.follow_up and not self.answering_phone:
                self.gate.open_follow_up()

    def _stop_listening(self):
        """ "Stop listening": no time for a follow-up, and an open conversation is over. The key and the name still work."""
        self.reply_given = False
        if self.gate and self.follow_up:
            self.gate.close_follow_up()
        if self.conversation:
            spawn(self.manager.bus.publish("conversation", False), "the end of the conversation")

    def _answer_is_over(self):
        """The new turn ended the answer, with its tools, and no other comes: Jarvis is free for
        the phone's questions, and an open conversation listens again."""
        self.claude_busy = self.tools_running = False
        if self.conversation and isinstance(self.gate, WakeWordGate):
            self.gate.always_open = True

    def _drop_stopped_speech(self):
        """Every speech request made so far belongs to what was stopped: its audio, however
        late it comes (a network chunk, a cached clip), is never played."""
        self.stopped_contexts = set(self.contexts)
        self._clear_echo()

    async def _notification(self, text: str):
        if allowed(self.manager.app_settings, "alerts_voice", text):
            await self._announce(text)

    async def _answer_offline(self, otherwise: str):
        """No connection to Claude: the small model on this PC answers, when the user has one."""
        model, router = self.manager.app_settings.get("offline_model"), getattr(self.brain, "router", None)
        question = getattr(router, "last_question", "")
        said = await offline.answer(question, model) if model and question else ""
        await self._announce(offline.SAID + said if said else otherwise)

    async def _announce(self, text: str):
        """A plugin wants Jarvis to speak on its own (a timer is done, a reminder is due).
        While the engine is (re)starting, it is spoken as soon as the engine is ready, and
        while a phone question is answered without sound, right after that."""
        self._on_say(text, append_reply=False)
        self.played_by = "announcement"
        if self.brain and not self.private:
            await self.brain.router.push_frame(
                LLMMessagesAppendFrame(messages=[as_said(text)], run_llm=False)
            )
        if self.brain and not self._phone_is_quiet():
            await self.brain.router.push_frame(TTSSpeakFrame(text, append_to_context=False))
        else:
            self.unspoken.append(text)

    async def _withdraw_yes(self, callback):
        """Only dismiss a question still owned by this worker."""
        self.approvals.cancel(lambda action: action.run is callback)

    async def _on_call_start(self, event: dict):
        """The calls plugin starts a phone call: its own pipeline, beside the desk one."""
        event["accepted"] = True
        spawn(self._run_call(event), "phone call pipeline")

    async def _run_call(self, event: dict):
        from voice.app_audio import AudioError
        from voice.call_pipeline import run_call

        session = event["session"]
        self.ducker.leave_alone = event["call"].get("process_id")
        try:
            session = await run_call(event["call"], session, event["events"], ready=event["ready"])
        except Exception as error:  # noqa: BLE001 - a broken call must not stop Jarvis
            logger.exception("The phone call failed")
            session.ended = session.ended or "line dropped"
            event["problem"] = str(error) if isinstance(error, AudioError) else ""
        finally:
            self.ducker.leave_alone = None
        if not event["done"].done():
            event["done"].set_result(session)
        event["ready"].set()

    async def _on_live_call(self, event: dict):
        """The user calls Jarvis from a paired phone (plugins/companion). event: device, offer (WebRTC) or
        socket (send, close: the page's own connection), address, ask(words, request_id), by_name (the
        phone only waits for "Jarvis"), first_words() (what Jarvis says first when it was Jarvis who
        called, "" when it wasn't). It gets "answer" (for an offer) and "call"; without a call the phone
        calls the older way."""
        if self.private or self.switching_privacy or not self.brain or not self.started_with:
            return
        settings, http, call = self.started_with[0], aiohttp.ClientSession(), None
        try:
            from voice.live_call import LiveCall, SocketLine

            by_name = (self.hear or transcribe) if event.get("by_name") else None
            if by_name and not self.hear:
                await asyncio.to_thread(load_parakeet)
            socket = SocketLine(*event["socket"]) if event.get("socket") else None
            call = LiveCall(event["ask"], partial(self._cut_call, event["device"]), by_name, socket)
            call.on_talking = self._prepare_brain
            stt, turn_model = await asyncio.gather(
                asyncio.to_thread(make_stt, settings["stt"], http, self.language, self.both, self._stt_words()),
                asyncio.to_thread(load_turn_model))
            words = CustomWords(self._stt_words, lambda: self.manager.app_settings.get("corrections"))
            answer = await call.start(
                event.get("offer"), stt, turn_model, self.hear, words, event.get("address", ""),
                is_me=getattr(self.gate, "is_me", None),
            )
        except Exception:  # noqa: BLE001 - a call that can't start must not stop Jarvis
            logger.exception("The live call couldn't start")
            answer, call = None, await self._drop_call(call)
        if not call or self.private or self.switching_privacy or not self.started_with:
            await http.close()
            await self._drop_call(call)
            return
        await self._on_live_call_end({"device": event["device"]})
        self.live_calls[event["device"]] = call
        event.update(answer=answer, call=call)
        spawn(self._run_live_call(event["device"], call, http), "live call")
        if event.get("first_words"):
            spawn(self._speak_first(event["device"], call, event["first_words"]), "the first words of a call")

    async def _drop_call(self, call):
        if call:
            await call.connection.disconnect()

    async def _speak_first(self, device: int, call, first_words: Callable[[], str]):
        """Jarvis called the phone and the user picked up: Jarvis says why it calls. The voice is heard on
        the phone only, and what the user then says is an ordinary question of this call. The words are
        taken only once they can be said: a line that never joins leaves them to the next one."""
        with suppress(TimeoutError):
            await asyncio.wait_for(call.joined.wait(), JOIN_CALL_SECS)
        if (not call.joined.is_set() or not await self._quiet_moment() or self.live_calls.get(device) is not call
                or call.asked or not (words := first_words())):
            return
        self.quiet_contexts.clear()
        self.answering_phone = True
        request = {"request_id": new_id(), "channel": "phone"}
        self._set_request(request)
        self.turn = self._new_turn(released=time.perf_counter(), typed=True)
        self.turn.update(call=device, request_id=request["request_id"], over=True)
        router = self.brain.router
        await router.push_frame(LLMMessagesAppendFrame(messages=[as_said(words)], run_llm=False))
        await router.push_frame(TTSSpeakFrame(words, append_to_context=False))

    async def _run_live_call(self, device: int, call, http: aiohttp.ClientSession):
        over = threading.Event()
        threading.Thread(target=keep_pc_awake, args=(over,), daemon=True).start()
        try:
            await call.run()
        finally:
            over.set()
            await http.close()
            if self.live_calls.get(device) is call:
                del self.live_calls[device]

    async def _on_live_call_end(self, event: dict):
        """Hang up the call of one phone, or all. The answer being made still comes in the chat."""
        for device in list(self.live_calls):
            if event.get("device") in (None, device):
                self.live_calls.pop(device).hang_up()

    async def _cut_call(self, device: int):
        """The user says something new in their live call: what they asked before ends. Never
        touches a turn at the PC."""
        self.remote_queue = deque(one for one in self.remote_queue if one.get("call") != device)
        if (self.turn.get("call") != device or not self.brain or (self.gate and self.gate.held)
                or (self.status == "idle" and not self.claude_busy)):
            return
        cut, self.remote_turn = self.remote_turn, None
        await self.brain.router.broadcast_interruption()
        self._drop_stopped_speech()
        self._stop_work()
        self._answer_is_over()
        if cut:
            await self._publish_reply(self.reply_text.strip() or CUT_ON_PHONE, cut)
        self.on_event({"type": "status", "value": "idle"})

    async def _ask_yes(self, question: dict):
        """A plugin that is already at work needs a yes for its next step (a protocol that is
        about to send something). run() goes on and returns what to say. It joins the approval
        inbox even while the voice is down or private: the window can answer it, and when it
        expires the plugin is told (declined)."""
        prompt = f"{question['prompt']} Say yes or no."
        action = PendingAction(prompt=prompt, run=question["run"], from_tool=False,
                               preview=question.get("preview", ""),
                               declined=question.get("declined"),
                               source=question.get("source", "job"), job_id=question.get("job_id"),
                               tool=question.get("tool", ""), expires_in=question.get("expires_in"))
        self.approvals.add(action)
        if self.brain and not self.private:
            self.reply_given = True
            await self._announce(prompt)

    def answer_approval(self, approval_id: str, yes: bool):
        """A Yes or No button on one row of the window's approval list."""
        asyncio.run_coroutine_threadsafe(self._answer_approval(approval_id, yes), self.loop)

    async def _approval_from_phone(self, answer: dict):
        """Bus topic "answer_approval": the companion app or Telegram checked its PIN and the
        user's rules for remote approvals; logged with answered_via ("phone" or "telegram")."""
        if (not isinstance(answer, dict) or not answer.get("id") or type(answer.get("yes")) is not bool
                or answer.get("via", "phone") not in ("phone", "telegram")):
            return
        via = answer.get("via", "phone")
        await self._answer_approval(answer["id"], answer["yes"], via)

    async def _answer_approval(self, approval_id: str, yes: bool, via: str = "window"):
        if self.brain:
            await self.brain.router.answer_by_id(approval_id, yes, via)
            return
        action = self.approvals.get(approval_id)
        if action and yes and action.from_tool:  # it needs the voice engine: the question stays open
            self.on_event({"type": "error", "message": "Jarvis is still starting. Press Yes again."})
            return
        action = self.approvals.take(approval_id, "yes" if yes else "no", via)
        if action and yes:
            await self._announce(await action.run())

    def _on_confirm(self, prompt: str | None, preview: str = ""):
        self.asked = prompt or ""
        gate = self.brain.router.confirm if self.brain else None
        self.on_event({"type": "confirm", "id": gate.shown if gate else None, "prompt": prompt, "preview": preview})
        self.loop.call_soon(self._check_unanswered)

    def _check_unanswered(self):
        """The conversation's question ended without an answer (it expired): the work is over."""
        if (self.work and self.work.status == "needs_you" and self.brain
                and not self.brain.router.confirm.voice_waiting):
            self.work.finish("cancelled", "You didn't answer, so I left it.")
            self._show_work()

    def _on_say(self, text: str, *, append_reply: bool = True):
        event = {"type": "assistant", "text": text}
        if text == self.asked:
            event["private"] = True
        elif append_reply:
            self.reply_text += f" {text}"
        self.on_event(event)
        self.on_event({"type": "assistant_end"})

    def _on_reply(self, text: str):
        """An instant reply from a plugin, or the question before a risky action."""
        self.reply_given = True
        self.claude_busy = False
        self.rest = ""
        if self.turn.get("released") and "router" not in self.turn:
            self.turn["router"] = self._ms_since_release()
            self.turns.set(router_ms=self.turn["router"])
        self._answer_begins("confirm" if text == self.asked else "instant")
        self.turns.next_part()
        self.turns.add_reply("[Confirmation requested]" if text == self.asked else text)
        self.turns.save()
        self._on_say(text)
        self.played_by = "question" if text == self.asked else "instant"
        if text == self.asked:
            self.answering_phone = False  # the question is for whoever sits at the PC
            self.loop.call_soon_threadsafe(self._tell_reply, "Please check the confirmation on your PC.")
        else:
            self._reply_done()

    def _reply_done(self):
        """Bus topic "reply": the whole answer to the last question, once it is complete, as
        {"text", "request_id", "channel"} (Telegram and the companion send only the replies
        to their own questions)."""
        if not self.private:
            self.loop.call_soon_threadsafe(self._tell_reply, without_next_steps(self.reply_text.strip()))

    def _reply_grows(self):
        """More words or another step of an answer for the phone."""
        if self.remote_turn and not self.private:
            self.loop.call_soon_threadsafe(self._part_soon)

    def _part_soon(self):
        if not self.part_due:
            self.part_due = self.loop.call_later(REPLY_PART_SECS, self._tell_part)

    def _tell_part(self):
        """Bus topic "reply_part": the answer so far, the step Jarvis is on and all steps so far, as {"text",
        "step", "steps", "request_id", "channel"}. Only while a phone question is being answered; "reply" ends it."""
        self.part_due = None
        if self.private or not self.remote_turn:
            return
        steps = [{key: one.get(key) for key in ("title", "tool", "detail", "status", "sources")}
                 for one in (self.work.steps if self.work else [])]
        step = next((one["title"] for one in reversed(steps) if one["status"] == "running"), "")
        text = without_next_steps(self.reply_text.strip())
        if text or steps:
            asyncio.ensure_future(self.manager.bus.publish("reply_part", {
                "text": text, "step": step, "steps": steps, "request_id": self.remote_turn["request_id"],
                "channel": self.remote_turn["channel"]}))

    def _tell_reply(self, text: str):
        if self.private:
            return
        request = self.remote_turn or self.request
        self.remote_turn = None
        asyncio.ensure_future(self._publish_reply(text, request))

    def _on_llm(self, frame):
        """Shows Claude's reply as it streams, and keeps track of whether Claude is done:
        after a tool call the reply isn't over, the real answer is still to come."""
        if isinstance(frame, LLMFullResponseStartFrame):
            self._prepare_voice()
            self.rest = ""
            self.played_by = "model"
            self.claude_busy = self.claude_silent = True
            self.writing = False
            self.tools_running = False
            self.answering = self.work
            self.reply_text += " "
            choice = getattr(getattr(self.brain, "router", None), "selection", None)
            label = {"claude-sonnet-5-6": "Claude Sonnet", "claude-opus-5-6": "Claude Opus"}
            model = choice.model if choice else ""
            self.turns.answered_by(self.provider["name"] if self.provider else label.get(model, "Claude"))
            self.turns.next_part()
            if self.turn.get("released"):
                self.turn.setdefault("route", "model")
        elif isinstance(frame, FunctionCallsStartedFrame):
            self.tools_running = True
            self._before_tool()
        elif isinstance(frame, LLMTextFrame):
            self.reply_given = True
            self.claude_silent = False
            self.reply_text += frame.text
            if self.turn.get("released") and "llm" not in self.turn:
                self.turn["llm"] = self._ms_since_release()
            if not self.tools_running:
                self._answer_begins("model")
            self.turns.add_reply(frame.text)
            self.on_event({"type": "assistant", "text": frame.text})
            self._reply_grows()
        else:
            self.turns.save()
            self.claude_busy = self.tools_running
            ours = self.work is self.answering  # not the end of an answer a new request cut off
            if ours and self.work and self.work.status == "working" and not self.claude_busy:
                self.work.finish("done")
                self._show_work()
            end = {"type": "assistant_end"}
            if ours and not self.claude_busy:
                self._reply_done()
                if self.sources and not self.private:
                    self.on_event({"type": "sources", "sources": self.sources})
                    self.sources = []
                cost_line = getattr(getattr(self.brain, "router", None), "cost_line", None)
                if cost_line and not self.private:
                    end["cost"] = cost_line()
                    end["why"] = self.brain.router.why()
                    self.turns.set(dollars=self.brain.router.spent)
            self.on_event(end)
            self.writing = False
            left_to_say = re.search(r"\w", self._unspoken())  # a lone emoji makes no sound
            quiet_already = self.status == "idle" and not self.reply_given
            if ours and not (self.claude_busy or self.speaking or left_to_say or quiet_already):
                self._after_speaking()

    def _on_written(self, text: str):
        """A piece of the part that is only shown. The window has it already (_on_llm). The last
        piece can come after the end of the answer: then nothing is being written any more."""
        self.writing = self.claude_busy
        self.brain.router.written += text

    def _on_silent(self):
        """Claude heard that the sentence wasn't meant for Jarvis."""
        self.turn["over"] = True
        self.turns.set(answered_by="quiet")
        self.on_event({"type": "overheard"})
        if not self.conversation and isinstance(self.gate, WakeWordGate):
            self.gate.close_follow_up()  # somebody else is talking: from here on it takes the name
        self.on_event({"type": "status", "value": "idle"})

    def _listen_while_thinking(self):
        """The user isn't done after all ("...and tomorrow"): their voice starts a new turn."""
        if self.barge_in and not self.answering_phone:
            self.gate.open_while_thinking()

    def _listen_for_follow_up(self):
        """Jarvis stopped speaking. After a finished reply (not a timer, reminder or error
        it spoke on its own) the mic opens for a few seconds without the key or wake word."""
        if self.follow_up and self.reply_given and not self.claude_busy:
            self.reply_given = False
            if not self.answering_phone:
                self.gate.open_follow_up()

    def _on_audio(self, frame):
        """False: audio of speech the user stopped; it goes no further."""
        if isinstance(frame, TTSAudioRawFrame):
            context_id = getattr(frame, "context_id", None) or ""
            if context_id in self.stopped_contexts:
                return False
            if context_id in self.quiet_contexts:
                frame.__class__ = QuietAudio
            turn = self.contexts.get(context_id, self.turn)
            if call := self.live_calls.get(turn.get("call")):
                call.play(frame)
            if turn is not self.turn or turn.get("over") or not ("stt" in turn or turn.get("typed")):
                return
            now = self._ms_since_release()
            if "audio" not in turn:
                turn["audio"] = now
                if self.output:
                    self.output.on_first_write = partial(self._first_write, turn)
                self.turns.set(llm_ms=turn.get("llm"), audio_ms=turn["audio"])
                if not turn.get("typed"):
                    self.on_event({"type": "latency", **self._markers(turn)})
            if "answer" not in turn and "answer_synthesis" in turn:
                turn["answer"] = now
                self._save_markers()
                self.turns.set(**self._voice_details())
                if context_id and self.output and type(frame) is TTSAudioRawFrame:
                    self.answer_marks += 1
                    turn["answer_context"] = context_id
                    turn["answer_class"] = answer_audio(self.answer_marks)
                    self.output.on_answer_write = (
                        self.answer_marks, partial(self._answer_written, turn, turn["answer_class"]))
            elif "answer" not in turn and "tool" in turn and "filler" not in turn:
                turn["filler"] = now
                self._save_markers()
            if context_id and context_id == turn.get("answer_context") and type(frame) is TTSAudioRawFrame:
                frame.__class__ = turn["answer_class"]
        elif isinstance(frame, BotStartedSpeakingFrame):
            self.speaking = True
            self.on_event({"type": "status", "value": "speaking"})
            if self.barge_in and self.false_cuts < FALSE_CUTS_ALLOWED and not self.answering_phone:
                self.gate.open_while_speaking()
            elif isinstance(self.gate, WakeWordGate):
                self.gate.always_open = False
                self.gate.close_follow_up()
        else:
            self.speaking = False
            self._last_spoke_ended = time.monotonic()
            if self.reply_text:
                self._last_spoken_text = self.reply_text
            if self.cut_at is not None:
                self.turns.set(interrupt_ms=round((time.perf_counter() - self.cut_at) * 1000))
                self.cut_at = None
            if self.output:
                self.output.last_write = None
            if not (self.gate and self.gate.held):
                self._after_speaking()

    def _idle_for_warming(self, tts) -> bool:
        """Generic replies are made ahead of time only with the candidate chunking, outside
        private mode, by the voice that is running, and only while nothing else happens."""
        return (self.chunking == "first_clause" and not self.private and self.tts is tts
                and self.status == "idle" and not self.claude_busy
                and not (self.gate and self.gate.held))

    def _voice_details(self) -> dict:
        """Which build, language and voice made the answer's first sound: no text, no device."""
        return {"build": build_id(), "language": self.language,
                "speech_chunking": getattr(self, "chunking", "current"),
                "tts_engine": voice_name(self.tts),
                "cache_hit": getattr(self.tts, "from_cache", None),
                "fallback": getattr(self.tts, "fallback", None) or None}

    def _after_speaking(self):
        """Jarvis is quiet. Claude may still use a tool, or write the part that is only shown."""
        self.on_event({"type": "status", "value": "thinking" if self.writing else "idle"})
        if isinstance(self.gate, WakeWordGate):
            self.gate.close_follow_up()
            self.gate.guard_after_speaking(playback_guard(getattr(self, "pair", "")))
            if self.claude_busy:
                self._listen_while_thinking()
            self._listen_for_follow_up()
            if self.conversation:
                self.gate.always_open = True
                self.gate.open_follow_up()


POST_SPEAK_GUARD_SECS = 0.30
POST_SPEAK_BT_GUARD_SECS = 0.45
SELF_ECHO_WINDOW_SECS = 1.8


def playback_guard(pair: str) -> float:
    """Only shorten the acoustic tail for explicitly wired headphones."""
    output = (pair or "").lower().split(" / ")[-1]
    if any(w in output for w in ("buds", "airpod", "bluetooth", "hands-free", "wh-", "wf-")):
        return POST_SPEAK_BT_GUARD_SECS
    if ("headphones" in output or "headset" in output) and any(
            w in output for w in ("wired", "3.5mm", "realtek", "high definition audio", "usb audio", "analog")
    ) and "wireless" not in output:
        return 0.15
    return POST_SPEAK_BT_GUARD_SECS if "headset" in output else POST_SPEAK_GUARD_SECS


def is_self_echo(heard: str, spoken: str, elapsed_secs: float, speaking: bool = False) -> bool:
    """True when a mic transcript arriving during or right after Jarvis spoke is just
    residual echo of Jarvis's own words: at least 2 words, 65 % of them one after the other in
    the tail of what Jarvis just said. The words after a question are an answer: "Shall I take
    the red one or the blue one?" "The blue one." """
    if not heard or not spoken:
        return False
    if not speaking and (elapsed_secs < 0 or elapsed_secs > SELF_ECHO_WINDOW_SECS
                         or spoken.rstrip().endswith("?")):
        return False
    heard_words = re.findall(r"[^\W_]+", heard.lower())
    if len(heard_words) < 2:
        return False
    spoken_words = re.findall(r"[^\W_]+", spoken.lower())[-18:]
    in_a_row = SequenceMatcher(None, heard_words, spoken_words, autojunk=False).find_longest_match().size
    return in_a_row >= 2 and in_a_row / len(heard_words) >= 0.65


NOISE_FILLERS = frozenset({"uh", "um", "mm", "mmm", "hmm", "hmmm", "hm", "er", "ah", "mhm", "uhh", "uhm", "umm", "oh",
                           "ă", "ăă", "ăăă", "îî", "îm"})


def is_noise_filler(text: str) -> bool:
    """True when the entire transcript is a single hesitation sound ("Uh", "Um", "Mm.")."""
    words = re.findall(r"[^\W_]+", (text or "").lower())
    return len(words) == 1 and words[0] in NOISE_FILLERS


def keep_pc_awake(until: threading.Event):
    """A phone that talks to a sleeping PC gets no answer. Windows ties this wish to its thread, so it ends here."""
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        until.wait()


def voice_name(tts) -> str | None:
    """ "edge" for the online voice, else the local service's name ("kokoro", "piper")."""
    if tts is None:
        return None
    if getattr(tts, "last_voice", None):
        return tts.last_voice
    for kind in type(tts).__mro__:
        if kind.__name__.endswith("TTSService") and kind.__name__ != "TTSService":
            return kind.__name__.removesuffix("TTSService").lower()
    return type(tts).__name__.lower()
