"""Wake word mode: say "Hey Jarvis", then your question; Jarvis answers when you stop talking.

openWakeWord listens for "Hey Jarvis" on the CPU (about 2 ms per 80 ms of audio). After it
hears it, Silero VAD decides when you have finished speaking. The talk key still works.

Note: openWakeWord's ready-made "hey_jarvis" model is licensed for non-commercial use only
(CC BY-NC-SA 4.0). Fine for a personal assistant; train your own model before selling Jarvis.
"""
import asyncio
from collections.abc import Callable

import numpy as np
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams, VADState
from pipecat.frames.frames import InputAudioRawFrame, ProposedUserStoppedSpeakingFrame

from voice.push_to_talk import PushToTalkGate

WAKE_MODEL = "hey_jarvis"
WAKE_THRESHOLD = 0.5
CHUNK_SAMPLES = 1280
SAMPLE_RATE = 16000
STOP_SECS = 0.8
NO_SPEECH_TIMEOUT_SECS = 5
MAX_TURN_SECS = 20


def load_wake_model():
    """Download (once, ~3 MB) and load the "Hey Jarvis" model."""
    from openwakeword.model import Model
    from openwakeword.utils import download_models

    download_models([WAKE_MODEL])
    return Model(wakeword_models=[WAKE_MODEL], inference_framework="onnx")


class WakeWordGate(PushToTalkGate):
    """A push-to-talk gate that also opens by itself when it hears "Hey Jarvis".

    on_wake() is called when the wake word is heard, on_end(had_speech) when the turn
    ends without the talk key: had_speech False means nothing was said after the wake word.
    """

    def __init__(self, gain, model, on_wake: Callable, on_end: Callable[[bool], None],
                 on_level=None):
        super().__init__(gain=gain, on_level=on_level)
        self.model = model
        self.on_wake = on_wake
        self.on_end = on_end
        self.vad = SileroVADAnalyzer(params=VADParams(stop_secs=STOP_SECS))
        self.vad.set_sample_rate(SAMPLE_RATE)
        self.pending = np.zeros(0, dtype=np.int16)
        self.by_wake = False
        self.heard_speech = False
        self.turn_task: asyncio.Task | None = None

    def wake_word_heard(self, frame: InputAudioRawFrame) -> bool:
        """Feed the audio to openWakeWord in 80 ms chunks; True if one chunk scored high."""
        self.pending = np.concatenate([self.pending, np.frombuffer(frame.audio, dtype=np.int16)])
        heard = False
        while len(self.pending) >= CHUNK_SAMPLES:
            chunk, self.pending = self.pending[:CHUNK_SAMPLES], self.pending[CHUNK_SAMPLES:]
            if self.model.predict(chunk)[WAKE_MODEL] >= WAKE_THRESHOLD:
                heard = True
        return heard

    async def start_wake_turn(self):
        self.model.reset()
        self.pending = np.zeros(0, dtype=np.int16)
        self.by_wake = True
        self.heard_speech = False
        await self.press()
        self.on_wake()
        self.turn_task = asyncio.create_task(self.limit_turn())

    async def end_wake_turn(self):
        self.by_wake = False
        if self.turn_task and self.turn_task is not asyncio.current_task():
            self.turn_task.cancel()
        if self.heard_speech:
            had_speech = await self.release()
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

    async def process_frame(self, frame, direction):
        if not isinstance(frame, InputAudioRawFrame) or frame.sample_rate != SAMPLE_RATE:
            await super().process_frame(frame, direction)
            return
        if self.by_wake:
            await super().process_frame(frame, direction)
            state = await self.vad.analyze_audio(frame.audio)
            if state == VADState.SPEAKING:
                self.heard_speech = True
            elif state == VADState.QUIET and self.heard_speech:
                await self.end_wake_turn()
            return
        if not self.held and self.wake_word_heard(frame):
            await self.start_wake_turn()
            return
        await super().process_frame(frame, direction)
