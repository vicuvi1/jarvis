"""Reuse only the sound of common replies. Commands still run on every turn."""
import re
from collections import OrderedDict

from pipecat.frames.frames import TTSAudioRawFrame

from voice.delivery import delivery, rate_for, spoken_english

COMMON = {
    "Done.", "Next one.", "Paused.", "Playing.", "Going back.", "Muted.",
    "Sound is back on.", "Noted.", "Okay.", "Okay, I won't.", "Cancelled.",
    "You're welcome.", "Which one?", "I didn't catch that.", "Alarm off.",
    "Let me check.",
}
NUMBERED = re.compile(r"(?:Volume [0-9]{1,3}|The volume is [0-9]{1,3} percent|"
                      r"It's [0-9]{1,2}:[0-9]{2}(?: AM| PM)?)\.")
MAX_REPLIES = 32
MAX_BYTES_PER_REPLY = 192_000


class ReplyCache:
    """One bounded, in-memory PCM cache per local voice service."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._replies = OrderedDict()

    style = None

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
        if original not in COMMON and not NUMBERED.fullmatch(original):
            async for frame in super().run_tts(text, context_id):
                yield frame
            return

        settings = self._settings
        # Pipecat resamples these source frames at playback. The output rate
        # is still unset during warm-up and can change without changing the clip.
        key = (text, settings.voice, settings.language,
               getattr(settings, "speed", None), getattr(settings, "length_scale", None))
        if key in self._replies:
            chunks = self._replies[key]
            self._replies.move_to_end(key)
            await self.stop_ttfb_metrics()
            for audio, rate, channels in chunks:
                yield TTSAudioRawFrame(audio=audio, sample_rate=rate, num_channels=channels,
                                       context_id=context_id)
            return

        chunks = []
        size = 0
        async for frame in super().run_tts(text, context_id):
            if isinstance(frame, TTSAudioRawFrame):
                size += len(frame.audio)
                if size <= MAX_BYTES_PER_REPLY:
                    chunks.append((bytes(frame.audio), frame.sample_rate, frame.num_channels))
            else:
                # An error or control frame makes this stream unsafe to replay.
                size = MAX_BYTES_PER_REPLY + 1
            yield frame

        # Interrupted generators never reach this point.
        if 0 < size <= MAX_BYTES_PER_REPLY:
            self._replies[key] = chunks
            if len(self._replies) > MAX_REPLIES:
                self._replies.popitem(last=False)
