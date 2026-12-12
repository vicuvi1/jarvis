"""Wake word mode: say "Hey Jarvis", then your question; Jarvis answers when you stop talking.

openWakeWord listens for "Hey Jarvis" on the CPU (about 2 ms per 80 ms of audio). After it
hears it, Silero VAD notices short pauses and Pipecat's Smart Turn model (local, CPU, ONNX)
listens to the whole question to decide whether you have finished or are only pausing
mid-sentence. If Smart Turn keeps saying "not finished", a longer silence ends the turn anyway.
Both hear the audio with the mic gain applied: with "auto", the gain that brings the
"Hey Jarvis" you just said to -3 dBFS, so a quiet mic still ends the turn.
After Jarvis finishes speaking an answer, a follow-up needs no "Hey Jarvis" for FOLLOW_UP_SECS:
if VAD hears you start talking, a new turn opens (with the last moment of audio, so the first
word isn't cut off). The window closes as soon as Jarvis speaks again, so it never hears its
own voice. The talk key still works.

Push-to-talk mode uses the same gate without the wake word model (setting "follow_up"): the
key opens a turn as always, and only a follow-up is heard without it.

Note: openWakeWord's ready-made "hey_jarvis" model is licensed for non-commercial use only
(CC BY-NC-SA 4.0). Fine for a personal assistant; train your own model before selling Jarvis.
"""
import asyncio
import time
from collections.abc import Callable

import numpy as np
from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState
from pipecat.audio.turn.smart_turn.base_smart_turn import SmartTurnParams
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams, VADState
from pipecat.frames.frames import InputAudioRawFrame, ProposedUserStoppedSpeakingFrame

from voice.audio import apply_gain, gain_db_for
from voice.push_to_talk import PushToTalkGate

WAKE_MODEL = "hey_jarvis"
WAKE_THRESHOLD = 0.5
CHUNK_SAMPLES = 1280
SAMPLE_RATE = 16000
SHORT_PAUSE_SECS = 0.2
FALLBACK_PAUSE_SECS = 1.5
NO_SPEECH_TIMEOUT_SECS = 5
MAX_TURN_SECS = 20
RECENT_SECS = 2
FOLLOW_UP_SECS = 6
FOLLOW_UP_LEAD_SECS = 0.6


def load_wake_model():
    """Download (once, ~3 MB) and load the "Hey Jarvis" model."""
    from openwakeword.model import Model
    from openwakeword.utils import download_models

    download_models([WAKE_MODEL])
    return Model(wakeword_models=[WAKE_MODEL], inference_framework="onnx")


def load_turn_model():
    """Load Smart Turn v3 (ships inside Pipecat, ~8 MB, no download)."""
    from pipecat.audio.turn.smart_turn.local_smart_turn_v3 import LocalSmartTurnAnalyzerV3

    params = SmartTurnParams(stop_secs=FALLBACK_PAUSE_SECS - SHORT_PAUSE_SECS)
    return LocalSmartTurnAnalyzerV3(params=params)


