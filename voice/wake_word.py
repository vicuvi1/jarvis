"""Wake word mode: say "Jarvis, what time is it?" in one go; it answers when you stop talking.

While the mic is idle, Silero VAD notices when someone starts talking. The first moment of
what they say is transcribed (Parakeet, on this PC, ~0.1 s) and thrown away unless it starts
with the name (voice/name.py). If it does, a turn opens that includes everything from the
first word, so nobody has to wait after the name. Just "Jarvis" opens an empty turn and waits
for the question.

In a turn, VAD notices short pauses and Pipecat's Smart Turn model (local, CPU, ONNX) listens
to the whole question to decide whether you have finished or are only pausing mid-sentence.
If Smart Turn keeps saying "not finished", a longer silence ends the turn anyway, unless the
last words were a hesitation ("hmm, let me think", "...and"): then it waits once more. Both hear
the audio with the mic gain applied: with "auto", the gain that suits how you said the name.

After Jarvis finishes speaking an answer, a follow-up needs no name for FOLLOW_UP_SECS:
if VAD hears you start talking, a new turn opens (with the last moment of audio, so the first
word isn't cut off). The talk key still works.

Talking over Jarvis (setting "barge_in") opens a turn the same way while Jarvis thinks or
speaks, and the new turn silences it. voice/echo.py has already removed Jarvis's own voice
from the mic audio. What is left of it is far quieter than what the mic heard, and the user's
voice is not, so sound that lost more than MAX_LOST_DB is not trusted.

While another app plays a song, a video or a call (something_plays), the microphone hears that
too: then a sentence needs the name also in a follow-up and while Jarvis speaks. A turn that turned
out to be nothing never makes the time for a follow-up longer (window_ends).

In an open conversation (always_open, "Let's talk") every sentence opens a turn, until it ends.

Push-to-talk mode uses the same gate without listening for the name: the key opens a turn as
always, and only a follow-up or talking over Jarvis is heard without it.
"""
import asyncio
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable

import numpy as np
from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState
from pipecat.audio.turn.smart_turn.base_smart_turn import SmartTurnParams
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams, VADState
from pipecat.frames.frames import InputAudioRawFrame, ProposedUserStoppedSpeakingFrame

from brain.confirm import CUT_SHORT, words_only
from voice.audio import apply_gain, gain_db_for, peak_dbfs
from voice.name import after_name
from voice.parakeet import load_parakeet
from voice.push_to_talk import PRE_ROLL_SECS, PushToTalkGate

SAMPLE_RATE = 16000
SHORT_PAUSE_SECS = 0.2
FALLBACK_PAUSE_SECS = 1.1
NO_SPEECH_TIMEOUT_SECS = 5
MAX_TURN_SECS = 45
HESITATION_EXTRA_SECS = 1.5
HESITATION_HEARD_SECS = 3
HESITATION_MIN_SECS = 0.5
# Said while thinking of the rest; Romanian "stai să mă gândesc" ("let me think") too.
HESITATION = re.compile(r".*\b(hmm+|um+|uh+|erm|let me think|let me see|let me check|i'm thinking|"
                        r"how do i say|what's the word|stai s[aă] m[aă] g[aâ]ndesc|stai putin|stai puțin)")
# "Okay, just", "So don't": the turn model calls it finished, the words don't. Only words that
# hardly ever end a sentence; Romanian "și", "sau", "că", "cu", "din", "dacă"... too.
UNFINISHED = re.compile(r"(?:.* )?(and|or|but|because|if|the|a|my|your|of|just|don't|dont|"
                        r"și|sau|dar|că|să|pentru|cu|în|din|dacă|fiindcă|către|despre)")
