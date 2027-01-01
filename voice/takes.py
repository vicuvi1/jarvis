"""The voice room's Play button: a sentence of the user's own, spoken by the voice they look at with the knobs as they
stand, and the last few of those takes to compare and choose from.

A take is played with Jarvis's ears closed, as in the other sound checks (voice/profiles.py). The sound of the
last takes stays in memory only. One voice speaks alone: when it can't, the page says why, and no other takes over.
"""
import asyncio
import time
from contextlib import aclosing

from loguru import logger
from pipecat.frames.frames import ErrorFrame, TTSAudioRawFrame

from brain.romanian import language_of
from voice import room
from voice.edge import FAILURES
from voice.profiles import SAMPLE, play_sound
from voice.room import LIVE_VOICE
from voice.speech import (
    change_voice,
    give_online,
    make_tts,
    online_for,
    tts_for_language,
    voice_for,
)
from voice.speech_plan import PLACE_NAMES, order_from, order_of

ROMANIAN_SAMPLE = "Vești bune. Ședința ta e la ora 10. Vrei să-ți spun detaliile?"
MOST_LETTERS = 300
KEPT = 5
MOST_SECS = 30
# What a take is made with: choosing it writes these settings
TAKE_SETTINGS = (*LIVE_VOICE, "tts", "kokoro_voice", "piper_voice")
# Settings of one voice alone that stand outside the voice room: the others keep what they have now.
OWN_SETTINGS = {"edge": ("edge_voice", "edge_voice_ro", "edge_rate", "edge_pitch"), "cartesia": ("cartesia_voice", "cartesia_voice_ro"),
                "local": ("tts", "kokoro_voice", "piper_voice")}
ENGINES = {"natural": "Kokoro", "kokoro": "Kokoro", "piper": "Piper", "supertonic": "Supertonic"}


