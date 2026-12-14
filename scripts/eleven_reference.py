"""Make the reference recording for a custom Jarvis voice with ElevenLabs, once.

    python -m scripts.eleven_reference --list            # British male voices on your account
    python -m scripts.eleven_reference VOICE_ID          # ~2 minutes of that voice, as WAV files

The key is read from the keyring ("app.elevenlabs_key"), never from a file. The script reads
REFERENCE_TEXT in parts and stops before it would use more than about 3,000 characters.
The WAV files go to ~/.cache/jarvis-voice/reference/; scripts/voice_search.py reads them.
"""
import json
import sys
import urllib.request
from pathlib import Path

from core.secrets import Secrets

API = "https://api.elevenlabs.io/v1"
OUT = Path.home() / ".cache/jarvis-voice/reference"
REFERENCE_TEXT = [
    "Good evening. Your timer is set for twenty minutes, and the kettle should be ready by then.",
    "Oh, that's brilliant news! Congratulations, you really earned it.",
    "I'm afraid the meeting moved to Tuesday at half past three. Shall I let everyone know?",
    "Don't worry, it's an easy fix. I'll sort it out while you finish your coffee.",
    "The weather tomorrow: eighteen degrees, a bit of sun in the morning and light rain by the afternoon.",
    "You have three new emails. One is from the university, and it looks rather important.",
    "Right, the music is paused. Let me know when you want it back on.",
    "Hmm, that's an interesting question. The short answer is yes, but there's a catch.",
    "It's half past seven. Time to get up, sir. The day won't conquer itself.",
    "All systems are running normally. Memory usage is low and the network is stable.",
    "I've found two flights that fit. The cheaper one leaves at six in the morning, which is a bit brutal.",
    "Good night. I'll wake you at seven, and I'll keep the house quiet until then.",
    "That one's done. Next on the list is the report for Monday, which needs about an hour.",
    "Well, I wouldn't recommend it, but it's your call. Shall I go ahead?",
    "Welcome back. While you were away, the package arrived and your sister called twice.",
]


def call(path, body=None, key=None):
    request = urllib.request.Request(API + path, method="POST" if body else "GET",
                                     data=json.dumps(body).encode() if body else None,
                                     headers={"xi-api-key": key, "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as reply:
        return reply.read()


def main():
    key = Secrets("app").get("elevenlabs_key")
    if not key:
        sys.exit("No key. Store it first: python -c \"import keyring; "
                 "keyring.set_password('jarvis', 'app.elevenlabs_key', input('Key: '))\"")
    if sys.argv[1:] == ["--list"]:
        for voice in json.loads(call("/voices", key=key))["voices"]:
            labels = voice.get("labels") or {}
            print(f"{voice['voice_id']}  {voice['name']:25} {labels.get('gender', '')} "
                  f"{labels.get('accent', '')} {labels.get('description', '')}")
        return
    voice_id = sys.argv[1]
    OUT.mkdir(parents=True, exist_ok=True)
    used = 0
    for number, line in enumerate(REFERENCE_TEXT):
        if used + len(line) > 3000:
            break
        pcm = call(f"/text-to-speech/{voice_id}?output_format=pcm_24000",
                   {"text": line, "model_id": "eleven_multilingual_v2"}, key)
        import numpy as np
        import soundfile as sf
        sf.write(OUT / f"{number:02}.wav", np.frombuffer(pcm, np.int16), 24000)
        used += len(line)
        print(f"{number:02}: {line}")
    print(f"{used} characters used. Files in {OUT}")


if __name__ == "__main__":
    main()
