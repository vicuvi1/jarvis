"""Reuse only the sound of common replies. Commands still run on every turn.

With cache_dir set, the clips are also kept as WAV files, so they are ready after a restart
(an online voice clip then plays without asking Microsoft again).

Limits: MAX_REPLIES clips in memory (least recently used go first), MAX_BYTES_PER_REPLY per
clip, and DISK_BUDGET_BYTES on disk. A clip is 16-bit mono at 22-24 kHz, about 48 kB a second:
"Done." is ~45 kB, "The volume is 45 percent." ~90 kB. For one voice the fixed phrases and all
202 volume phrases come to ~16 MB; the 1,440 possible times could add ~100 MB over months, and
every voice change starts a new set. Past the budget the least recently used clips are removed
until DISK_KEEP_BYTES are left. Only this cache's own files are ever removed.
"""
import asyncio
import hashlib
import os
import re
import tempfile
import wave
from collections import OrderedDict
from contextlib import aclosing
from pathlib import Path

from loguru import logger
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
    "Good evening.", "Good night.", "Hey, what can I do for you?", "Yes, I can hear you.",
    "Nothing is playing right now.", OFFLINE, CLAUDE_UNREACHABLE,
}
# The fixed Romanian answers (brain/romanian.py, "no" to a question in brain/pipeline.py).
COMMON_RO = {
    "Mai tare.", "Mai încet.", "Pauză.", "Merge mai departe.", "Următoarea.", "Cea de dinainte.",
    "Am oprit sunetul.", "Am pornit sunetul.", "Bine, nu fac asta.", "Nu ai niciun cronometru activ.",
    "Gata.", "Sigur.", "Bine.", "Imediat.", "O secundă.", "Verific acum.", "Cu plăcere.",
}
NUMBERED = re.compile(r"(?:Volume [0-9]{1,3}|The volume is [0-9]{1,3} percent|"
                      r"It's [0-9]{1,2}:[0-9]{2}(?: AM| PM)?|"
                      r"Volumul e la [0-9]{1,3}|Este ora [0-9]{2}:[0-9]{2})\.")
MAX_REPLIES = 64
MAX_BYTES_PER_REPLY = 192_000
# Part of every key: raise it when the way clips are made or stored changes.
FORMAT_VERSION = 3
DISK_BUDGET_BYTES = 50_000_000
DISK_KEEP_BYTES = 40_000_000
WAV_HEADER_BYTES = 44  # what the wave module writes; anything else is not one of our clips
SAMPLE_RATES = range(8_000, 48_001)
CLIP_NAME = re.compile(r"[0-9a-f]{20}\.wav")
TEMP_NAME = re.compile(r"[0-9a-f]{20}\.wav\.[A-Za-z0-9_]+\.tmp")


def allowed(text: str) -> bool:
    """Only these short, fixed replies are cached; anything personal is never kept."""
    return text in COMMON or text in COMMON_RO or bool(NUMBERED.fullmatch(text))