class WakeWordGate(PushToTalkGate):
    """A push-to-talk gate that also opens by itself: when it hears "Hey Jarvis" (model None:
    never), and for a follow-up right after an answer.

    After a short pause (SHORT_PAUSE_SECS) the turn model is asked whether the user has
    finished; if not, the gate keeps listening until FALLBACK_PAUSE_SECS of silence.
    on_wake() is called when the wake word is heard, on_end(had_speech) when the turn
    ends without the talk key: had_speech False means nothing was said after the wake word.
    """

    def __init__(self, gain, model, turn_model, on_wake: Callable,
                 on_end: Callable[[bool], None], on_level=None):
        super().__init__(gain=gain, on_level=on_level)
        self.model = model
        self.turn_model = turn_model
        self.on_wake = on_wake
        self.on_end = on_end
        self.vad = SileroVADAnalyzer(params=VADParams(stop_secs=SHORT_PAUSE_SECS))
        self.vad.set_sample_rate(SAMPLE_RATE)
        self.turn_model.set_sample_rate(SAMPLE_RATE)
        self.turn_model.update_vad_start_secs(self.vad.params.start_secs)
        self.pending = np.zeros(0, dtype=np.int16)
        self.recent = np.zeros(0, dtype=np.int16)
        self.turn_gain_db = 0.0
        self.by_wake = False
        self.heard_speech = False
        self.speaking = False
        self.turn_task: asyncio.Task | None = None
        self.follow_up_until = 0.0

    def open_follow_up(self):
        """Jarvis just finished speaking: listen for a follow-up without the wake word."""
        if not self.held:
            self.follow_up_until = time.monotonic() + FOLLOW_UP_SECS

    def close_follow_up(self):
        """Jarvis started speaking: stop listening, or the mic would hear Jarvis itself."""
        self.follow_up_until = 0.0

    async def release(self) -> bool:
        """The talk key was released. The gain that suits this recording is kept for the
        follow-up that may come without the key."""
        samples = np.frombuffer(b"".join(c.audio for c in self.chunks), dtype=np.int16)
        if self.held and len(samples) >= SAMPLE_RATE // 2:
            self.turn_gain_db = gain_db_for(samples, self.gain)
        return await super().release()

    def wake_word_heard(self, frame: InputAudioRawFrame) -> bool:
        """Feed the audio to openWakeWord in 80 ms chunks; True if one chunk scored high.
        The last RECENT_SECS of audio are kept either way."""
        samples = np.frombuffer(frame.audio, dtype=np.int16)
        self.recent = np.concatenate([self.recent, samples])[-RECENT_SECS * SAMPLE_RATE:]
        if not self.model:
            return False
        self.pending = np.concatenate([self.pending, samples])
        heard = False
        while len(self.pending) >= CHUNK_SAMPLES:
            chunk, self.pending = self.pending[:CHUNK_SAMPLES], self.pending[CHUNK_SAMPLES:]
            if self.model.predict(chunk)[WAKE_MODEL] >= WAKE_THRESHOLD:
                heard = True
        return heard

    async def follow_up_started(self, frame: InputAudioRawFrame) -> bool:
        """True when, inside the follow-up window, VAD hears the user start talking."""
        if time.monotonic() > self.follow_up_until:
            return False
        audio = apply_gain(np.frombuffer(frame.audio, dtype=np.int16), self.turn_gain_db)
        return await self.vad.analyze_audio(audio.tobytes()) == VADState.SPEAKING

    async def start_follow_up_turn(self):
        lead = self.recent[-int(FOLLOW_UP_LEAD_SECS * SAMPLE_RATE):]
        await self.start_wake_turn(keep_gain=True)
        self.chunks.append(InputAudioRawFrame(audio=lead.tobytes(), sample_rate=SAMPLE_RATE,
                                              num_channels=1))
        self.heard_speech = True
        self.speaking = True

    async def start_wake_turn(self, keep_gain: bool = False):
        if self.model:
            self.model.reset()
        self.follow_up_until = 0.0
        if not keep_gain:
            self.turn_gain_db = gain_db_for(self.recent, self.gain)
        self.recent = np.zeros(0, dtype=np.int16)
        self.pending = np.zeros(0, dtype=np.int16)
        self.by_wake = True
        self.heard_speech = False
        self.speaking = False
        self.turn_model.clear()
        await self.press()
        self.on_wake()
        self.turn_task = asyncio.create_task(self.limit_turn())

    async def end_wake_turn(self):
        self.by_wake = False
        self.turn_model.clear()
        if self.turn_task and self.turn_task is not asyncio.current_task():
            self.turn_task.cancel()
        if self.heard_speech:
            had_speech = await super().release()
        else:
            self.held = False
            await self.push_frame(ProposedUserStoppedSpeakingFrame())
            had_speech = False
        self.on_end(had_speech)

    async def limit_turn(self):
        """Give up if nothing is said after the wake word, and cap very long turns."""
        await asyncio.sleep(NO_SPEECH_TIMEOUT_SECS)
        if self.by_wake and not self.heard_speech:
            await self.end_wake_turn()
            return
        await asyncio.sleep(MAX_TURN_SECS - NO_SPEECH_TIMEOUT_SECS)
        if self.by_wake:
            await self.end_wake_turn()

    async def turn_finished(self, audio: bytes) -> bool:
        """VAD notices a short pause, then the turn model decides if the user is done."""
        audio = apply_gain(np.frombuffer(audio, dtype=np.int16), self.turn_gain_db).tobytes()
        state = await self.vad.analyze_audio(audio)
        paused = self.speaking and state == VADState.QUIET
        if state == VADState.SPEAKING:
            self.heard_speech = True
            self.speaking = True
        elif paused:
            self.speaking = False
        if self.turn_model.append_audio(audio, self.speaking) == EndOfTurnState.COMPLETE:
            return True
        if paused:
            verdict, _ = await self.turn_model.analyze_end_of_turn()
            return verdict == EndOfTurnState.COMPLETE
        return False

    async def process_frame(self, frame, direction):
        if isinstance(frame, InputAudioRawFrame):
            self.last_audio_at = time.monotonic()
        if (not isinstance(frame, InputAudioRawFrame) or frame.sample_rate != SAMPLE_RATE
                or self.muted):
            await super().process_frame(frame, direction)
            return
        if self.by_wake:
            await super().process_frame(frame, direction)
            if await self.turn_finished(frame.audio):
                await self.end_wake_turn()
            return
        if not self.held and self.wake_word_heard(frame):
            await self.start_wake_turn()
            return
        if not self.held and await self.follow_up_started(frame):
            await self.start_follow_up_turn()
            return
        await super().process_frame(frame, direction)