class Takes:
    """The takes of one Jarvis, newest first."""

    def __init__(self):
        self.kept = []
        self.number = 0
        self.tts = None  # kept for the next take, so its model isn't loaded again
        self.language = ""

    def listed(self) -> list[dict]:
        """For the page: everything but the sound."""
        return [{key: value for key, value in one.items() if key != "pcm"} for one in self.kept]

    def find(self, number: int) -> dict | None:
        return next((one for one in self.kept if one["number"] == number), None)

    def settings_of(self, number: int, now: dict) -> dict:
        """What choosing this take writes: its voice speaks first, with the knobs it was made with."""
        take = self.find(number)
        if not take:
            return {}
        order = order_from([take["place"], *order_of(now)]) or ("local",)
        place = take["place"]
        own = {key: value for key, value in take["settings"].items() if key in OWN_SETTINGS.get(place, ())}
        knobs = {place: room.knobs(take["settings"], place)} if place in room.KNOBS else {}  # Microsoft's stand outside the room
        return own | {"voice_order": list(order), "voice_room": room.merged(now.get("voice_room"), knobs)}

    def _voice(self, settings: dict, place: str):
        """The voice for these settings, the one of the take before when that fits. Loading a model takes a while."""
        plan, online = online_for(settings)
        if self.tts and self.language == settings["language"] and self.tts.voice_model == (settings["tts"], voice_for(settings)):
            change_voice(self.tts, settings)
            return self.tts
        if self.tts and place != "local":  # an online voice speaks: which voice on this PC stands behind it doesn't matter
            give_online(self.tts, online, plan.online_only)
            return self.tts
        self.tts = make_tts(settings["language"], settings["tts"], voice_for(settings), online, plan.online_only,
                            local=room.knobs(settings, "local"))
        self.tts.cache_dir = None
        self.language = settings["language"]
        return self.tts

    def make(self, settings: dict, place: str, text: str) -> dict:
        """One take, made in a thread of its own. ValueError says in plain words why there is none."""
        text = text.strip()[:MOST_LETTERS] or (ROMANIAN_SAMPLE if settings["language"] == "ro" else SAMPLE)
        language = language_of(text) or settings["language"]
        settings = settings | {"voice_order": [place], "both_languages": False, "language": language}
        voice, style = self._voice(settings, place), settings.get("plugin.personality.style") or "friendly"
        pcm, rate, first = asyncio.run(asyncio.wait_for(self._speak(voice, place, text, style), MOST_SECS))
        self.number += 1
        by = "Piper" if place == "local" and tts_for_language(settings["tts"], language) == "piper" else ENGINES.get(settings["tts"], "")
        take = {"number": self.number, "place": place, "text": text, "language": language, "engine": by if place == "local" else "",
                "first_ms": round(first * 1000), "secs": round(len(pcm) / 2 / rate, 1), "rate": rate, "pcm": pcm,
                "settings": {key: settings[key] for key in TAKE_SETTINGS if key in settings}}
        self.kept = [take, *self.kept][:KEPT]
        return take

    async def _speak(self, tts, place: str, text: str, style: str) -> tuple[bytes, int, float]:
        """(samples, rate, seconds until the first sound)"""
        tts.style = lambda: style
        for voice in tts.order:
            if voice.place == place and not voice.can_say(text):
                raise ValueError(f"{PLACE_NAMES[place]} has no voice picked for this language, or its free amount is used up.")
        began, first, parts, rate = time.perf_counter(), None, [], 24000
        try:
            async with aclosing(tts.run_tts(text, f"take-{self.number + 1}")) as frames:
                async for frame in frames:
                    failed = isinstance(frame, ErrorFrame)
                    if failed:
                        why = FAILURES.get(getattr(tts, "fallback", ""), "")
                        raise ValueError(f"{PLACE_NAMES[place][0].upper()}{PLACE_NAMES[place][1:]} couldn't speak{f': {why}' if why else ''}.")
                    if isinstance(frame, TTSAudioRawFrame):
                        first = first or time.perf_counter() - began
                        parts.append(frame.audio)
                        rate = frame.sample_rate
        finally:
            for voice in tts.order:
                await voice.aclose()
        if not parts:
            raise ValueError("No sound came back. Try again.")
        return b"".join(parts), rate, first

    async def play(self, engine, settings: dict, place: str, text: str) -> dict:
        """Make one take and play it."""
        return await self._with_closed_ears(engine, lambda: self.make(settings, place, text))

    async def again(self, engine, number: int) -> dict:
        """Play a kept take once more; nothing is sent anywhere."""
        return await self._with_closed_ears(engine, lambda: self.find(number))

    async def _with_closed_ears(self, engine, get) -> dict:
        gate, output = engine.gate, engine.output
        if not gate or not output or engine.status != "idle" or engine.checking or gate.held:
            return {"error": "Wait until Jarvis is ready, then press Play again."}
        engine.checking, engine.cancel_check, gate.muted, gate.talking_secs = True, False, True, None

        def active():
            if engine.cancel_check or engine.gate is not gate or engine.status != "idle":
                raise ValueError("Stopped.")

        try:
            take = await asyncio.to_thread(get)
            active()
            if not take:
                return {"error": "That take is gone. Play it anew."}
            engine.on_event({"type": "take", "number": take["number"], "secs": take["secs"]})
            await play_sound(output, take["pcm"], take["rate"], active)
            return {"takes": self.listed(), "played": take["number"]}
        except ValueError as problem:
            return {"error": str(problem), "takes": self.listed()}
        except TimeoutError:
            return {"error": "That took too long. Try again.", "takes": self.listed()}
        except Exception as error:  # noqa: BLE001 - a voice that can't be loaded: the page says it in words
            self.tts = None
            logger.warning(f"A take in the voice room failed ({type(error).__name__}: {error})")
            return {"error": "This voice couldn't speak. Try again, or pick another one.", "takes": self.listed()}
        finally:
            gate.recent = gate.recent[:0]
            gate.muted = engine.muted
            engine.checking = False

