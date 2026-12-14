"""Voice messages from the phone are decoded on the PC and transcribed like speech."""
import io

import av
import numpy as np

from voice import voice_note


def ogg_tone(seconds: float = 1.0) -> bytes:
    """A short Opus voice message, like Telegram sends."""
    buffer = io.BytesIO()
    with av.open(buffer, "w", format="ogg") as container:
        stream = container.add_stream("libopus", rate=48000)
        stream.layout = "mono"
        samples = (np.sin(np.arange(int(48000 * seconds)) / 20) * 8000).astype(np.int16)
        for start in range(0, len(samples), 960):
            frame = av.AudioFrame.from_ndarray(samples[None, start:start + 960], format="s16", layout="mono")
            frame.sample_rate = 48000
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)
    return buffer.getvalue()


def test_an_opus_message_becomes_16_khz_samples():
    samples = voice_note.decode(ogg_tone(1.0))
    assert samples.dtype == np.int16 and 15000 < len(samples) < 17500


def test_words_use_the_english_recogniser(monkeypatch):
    heard = []
    monkeypatch.setattr(voice_note, "transcribe", lambda samples: heard.append(len(samples)) or "hello")
    assert voice_note.words(ogg_tone(1.0)) == "hello" and heard


def test_empty_or_huge_recordings_are_not_heard(monkeypatch):
    monkeypatch.setattr(voice_note, "transcribe", lambda samples: "never")
    assert voice_note.words(b"") == ""
    assert voice_note.words(b"x" * (voice_note.MAX_BYTES + 1)) == ""