RECENT_SECS = 4
CHECK_NAME_AFTER_SECS = (0.8, 1.8)
FIRST_GAIN_DB = 20.0
FOLLOW_UP_SECS = 10
FOLLOW_UP_LEAD_SECS = 0.6
WAKE_LEAD_SECS = 0.9
NAME_AGAIN_EVERY_SECS = 1.5
THINKING_SECS = 20
MAX_LOST_DB = 14
NORMAL_VAD = VADParams(stop_secs=SHORT_PAUSE_SECS, confidence=0.45, start_secs=0.12, min_volume=0.35)
BARGE_IN_VAD = VADParams(stop_secs=SHORT_PAUSE_SECS, confidence=0.5, start_secs=0.16, min_volume=0.4)
SPEAKER_BARGE_IN_VAD = VADParams(stop_secs=SHORT_PAUSE_SECS, confidence=0.7, start_secs=0.18, min_volume=0.55)


def unfinished(said: str) -> bool:
    """The sentence stops in the middle: "So don't", "Search for a hotel and"."""
    words = words_only(said)
    return bool(UNFINISHED.fullmatch(words) or CUT_SHORT.fullmatch(words))


def join_sentences(first: str, second: str) -> str:
    """Two halves of one sentence, without the full stop that speech recognition puts after the
    first: "So don't." and "Don't open it." Two whole sentences keep it."""
    if second[:1].islower() or unfinished(first):
        first = first.rstrip(" .…")
    return f"{first} {second}"


def load_turn_model():
    """Load Smart Turn v3 (ships inside Pipecat, ~8 MB, no download)."""
    from pipecat.audio.turn.smart_turn.local_smart_turn_v3 import LocalSmartTurnAnalyzerV3

    params = SmartTurnParams(stop_secs=FALLBACK_PAUSE_SECS - SHORT_PAUSE_SECS)
    return LocalSmartTurnAnalyzerV3(params=params)


def load_ears(parakeet: bool):
    """Everything the gate needs to listen: returns the turn model; Parakeet stays loaded for later."""
    if parakeet:
        load_parakeet()
    return load_turn_model()


