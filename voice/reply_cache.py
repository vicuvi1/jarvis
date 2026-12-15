"""Reuse only the sound of common replies. Commands still run on every turn.

With cache_dir set, the clips are also kept as WAV files, so they are ready after a restart
(an online voice clip then plays without asking Microsoft again).
"""
import hashlib
import re
import wave
from collections import OrderedDict
from contextlib import aclosing
from pathlib import Path

from pipecat.frames.frames import TTSAudioRawFrame

from voice.delivery import delivery, rate_for, spoken_english
from voice.errors import CLAUDE_UNREACHABLE, OFFLINE

COMMON = {
    "Done.", "Next one.", "Paused.", "Playing.", "Going back.", "Muted.",
    "Sound is back on.", "Noted.", "Okay.", "Okay, I won't.", "Cancelled.",
    "You're welcome.", "Which one?", "I didn't catch that.", "Alarm off.",
    "Let me check.", "Let me check that.", "Let me look.", "One moment.",
    "Just a second.", "Hold on.", "On it.", "I'm on it.", "Sure.", "Got it.",
    "Checking now.", "Yes sir.", "Yes, sir.", "Hello.", "Hi.", "Hey.", "Good morning.",
    "Good evening.", "Good night.", OFFLINE, CLAUDE_UNREACHABLE,
}
NUMBERED = re.compile(r"(?:Volume [0-9]{1,3}|The volume is [0-9]{1,3} percent|"
                      r"It's [0-9]{1,2}:[0-9]{2}(?: AM| PM)?)\.")
MAX_REPLIES = 64
MAX_BYTES_PER_REPLY = 192_000


class ReplyCache:
    """One bounded PCM cache per voice service: in memory, and on disk with cache_dir."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._replies = OrderedDict()

    style = None
    cache_dir: Path | None = None
    from_cache: bool | None = None

    async def run_tts(self, text: str, context_id: str):
        original = text
        if self.style:
            style = self.style()
            if getattr(self, "english_delivery", False):
                text = delivery(text, style)
            speed = rate_for(text, style)
            if hasattr(self._settings, "speed"):
                self._settings.speed = speed
            elif hasattr(self._settings, "length_scale"):
                self._settings.length_scale = 1 / speed
        if getattr(self, "english_delivery", False):
            text = spoken_english(text)
        self.from_cache = False
        if original not in COMMON and not NUMBERED.fullmatch(original):
            async with aclosing(super().run_tts(text, context_id)) as frames:
                async for frame in frames:
                    yield frame
            return

        settings = self._settings
        # Pipecat resamples these source frames at playback. The output rate
        # is still unset during warm-up and can change without changing the clip.
        speaker = self.speaker(context_id) if hasattr(self, "speaker") else "local"
        key = (text, settings.voice, settings.language,
               getattr(settings, "speed", None), getattr(settings, "length_scale", None), speaker)
        if key not in self._replies and (saved := self._load(key)):
            self._replies[key] = saved
        if key in self._replies:
            chunks = self._replies[key]
            self._replies.move_to_end(key)
            self.from_cache = True
            if hasattr(self, "speaker"):
                self.last_voice = "edge" if speaker.startswith("edge") else None
                self.fallback = self.why_local(context_id) if speaker == "local" else ""
            await self.stop_ttfb_metrics()
            for audio, rate, channels in chunks:
                yield TTSAudioRawFrame(audio=audio, sample_rate=rate, num_channels=channels,
                                       context_id=context_id)
            return

        chunks = []
        size = 0
        async with aclosing(super().run_tts(text, context_id)) as frames:
            async for frame in frames:
                if isinstance(frame, TTSAudioRawFrame):
                    size += len(frame.audio)
                    if size <= MAX_BYTES_PER_REPLY:
                        chunks.append((bytes(frame.audio), frame.sample_rate, frame.num_channels))
                else:
                    # An error or control frame makes this stream unsafe to replay.
                    size = MAX_BYTES_PER_REPLY + 1
                yield frame

        # Interrupted generators never reach this point. A voice that took over halfway
        # (the online voice failed) is not the one the key names, and a phrase the online
        # voice cut short is never complete.
        spoken_by = self.speaker(context_id) if hasattr(self, "speaker") else "local"
        complete = getattr(self, "phrase_complete", True)
        if 0 < size <= MAX_BYTES_PER_REPLY and spoken_by == speaker and complete:
            self._replies[key] = chunks
            if len(self._replies) > MAX_REPLIES:
                self._replies.popitem(last=False)
            self._save(key, chunks)

    def _file(self, key) -> Path | None:
        if self.cache_dir is None:
            return None
        return self.cache_dir / (hashlib.sha1(repr(key).encode()).hexdigest()[:20] + ".wav")

    def _load(self, key) -> list | None:
        path = self._file(key)
        if path is None or not path.exists():
            return None
        try:
            with wave.open(str(path), "rb") as clip:
                return [(clip.readframes(clip.getnframes()), clip.getframerate(), clip.getnchannels())]
        except (OSError, EOFError, wave.Error):
            return None

    def _save(self, key, chunks):
        path = self._file(key)
        if path is None or len({(rate, channels) for _, rate, channels in chunks}) != 1:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with wave.open(str(path), "wb") as clip:
                clip.setnchannels(chunks[0][2])
                clip.setsampwidth(2)
                clip.setframerate(chunks[0][1])
                clip.writeframes(b"".join(audio for audio, _, _ in chunks))
        except OSError:
            path.unlink(missing_ok=True)
