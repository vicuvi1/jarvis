"""Record your own voice reading typical assistant phrases, for accuracy.py.

For each phrase: press Enter, read it, press Enter again (like push-to-talk). After each take it
prints the input level, then Enter keeps it and "r" + Enter records it again. The last
clip is 3 seconds of silence, to see which STT invents words from background noise.

    python spike/record.py                  default microphone
    python spike/record.py --list-devices   show input devices and their numbers
    python spike/record.py --device 3       use input device 3 (e.g. the webcam mic)

Saves 16 kHz mono WAVs and phrases.json to spike/my_voice/ (gitignored).
"""
import argparse
import threading
import time

import numpy as np
import pyaudio

from audio_utils import (
    PHRASES,
    SAMPLE_RATE,
    SILENCE_SECONDS,
    SILENCE_TEXT,
    VOICE_DIR,
    audio_level,
    format_level,
    level_advice,
    save_manifest,
    save_wav,
)

CHUNK = 1024


def list_devices(audio: pyaudio.PyAudio):
    default = audio.get_default_input_device_info()["index"]
    for i in range(audio.get_device_count()):
        info = audio.get_device_info_by_index(i)
        if info["maxInputChannels"] > 0:
            mark = "  (default)" if i == default else ""
            print(f"  {i:3d}  {info['name']}{mark}")


class Recorder:
    """Collects microphone audio in the background between start() and stop()."""

    def __init__(self, audio: pyaudio.PyAudio, device: int | None):
        self.chunks = []
        self.recording = threading.Event()
        self.stream = audio.open(
            format=pyaudio.paInt16,
            channels=1,
            rate=SAMPLE_RATE,
            input=True,
            input_device_index=device,
            frames_per_buffer=CHUNK,
            stream_callback=self._callback,
        )

    def _callback(self, data, frame_count, time_info, status):
        if self.recording.is_set():
            self.chunks.append(data)
        return None, pyaudio.paContinue

    def start(self):
        self.chunks = []
        self.recording.set()

    def stop(self) -> np.ndarray:
        self.recording.clear()
        return np.frombuffer(b"".join(self.chunks), dtype=np.int16)

    def close(self):
        self.stream.stop_stream()
        self.stream.close()


def record_phrase(recorder: Recorder, number: int, total: int, text: str) -> np.ndarray:
    while True:
        if text == SILENCE_TEXT:
            input(f"\n[{number}/{total}] Stay quiet for {SILENCE_SECONDS} seconds. Press Enter to start.")
            recorder.start()
            time.sleep(SILENCE_SECONDS)
        else:
            input(f'\n[{number}/{total}] "{text}"\n  Press Enter, then read it.')
            recorder.start()
            input("  Recording... press Enter when done.")
        samples = recorder.stop()
        level = audio_level(samples)
        verdict = "(silence clip)" if text == SILENCE_TEXT else level_advice(level)
        print(f"  {len(samples) / SAMPLE_RATE:.1f} s  {format_level(level)}  -> {verdict}")
        if input("  Enter = keep, r + Enter = record again: ").strip().lower() != "r":
            return samples


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--device", type=int, default=None, help="input device number")
    parser.add_argument("--list-devices", action="store_true")
    args = parser.parse_args()

    audio = pyaudio.PyAudio()
    if args.list_devices:
        list_devices(audio)
        audio.terminate()
        return

    VOICE_DIR.mkdir(exist_ok=True)
    texts = PHRASES + [SILENCE_TEXT]
    recorder = Recorder(audio, args.device)
    manifest = []
    try:
        for number, text in enumerate(texts, start=1):
            samples = record_phrase(recorder, number, len(texts), text)
            name = f"{number:02d}.wav"
            save_wav(VOICE_DIR / name, samples)
            manifest.append({"file": name, "text": text})
            save_manifest(VOICE_DIR, manifest)
    finally:
        recorder.close()
        audio.terminate()
    print(f"\nSaved {len(manifest)} clips to {VOICE_DIR}. Next: python spike/accuracy.py")


if __name__ == "__main__":
    main()