class WakeWordGate(PushToTalkGate):
    """A push-to-talk gate that also opens by itself: when a sentence starts with "Jarvis"
    (transcribe None: never), for a follow-up right after an answer, and when the user talks over Jarvis.

    After a short pause (SHORT_PAUSE_SECS) the turn model is asked whether the user has
    finished; if not, the gate keeps listening until FALLBACK_PAUSE_SECS of silence.
    on_wake() is called just before a turn opens without the key, on_end(had_speech) when the turn
    ends without the talk key: had_speech False means nothing was said after the name.
    """

    # something_plays(): can another app be heard right now? (voice/ducking.py; None: never)
    something_plays: Callable[[], Awaitable[bool]] | None = None
    on_ignored: Callable[[str], None] | None = None  # why a sentence opened no turn ("playing")
    by_name = False  # the newest turn began with the name
    name_only = False  # this sentence began while something played: it needs the name
    window_ends = 0.0  # the time for a follow-up that the open turn interrupted

    def __init__(self, gain, transcribe: Callable[[np.ndarray], str] | None, turn_model, on_wake: Callable,
                 on_end: Callable[[bool], None], on_level=None,
                 echo_lost_db: Callable[[], float] = lambda: 0.0,
                 hear: Callable[[np.ndarray], str] | None = None):
        """echo_lost_db(): how much quieter echo cancelling just made the mic audio.
        hear(samples): speech recognition for the last words of a turn (None: no hesitation check)."""
        super().__init__(gain=gain, on_level=on_level)
        self.transcribe = transcribe
        self.turn_model = turn_model
        self.on_wake = on_wake
        self.on_end = on_end
        self.echo_lost_db = echo_lost_db
        self.profile = {}
        self.vad = SileroVADAnalyzer(params=NORMAL_VAD)
        self.vad.set_sample_rate(SAMPLE_RATE)
        self.turn_model.set_sample_rate(SAMPLE_RATE)
        self.turn_model.update_vad_start_secs(self.vad.params.start_secs)
        self._recent_chunks: deque[np.ndarray] = deque()
        self._recent_samples = 0
        self.talking_secs: float | None = None
        self.checks_left: list[float] = []
        self.turn_gain_db = FIRST_GAIN_DB if gain == "auto" else gain_db_for(np.zeros(0, dtype=np.int16), gain)
        self.by_wake = False
        self.heard_speech = False
        self.speaking = False
        self.turn_task: asyncio.Task | None = None
        self.follow_up_until = 0.0
        self.always_open = False
        self.on_speakers = False
        self.hear = hear
        # is_me(samples): False drops a turn that was opened without the key (setting only_my_voice)
        self.is_me: Callable[[np.ndarray], bool] | None = None
        self.on_stranger: Callable[[], None] | None = None
        self.extended = False
        self.extra_left = 0.0
        self.tap: list[bytes] | None = None  # see process_frame

    def apply_profile(self, profile: dict):
        self.profile = profile
        if self.gain == "auto":
            self.turn_gain_db = profile.get("gain", FIRST_GAIN_DB)

    def listen(self, seconds: float, vad_params: VADParams):
        """For this long, the user's voice opens a turn without the key or wake word."""
        if self.held:
            return
        self.follow_up_until = time.monotonic() + seconds
        if self.vad.params != vad_params:
            self.vad.set_params(vad_params)

    def open_follow_up(self):
        """Jarvis just finished speaking: listen for a follow-up."""
        self.listen(FOLLOW_UP_SECS, NORMAL_VAD)

    def open_while_thinking(self):
        """The answer isn't there yet: the user may add something."""
        self.listen(THINKING_SECS, NORMAL_VAD)

    def open_while_speaking(self):
        """Jarvis is speaking, for as long as it takes: the user may talk over it."""
        self.listen(float("inf"), SPEAKER_BARGE_IN_VAD if self.on_speakers else BARGE_IN_VAD)

    def back_to_window(self):
        """The turn was nothing (a noise, Jarvis's own voice): the time that was left for a
        follow-up goes on. It doesn't start again, or one noise would lead to the next."""
        self.follow_up_until = self.window_ends if self.window_ends != float("inf") else 0.0
        self.window_ends = 0.0

    def close_follow_up(self):
        self.follow_up_until = 0.0
        if self.vad.params is not None and self.vad.params != NORMAL_VAD:
            self.vad.set_params(NORMAL_VAD)

    def _vad_audio(self, raw_bytes: bytes) -> np.ndarray:
        """Apply turn gain for Silero VAD without ever clipping hot/Bluetooth mics into
        square-wave distortion, which would make VAD miss speech."""
        raw = np.frombuffer(raw_bytes, dtype=np.int16)
        gain_db = self.turn_gain_db
        if self.gain == "auto" and len(raw):
            max_safe = max(0.0, -3.0 - peak_dbfs(raw))
            gain_db = min(gain_db, max_safe)
        return apply_gain(raw, gain_db)

    async def press(self):
        """The talk key while a turn is already open by itself: from now on the key decides when
        it ends. What was said so far stays. The time to speak without the key is over: the
        engine opens it again when this turn allows it."""
        self.follow_up_until = self.window_ends = 0.0
        self.name_only = False
        if not self.by_wake:
            before = self._recent_tail(int(PRE_ROLL_SECS * SAMPLE_RATE))
            if len(before) and not self.held:
                self.pre_roll = [InputAudioRawFrame(audio=before.tobytes(), sample_rate=SAMPLE_RATE,
                                                    num_channels=1)]
                self.recent = np.zeros(0, dtype=np.int16)
            await super().press()
            return
        self.by_wake = False
        self.ended_by = ""  # from here on the key decides
        self.turn_model.clear()
        if self.turn_task:
            self.turn_task.cancel()

    async def release(self) -> bool:
        """The talk key was released. The gain that suits this recording is kept for the
        follow-up that may come without the key."""
        samples = np.frombuffer(b"".join(c.audio for c in self.chunks), dtype=np.int16)
        if self.held and len(samples) >= SAMPLE_RATE // 2:
            self.turn_gain_db = gain_db_for(samples, self.gain)
        return await super().release()

    @property
    def recent(self) -> np.ndarray:
        return self._recent_tail(RECENT_SECS * SAMPLE_RATE)

    @recent.setter
    def recent(self, value: np.ndarray):
        self._recent_chunks.clear()
        self._recent_samples = 0
        if len(value):
            trimmed = np.asarray(value, dtype=np.int16)[-RECENT_SECS * SAMPLE_RATE:]
            self._recent_chunks.append(trimmed)
            self._recent_samples = len(trimmed)

    def _recent_tail(self, max_samples: int) -> np.ndarray:
        if max_samples <= 0 or not self._recent_chunks:
            return np.zeros(0, dtype=np.int16)
        parts = []
        total = 0
        for chunk in reversed(self._recent_chunks):
            parts.append(chunk)
            total += len(chunk)
            if total >= max_samples:
                break
        combined = np.concatenate(parts[::-1]) if len(parts) > 1 else parts[0]
        return combined[-max_samples:]

    def remember(self, frame: InputAudioRawFrame):
        """Keep the last RECENT_SECS of audio without copying the full buffer on every frame."""
        samples = np.frombuffer(frame.audio, dtype=np.int16)
        if not len(samples):
            return
        self._recent_chunks.append(samples)
        self._recent_samples += len(samples)
        limit = RECENT_SECS * SAMPLE_RATE
        while len(self._recent_chunks) > 1 and self._recent_samples - len(self._recent_chunks[0]) >= limit:
            self._recent_samples -= len(self._recent_chunks.popleft())

    def guard_after_speaking(self, seconds: float):
        """Hold off mic triggering while Windows/Bluetooth audio buffers finish draining."""
        if seconds > 0:
            self.ignore_until = max(getattr(self, "ignore_until", 0.0), time.monotonic() + seconds)

    def _in_echo_guard(self) -> bool:
        return time.monotonic() < getattr(self, "ignore_until", 0.0) or self.echo_lost_db() > MAX_LOST_DB

    async def listen_for_name(self, frame: InputAudioRawFrame):
        """Someone starts talking: look at their first words, after each time in
        CHECK_NAME_AFTER_SECS or when they pause, whichever comes first."""
        if self.vad.params is not None and self.vad.params != NORMAL_VAD and not self.name_only:
            self.vad.set_params(NORMAL_VAD)
        if self._in_echo_guard():
            self.talking_secs = None
            self.name_only = False
            return
        audio = self._vad_audio(frame.audio)
        state = await self.vad.analyze_audio(audio.tobytes())
        if state == VADState.SPEAKING and self.talking_secs is None:
            self.talking_secs = 0.0
            self.checks_left = list(CHECK_NAME_AFTER_SECS)
        if self.talking_secs is None:
            return
        self.talking_secs += len(audio) / SAMPLE_RATE
        paused = state == VADState.QUIET
        if self.checks_left and (paused or self.talking_secs >= self.checks_left[0]):
            self.checks_left.pop(0)
            await self.check_name(paused)
        if paused:
            self.talking_secs = None
        if self.name_only and (paused or not self.checks_left) and not self.held:
            self.not_named(paused)

    def needs_name(self):
        """The user (or the song) began to talk while another app plays: from here on this
        sentence is treated like one outside the time for a follow-up."""
        self.name_only = True
        self.talking_secs = FOLLOW_UP_LEAD_SECS
        self.checks_left = list(CHECK_NAME_AFTER_SECS)

    def not_named(self, paused: bool):
        """No name in it. A song can go on without a pause: listen for the name again."""
        if self.on_ignored:
            self.on_ignored("playing")
        if paused:
            self.name_only = False
        else:
            self.talking_secs = 0.0
            self.checks_left = [NAME_AGAIN_EVERY_SECS]

    async def check_name(self, paused: bool):
        """Open a turn if the words so far start with the name."""
        said = self._recent_tail(int((self.talking_secs + WAKE_LEAD_SECS) * SAMPLE_RATE))
        gain_db = gain_db_for(said, self.gain)
        hear = self.transcribe or self.hear
        if not hear:
            return
        rest = after_name(await asyncio.to_thread(hear, apply_gain(said, gain_db)))
        if self.muted or self.held or rest is None:
            return
        if self.is_me and not await asyncio.to_thread(self.is_me, said):
            self.talking_secs = None
            if self.on_stranger:
                self.on_stranger()
            return
        self.talking_secs = None
        self.by_name = True
        self.turn_gain_db = gain_db
        if rest or not paused:
            await self.start_turn_with(said)
        else:
            await self.start_wake_turn()

    async def user_started_talking(self, frame: InputAudioRawFrame) -> bool:
        """The mic is open without the key: True when VAD hears the user, not leftover echo."""
        if self._in_echo_guard():
            return False
        audio = self._vad_audio(frame.audio)
        state = await self.vad.analyze_audio(audio.tobytes())
        if state != VADState.SPEAKING:
            return False
        if not self.profile:
            return True
        samples = np.frombuffer(frame.audio, dtype=np.int16).astype(float)
        key = "barge_floor" if self.vad.params in (BARGE_IN_VAD, SPEAKER_BARGE_IN_VAD) else "floor"
        return bool(len(samples) and np.mean(samples ** 2) >= 32768**2 * 10 ** (self.profile[key] / 10))

    async def start_turn_with(self, said: np.ndarray):
        """A turn that begins with audio from just before it opened."""
        await self.start_wake_turn()
        self.chunks.append(InputAudioRawFrame(audio=said.tobytes(), sample_rate=SAMPLE_RATE,
                                              num_channels=1))
        self.heard_speech = True
        self.speaking = True
        self.turn_model.append_audio(apply_gain(said, self.turn_gain_db).tobytes(), True)

    async def start_wake_turn(self):
        self.ended_by = ""
        self.extended = False
        self.extra_left = 0.0
        window_ends, self.follow_up_until = self.follow_up_until, 0.0
        self.name_only = False
        self._recent_chunks.clear()
        self._recent_samples = 0
        self.heard_speech = False
        self.speaking = False
        self.turn_model.clear()
        self.on_wake()
        self.pre_roll.clear()
        await self.press()
        self.window_ends = window_ends
        self.by_wake = True
        self.turn_task = asyncio.create_task(self.limit_turn())

    async def end_wake_turn(self):
        self.by_wake = False
        self.turn_model.clear()
        if self.turn_task and self.turn_task is not asyncio.current_task():
            self.turn_task.cancel()
        if self.heard_speech and not await self.sounds_like_user():
            self.ended_by = "not_my_voice"
            self.held = False
            self.heard_speech = False
            await self.push_frame(ProposedUserStoppedSpeakingFrame())
            had_speech = False
            if self.on_stranger:
                self.on_stranger()
        elif self.heard_speech:
            had_speech = await super().release()
        else:
            self.ended_by = self.ended_by or "no_speech"
            self.held = False
            await self.push_frame(ProposedUserStoppedSpeakingFrame())
            had_speech = False
        self.on_end(had_speech)

    async def cancel(self) -> bool:
        """Mute: also forget a turn opened by the name or a follow-up, the time to speak without
        the key and everything heard lately, so that unmuting starts with nothing."""
        self.by_wake = False
        self.turn_model.clear()
        if self.turn_task and self.turn_task is not asyncio.current_task():
            self.turn_task.cancel()
        self.heard_speech = self.speaking = self.extended = self.name_only = False
        self.follow_up_until = self.window_ends = 0.0
        self.talking_secs = None
        self.recent = np.zeros(0, dtype=np.int16)
        return await super().cancel()

    async def sounds_like_user(self) -> bool:
        if not self.is_me or not self.chunks:
            return True
        samples = np.frombuffer(b"".join(chunk.audio for chunk in self.chunks), dtype=np.int16)
        return await asyncio.to_thread(self.is_me, samples)

    async def limit_turn(self):
        """Give up if nothing is said after the name, and cap very long turns."""
        await asyncio.sleep(NO_SPEECH_TIMEOUT_SECS)
        if self.by_wake and not self.heard_speech:
            self.ended_by = "no_speech"
            await self.end_wake_turn()
            return
        await asyncio.sleep(MAX_TURN_SECS - NO_SPEECH_TIMEOUT_SECS)
        if self.by_wake:
            self.ended_by = "limit"
            await self.end_wake_turn()

    async def turn_finished(self, audio: bytes) -> bool:
        """VAD notices a short pause, then the turn model decides if the user is done."""
        audio = self._vad_audio(audio).tobytes()
        state = await self.vad.analyze_audio(audio)
        paused = self.speaking and state == VADState.QUIET
        if state == VADState.SPEAKING:
            self.heard_speech = True
            self.speaking = True
        elif paused:
            self.speaking = False
        if self.extra_left > 0:
            if self.speaking:
                self.extra_left = 0.0
            else:
                self.extra_left -= len(audio) / 2 / SAMPLE_RATE
                return self.ends(self.extra_left <= 0, "hesitation_wait")
        if self.turn_model.append_audio(audio, self.speaking) == EndOfTurnState.COMPLETE:
            if await self.hesitated():
                self.extra_left = HESITATION_EXTRA_SECS
                return False
            return self.ends(True, "silence")
        if paused:
            verdict, _ = await self.turn_model.analyze_end_of_turn()
            return self.ends(verdict == EndOfTurnState.COMPLETE, "smart_turn")
        return False

    def ends(self, over: bool, why: str) -> bool:
        if over:
            self.ended_by = why
        return over

    async def hesitated(self) -> bool:
        """Once per turn, at the long silence: did the last words trail off ("hmm", "and", "just")?"""
        if self.extended or not self.hear or not self.chunks:
            return False
        samples = np.frombuffer(b"".join(chunk.audio for chunk in self.chunks), dtype=np.int16)
        if len(samples) < int(HESITATION_MIN_SECS * SAMPLE_RATE):
            return False
        self.extended = True
        said = await asyncio.to_thread(self.hear, samples[-HESITATION_HEARD_SECS * SAMPLE_RATE:])
        words = words_only(said)
        return bool(words and (HESITATION.fullmatch(words) or unfinished(said)))

    async def process_frame(self, frame, direction):
        if isinstance(frame, InputAudioRawFrame):
            self.last_audio_at = time.monotonic()
            if self.tap is not None and frame.sample_rate == SAMPLE_RATE:
                self.tap.append(frame.audio)  # "Check my microphone", while the gate is muted
        if (not isinstance(frame, InputAudioRawFrame) or frame.sample_rate != SAMPLE_RATE
                or self.muted):
            await super().process_frame(frame, direction)
            return
        if self.by_wake:
            await super().process_frame(frame, direction)
            if await self.turn_finished(frame.audio):
                await self.end_wake_turn()
            return
        if self.held:
            await super().process_frame(frame, direction)
            return
        self.remember(frame)
        if self.name_only:
            await self.listen_for_name(frame)
        elif self.always_open or time.monotonic() <= self.follow_up_until:
            self.talking_secs = None
            if await self.user_started_talking(frame):
                if not self.always_open and self.something_plays and await self.something_plays():
                    self.needs_name()
                    return
                self.by_name = False
                await self.start_turn_with(self._recent_tail(int(FOLLOW_UP_LEAD_SECS * SAMPLE_RATE)))
        elif self.transcribe:
            await self.listen_for_name(frame)
