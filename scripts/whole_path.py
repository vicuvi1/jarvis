"""From the end of a sentence to Jarvis's first sound, through everything the app really runs: noise
handling, the end of a turn, Parakeet, the instant commands and the voice. Only the microphone and
the speakers are pretend ones, so nothing is heard and nobody has to talk.

    python scripts/whole_path.py                   # instant commands, about a minute and a half, free
    python scripts/whole_path.py --online-voice slow   # as if Microsoft's voice needed 2 s
    python scripts/whole_path.py --online-voice dead   # as if it never answered
    python scripts/whole_path.py --no-race         # the way before 0.17.0: the online voice alone, up to 2.5 s
    python scripts/whole_path.py --claude          # questions for Claude: paid, about a cent each

It uses an empty profile of its own: no history, memories or settings of the user. The spoken sentences and
answers are made up; the answers go to Microsoft's voice as in the app. Not measured: the delay of the
real microphone, Bluetooth and speakers.
"""
import argparse
import asyncio
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

INSTANT = ["What time is it?", "What's the volume?", "Set a timer for five minutes.", "How much time is left?",
           "What's fifteen percent of two hundred and forty?", "Can you hear me?", "What windows are open?",
           "What's playing?", "What are my notes?", "What's the date today?"]
FOR_CLAUDE = ["Why is the sky blue?", "Tell me something about otters.", "How do I boil an egg?",
              "Which is bigger, Mars or Venus?", "What should I cook tonight?"]
PLUGINS = {"clock", "timers", "system", "media", "windows", "quick", "notes", "conversation", "personality"}
MIC_RATE = 16000
LOUD = 300
BLOCK_SECS = 0.02


class PretendAudio:
    """Stands in for PortAudio: say() is heard by the microphone, and the first loud sound the speakers
    get after it is timed."""

    def __init__(self):
        self.waiting = np.zeros(0, dtype=np.int16)
        self.lock = threading.Lock()
        self.said_at = self.heard_at = None

    def get_format_from_width(self, width):
        return width

    def terminate(self):
        pass

    def open(self, **options):
        return Microphone(self, options) if options.get("input") else Speakers(self, options)

    def say(self, sound: np.ndarray):
        with self.lock:
            self.waiting, self.said_at, self.heard_at = sound, None, None


class Stream:
    def __init__(self, audio: PretendAudio, options: dict):
        self.audio, self.options, self.on = audio, options, False

    def start_stream(self):
        self.on = True

    def stop_stream(self):
        self.on = False

    def close(self):
        self.on = False


class Microphone(Stream):
    def get_input_latency(self):
        return 0.02

    def start_stream(self):
        super().start_stream()
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        size, noise = self.options["frames_per_buffer"], np.random.default_rng(1)
        due = time.perf_counter()
        while self.on:
            with self.audio.lock:
                block, self.audio.waiting = self.audio.waiting[:size], self.audio.waiting[size:]
                if len(block) and not len(self.audio.waiting):
                    self.audio.said_at = time.perf_counter()
            sound = noise.normal(0, 12, size)
            sound[:len(block)] += block
            self.options["stream_callback"](sound.astype(np.int16).tobytes(), size, None, None)
            due += size / self.options["rate"]
            time.sleep(max(0, due - time.perf_counter()))


class Speakers(Stream):
    def get_output_latency(self):
        return 0.02

    def write(self, sound: bytes):
        loud = np.abs(np.frombuffer(sound, dtype=np.int16).astype(int)).max(initial=0) > LOUD
        if loud and self.audio.said_at and not self.audio.heard_at:
            self.audio.heard_at = time.perf_counter()
        time.sleep(len(sound) / 2 / self.options["rate"])


async def spoken_by_a_stranger(sentences: list[str]) -> list[np.ndarray]:
    """The sentences as the microphone would hear them, made by the voice on this PC."""
    from pipecat.frames.frames import TTSAudioRawFrame

    from voice.speech import make_tts

    async def nothing(*_args, **_kwargs):
        pass

    voice = make_tts("en", "natural", "am_michael")
    voice.cache_dir, voice.stop_ttfb_metrics, voice.start_tts_usage_metrics = None, nothing, nothing
    sounds = []
    for number, sentence in enumerate(sentences):
        frames = [f async for f in voice.run_tts(f"Jarvis, {sentence}", f"stranger-{number}")
                  if isinstance(f, TTSAudioRawFrame)]
        sound = np.concatenate([np.frombuffer(f.audio, dtype=np.int16) for f in frames]).astype(float)
        end = len(sound) - np.argmax(np.abs(sound[::-1]) > LOUD)
        places = np.arange(0, end, frames[0].sample_rate / MIC_RATE)
        sound = np.interp(places, np.arange(end), sound[:end])
        sounds.append((sound * (6000 / max(1, np.abs(sound).max()))).astype(np.int16))
    return sounds