class ReplyCache:
    """One bounded PCM cache per voice service: in memory, and on disk with cache_dir."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._replies = OrderedDict()

    style = None
    cache_dir: Path | None = None
    from_cache: bool | None = None
    voice_engine: str | None = None  # "kokoro", "natural", "piper" or "supertonic": set by make_tts
    local_speed = 1.0  # the voice on this PC, as set in the voice room
    pause_scale = 1.0
    _disk_used: int | None = None  # estimate after the first scan, so not every save scans

    async def run_tts(self, text: str, context_id: str):
        original = text
        speaker = self.speaker(context_id, original) if hasattr(self, "speaker") else "local"
        local_english = (speaker == "local" and getattr(self, "english_delivery", False)
                         and not (getattr(self, "second", None) and self.second_for(original)))
        speed = self.local_speed
        if self.style:
            style = self.style()
            if local_english:
                text = delivery(text, style)
            speed = round(rate_for(text, style) * speed, 3)
        if self.style or speed != 1.0:
            if hasattr(self._settings, "speed"):
                self._settings.speed = speed
            elif hasattr(self._settings, "length_scale"):
                self._settings.length_scale = 1 / speed
        if local_english:
            text = spoken_english(text)
        self.from_cache = False
        if not allowed(original):
            async with aclosing(super().run_tts(text, context_id)) as frames:
                async for frame in frames:
                    yield frame
            return

        # Pipecat resamples these source frames at playback. The output rate
        # is still unset during warm-up and can change without changing the clip.
        key = self._identity(text, speaker)
        if key not in self._replies and (saved := await asyncio.to_thread(self._load, key)):
            self._remember(key, saved)
        if key in self._replies:
            chunks = self._replies[key]
            self._replies.move_to_end(key)
            self.from_cache = True
            if hasattr(self, "speaker"):
                self.last_voice = speaker.split(":", 1)[0] if speaker != "local" else None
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
        spoken_by = self.speaker(context_id, original) if hasattr(self, "speaker") else "local"
        complete = getattr(self, "phrase_complete", True)
        if 0 < size <= MAX_BYTES_PER_REPLY and spoken_by == speaker and complete:
            self._remember(key, chunks)
            await asyncio.to_thread(self._save, key, chunks)

    def _identity(self, text: str, speaker: str) -> tuple:
        """Everything that changes the sound, and nothing else."""
        if speaker != "local":
            return (FORMAT_VERSION, speaker, text)
        settings = self._settings
        return (FORMAT_VERSION, self.voice_engine, text, settings.voice, settings.language,
                getattr(settings, "speed", None), getattr(settings, "length_scale", None),
                getattr(self, "blend_speed", None), getattr(self, "use_polish", None), speaker,
                *([self.pause_scale] if self.pause_scale != 1.0 else []))

    def _remember(self, key, chunks):
        """Keep a clip in memory as the newest one; the least recently used go past the limit."""
        self._replies[key] = chunks
        self._replies.move_to_end(key)
        while len(self._replies) > MAX_REPLIES:
            self._replies.popitem(last=False)

    def _file(self, key) -> Path | None:
        if self.cache_dir is None:
            return None
        return self.cache_dir / (hashlib.sha1(repr(key).encode()).hexdigest()[:20] + ".wav")

    def _load(self, key) -> list | None:
        """A clip from disk, or None when it is missing or not exactly what _save writes."""
        path = self._file(key)
        if path is None:
            return None
        try:
            size = path.stat().st_size
            if not WAV_HEADER_BYTES < size <= WAV_HEADER_BYTES + MAX_BYTES_PER_REPLY:
                return None
            with wave.open(str(path), "rb") as clip:
                channels, width = clip.getnchannels(), clip.getsampwidth()
                rate, frames = clip.getframerate(), clip.getnframes()
                expected = frames * channels * width
                if (channels not in (1, 2) or width != 2 or rate not in SAMPLE_RATES
                        or expected + WAV_HEADER_BYTES != size):
                    return None
                audio = clip.readframes(frames)
            if len(audio) != expected:
                return None
        except (OSError, EOFError, wave.Error):
            return None
        try:
            os.utime(path)  # recently used: the disk budget removes it last
        except OSError:
            pass
        return [(audio, rate, channels)]

    def _save(self, key, chunks):
        """Write the whole clip next to its place, then move it there in one step."""
        path = self._file(key)
        if path is None or len({(rate, channels) for _, rate, channels in chunks}) != 1:
            return
        temporary = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".",
                                                 suffix=".tmp")
            with os.fdopen(handle, "wb") as file, wave.open(file, "wb") as clip:
                clip.setnchannels(chunks[0][2])
                clip.setsampwidth(2)
                clip.setframerate(chunks[0][1])
                clip.writeframes(b"".join(audio for audio, _, _ in chunks))
            written = os.path.getsize(temporary)
            os.replace(temporary, path)
        except OSError as error:
            logger.warning(f"Voice cache: a clip was not saved ({type(error).__name__})")
            if temporary:
                Path(temporary).unlink(missing_ok=True)
            return
        self._keep_in_budget(path.parent, written)

    def _keep_in_budget(self, folder: Path, added: int):
        """Scan the folder once, then only again when the running estimate passes the budget."""
        if self._disk_used is None:
            self._disk_used = sum(size for _, size, _ in own_files(folder))
        else:
            self._disk_used += added
        if self._disk_used > DISK_BUDGET_BYTES:
            self._disk_used = prune(folder, DISK_KEEP_BYTES)


def own_files(folder: Path) -> list[tuple[float, int, Path]]:
    """(last used, size, path) of this cache's own clips and leftover temporary files only."""
    found = []
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if not (CLIP_NAME.fullmatch(entry.name) or TEMP_NAME.fullmatch(entry.name)):
                    continue
                try:
                    if entry.is_file(follow_symlinks=False):
                        info = entry.stat(follow_symlinks=False)
                        found.append((info.st_mtime, info.st_size, Path(entry.path)))
                except OSError:
                    continue
    except OSError:
        pass
    return found


def prune(folder: Path, keep: int) -> int:
    """Remove the least recently used clips until at most keep bytes are left; returns the
    bytes left."""
    files = sorted(own_files(folder))
    used = sum(size for _, size, _ in files)
    for _, size, path in files:
        if used <= keep:
            break
        try:
            path.unlink()
            used -= size
        except OSError:
            continue
    return used