def build(folder: Path, args) -> tuple:
    """The app's own engine with an empty profile and pretend audio."""
    from brain.mcp_servers import McpManager
    from core.db import connect
    from core.paths import PLUGINS_DIR
    from core.plugin_manager import PluginManager
    from core.settings import Settings
    from voice import edge, engine

    audio = PretendAudio()

    class Transport(engine.EchoCancellingTransport):
        def __init__(self, params):
            super().__init__(params)
            self._pyaudio.terminate()
            self._pyaudio = audio

    engine.EchoCancellingTransport = Transport
    db = connect(folder / "jarvis.db")
    settings = Settings(db)
    for plugin in PLUGINS_DIR.iterdir():
        if (plugin / "plugin.json").exists():
            settings.set(f"plugin.{plugin.name}.enabled", plugin.name in PLUGINS)
    for key, value in {"listen_mode": "wake_word", "quiet_music": False, "keep_recordings": False,
                       "keep_history": False}.items():
        settings.set(key, value)
    if args.no_race:
        edge.EdgeFirst.races = lambda *_: False
    if args.online_voice != "real":
        speak, late = edge.EdgeVoice.stream, 2.0 if args.online_voice == "slow" else edge.FIRST_AUDIO_TIMEOUT

        async def stream(self, text):
            await asyncio.sleep(late)
            if args.online_voice == "dead":
                raise edge.FirstAudioTimeout
            async for piece in speak(self, text):
                yield piece

        edge.EdgeVoice.stream = stream
    events = []
    manager = PluginManager(settings, db, data_dir=folder / "data")
    built = engine.VoiceEngine(events.append, manager, McpManager(settings, db))
    async def nothing_plays():
        return False

    built.ducker.plays = nothing_plays
    return built, audio, settings, events


def wait_for(ready, secs: float) -> bool:
    until = time.monotonic() + secs
    while not ready():
        if time.monotonic() > until:
            return False
        time.sleep(0.02)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--online-voice", choices=("real", "slow", "dead"), default="real")
    parser.add_argument("--no-race", action="store_true")
    parser.add_argument("--claude", action="store_true")
    parser.add_argument("--rounds", type=int, default=1)
    args = parser.parse_args()
    from loguru import logger

    from core.full_speed import ask_for_full_speed
    from core.settings import env_var

    ask_for_full_speed()
    logger.remove()
    logger.add(sys.stderr, level="ERROR")
    key = env_var("ANTHROPIC_API_KEY") or "" if args.claude else "not-used"
    sentences = (FOR_CLAUDE if args.claude else INSTANT) * args.rounds
    sounds = asyncio.run(spoken_by_a_stranger(sentences))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        engine, audio, settings, events = build(Path(folder), args)
        engine.start(settings.all(), key)
        if not wait_for(lambda: {"type": "status", "value": "idle"} in events, 90):
            sys.exit("The engine didn't start: " + str([e for e in events if e["type"] in ("error", "broken")]))
        time.sleep(4)
        waits = []
        for sentence, sound in zip(sentences, sounds, strict=True):
            seen = len(events)
            audio.say(sound)
            heard = wait_for(lambda: audio.heard_at, 20)
            wait_for(lambda: engine.status == "idle", 20)
            time.sleep(1.0)
            words = next((e["text"] for e in events[seen:] if e["type"] == "user"), "(nothing)")
            reply = "".join(e.get("text", "") for e in events[seen:] if e["type"] == "assistant")
            wait = (audio.heard_at - audio.said_at) * 1000 if heard else None
            waits += [wait] if heard else []
            print(f"{'  none' if wait is None else f'{wait:6.0f}'} ms  {engine.tts.last_voice or 'this PC':8}"
                  f"{words[:48]:50}{reply[:60]}")
        engine.stop()
    if waits:
        waits.sort()
        print(f"\n{len(waits)} of {len(sentences)} answered. From the end of the sentence to the first sound: "
              f"half under {statistics.median(waits):.0f} ms, 9 of 10 under {waits[int(0.9 * (len(waits) - 1))]:.0f} ms, "
              f"slowest {waits[-1]:.0f} ms")


if __name__ == "__main__":
    main()
