"""Local sound checks. Only level estimates survive a calibration."""
import asyncio
from dataclasses import dataclass

import aiohttp
import numpy as np
from pipecat.frames.frames import OutputAudioRawFrame, TTSAudioRawFrame

from core.settings import env_var
from core.usage import log_usage
from voice.audio import (
    CHECK_QUIET_SECS,
    CHECK_SPEECH_SECS,
    input_devices,
    is_sound_mapper,
    judge_microphone,
    peak_dbfs,
)
from voice.cartesia import RECOMMENDED
from voice.delivery import dictionary, speak_names
from voice.edge import FAILURES, EdgeVoice
from voice.speech import PIPER_VOICES, make_tts, online_voices, voice_for
from voice.speech_plan import EDGE_VOICES, EDGE_VOICES_RO, PLACE_NAMES, plan_speech

HEADPHONE_WORDS = (
    "headphone", "headset", "bose", "buds", "earbud", "airpod", "earphone",
    "hands-free", "wh-", "wf-", "qc", "pods",
)


def is_speaker_output(pair: str) -> bool:
    """True when the active output looks like speakers rather than headphones."""
    if " / " not in (pair or ""):
        return False
    output = pair.split(" / ", 1)[1].lower()
    return not any(word in output for word in HEADPHONE_WORDS)


def microphones_connected() -> list[str]:
    """The full names of the microphones that are connected right now, from Windows itself: the
    audio library only looks again after everything that uses it was closed."""
    import comtypes
    from pycaw.pycaw import AudioUtilities

    comtypes.CoInitialize()
    try:
        return [device.FriendlyName for device in AudioUtilities.GetAllDevices()
                if device.id.startswith("{0.0.1.") and device.state.value == 1 and device.FriendlyName]
    except (OSError, comtypes.COMError, AttributeError):
        return []


def microphone_endpoints() -> list[dict]:
    """Windows' own id and full name of each connected microphone, for voice/audio.py
    microphone_by_endpoint. The ids stay on this PC: never logged, never in a report."""
    import comtypes
    from pycaw.pycaw import AudioUtilities

    comtypes.CoInitialize()
    try:
        return [{"id": device.id, "name": device.FriendlyName} for device in AudioUtilities.GetAllDevices()
                if device.id.startswith("{0.0.1.") and device.state.value == 1 and device.FriendlyName]
    except (OSError, comtypes.COMError, AttributeError):
        return []


def same_microphone(one: str, other: str) -> bool:
    """The audio library cuts names after 31 letters; Windows gives the whole name."""
    return bool(one and other) and (one.startswith(other) or other.startswith(one))


def device_pair(index):
    """Windows endpoint changes can leave the old PortAudio stream alive."""
    import comtypes
    from pycaw.pycaw import AudioUtilities

    comtypes.CoInitialize()
    try:
        mic = None
        if index is not None:
            mic = next((d["name"] for d in input_devices() if d["index"] == index), None)
        if not mic or is_sound_mapper(mic):
            mic = AudioUtilities.CreateDevice(AudioUtilities.GetMicrophone()).FriendlyName
        return f"{mic} / {AudioUtilities.GetSpeakers().FriendlyName}"
    except (OSError, comtypes.COMError, AttributeError):
        return ""
    finally:
        comtypes.CoUninitialize()


@dataclass
class SoundCheck:
    quiet: list
    speech: list
    short: list
    playback: list
    interrupt: list

    def profile(self):
        if not all((self.quiet, self.speech, self.short, self.playback, self.interrupt)):
            raise ValueError("Missing microphone audio. Check your input and try again.")
        noise = float(np.median(self.quiet))
        voice = min(float(np.percentile(part, 95)) for part in (self.speech, self.short))
        echo = float(np.percentile(self.playback, 95))
        overlap = float(np.percentile(self.interrupt, 95))
        if voice < max(-72, noise + 8):
            raise ValueError("Speech was too close to the background noise. Move closer and retry.")
        if overlap < max(noise + 6, echo + 3):
            raise ValueError("I missed the interruption. Speak over the last sample and retry.")
        # Keep a margin for quieter words, even when the speakers are loud.
        return {"floor": round(min(noise + 6, voice - 10), 1),
                "barge_floor": round(min(max(noise + 6, echo + 3), voice - 7, overlap - 6), 1),
                "gain": round(max(0, min(30, -16 - voice)), 1)}


SAMPLE = "Good news. Your meeting in Chișinău is at 10:05. Want to hear the details?"


async def cloud_sample(engine):
    """One fixed, opt-in comparison. Never use chat, pronunciation data or mic input."""
    key = env_var("DEEPGRAM_API_KEY")
    if not key:
        raise ValueError("A Deepgram key is required for this preview.")
    if engine.private or engine.manager.pause_reason():
        raise ValueError("Cloud comparison is paused in private mode or at your spending limit.")
    params = {"model": "aura-2-helena-en", "encoding": "linear16",
              "sample_rate": "24000", "container": "none"}
    async with (
        aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session,
        session.post("https://api.deepgram.com/v1/speak", params=params,
                     headers={"Authorization": "Token " + key},
                     json={"text": SAMPLE}, allow_redirects=False) as reply,
    ):
        if reply.status != 200:
            raise ValueError("Deepgram could not play the preview. Check your account.")
        pcm = await reply.read()
    log_usage(engine.manager.db, "voice_preview", params["model"], 0, 0, provider="Deepgram")
    if not pcm or len(pcm) % 2:
        raise ValueError("The preview audio was incomplete.")
    return pcm, 24000


async def render(language, mode, voice, style="friendly", names=""):
    tts = make_tts(language, mode, voice)
    text = (SAMPLE
            if language == "en" else "Jarvis. 1, 2, 3, 4, 5. 10, 20, 30.")
    tts.style = lambda: style
    if names:
        sample_names = list(dictionary(names))[:3]
        if sample_names:
            text += " " + ", ".join(sample_names) + "."
        text = await speak_names(names)(text, "sentence")
    frames = [f async for f in tts.run_tts(text, "preview")]
    if not frames or not all(isinstance(f, TTSAudioRawFrame) for f in frames):
        raise ValueError("Voice preview unavailable. Check the installed voice model.")
    return b"".join(f.audio for f in frames), frames[0].sample_rate


PAID = ("openai",)  # Jarvis doesn't know its price; Cartesia's credits are counted (voice/cartesia.py)
ROMANIAN_SAMPLE = "Jarvis. 1, 2, 3, 4, 5. 10, 20, 30."


def preview_voice(draft: dict, backup: bool = False):
    """The voice a reply would get with these settings (saved or not), built the way the engine
    builds it: the same plan and the same factory. backup: the voice on this PC that takes over.
    A voice that is billed per use is not previewed, also not when it only would take over."""
    both = bool(draft.get("both_languages")) and draft["language"] in ("en", "ro")
    plan = plan_speech({**draft, "voice_order": ["local"]} if backup else draft, both)
    if plan.places[0] in PAID:
        raise ValueError(f"A preview with {PLACE_NAMES[plan.places[0]]} would be billed to your account "
                         "and Jarvis doesn't know the price. Preview the backup voice, or ask "
                         "a question to hear this one.")
    edge = EdgeVoice(plan.voice, draft["edge_rate"], draft["edge_pitch"]) if plan.voice else None
    online = tuple(voice for voice in online_voices(plan, draft, edge, both) if voice.place not in PAID)
    return make_tts(draft["language"], draft["tts"], voice_for(draft), online, plan.online_only,
                    draft.get("speech_chunking", "first_clause"))


def who_spoke(tts, text: str) -> str:
    """Whose voice a preview was, and why not the first one's, in plain words."""
    online = list(getattr(tts, "order", ()))
    heard = "the voice on this PC"
    spoke = next((voice for voice in online if voice.place == getattr(tts, "last_voice", None)), None)
    if spoke and spoke.place == "cartesia":
        heard = f"{RECOMMENDED.get(spoke.voice_for(text), 'the voice you picked')}, one of Cartesia's voices"
    elif spoke:
        heard = f"{(EDGE_VOICES | EDGE_VOICES_RO).get(spoke.voice, 'the online voice')}, one of Microsoft's online voices"
    if not online or spoke is online[0]:
        return f"You heard {heard}."
    first = PLACE_NAMES[online[0].place]
    first = first[0].upper() + first[1:]
    reason = "used_up" if not online[0].can_say(text) else tts.fallback
    why = FAILURES.get(reason, "not reachable")
    return f"{first} didn't speak ({why}), so you heard {heard}."


async def preview(draft: dict, style: str = "friendly", names: str = "", backup: bool = False):
    """One made-up sentence spoken by preview_voice: (sound, sample rate, who spoke it in plain
    words). The user's own names are only added when the voice on this PC speaks."""
    tts = preview_voice(draft, backup)
    text = SAMPLE if draft["language"] == "en" else ROMANIAN_SAMPLE
    tts.style = lambda: style
    who = tts.speaker("preview", text) if hasattr(tts, "speaker") else "local"
    if who == "local" and names:
        sample_names = list(dictionary(names))[:3]
        if sample_names:
            text += " " + ", ".join(sample_names) + "."
        text = await speak_names(names)(text, "sentence")
    try:
        frames = [f async for f in tts.run_tts(text, "preview")]
    finally:
        for voice in getattr(tts, "order", ()):
            await voice.aclose()
    if not frames or not all(isinstance(f, TTSAudioRawFrame) for f in frames):
        why = FAILURES.get(getattr(tts, "fallback", ""), "")
        if getattr(tts, "online_only", False) and why:
            raise ValueError(f"No voice in your order could speak: {why}.")
        raise ValueError("Voice preview unavailable. Check the installed voice model.")
    return b"".join(f.audio for f in frames), frames[0].sample_rate, who_spoke(tts, text)


async def check_sound(engine, language, mode, voice, calibrate, names="", cloud=False,
                      draft=None, backup=False):
    """Play through the active output, with the command gate closed throughout."""
    gate, output = engine.gate, engine.output
    if not gate or not output or engine.status != "idle" or engine.checking or gate.held:
        return {"error": "Wait until Jarvis is ready."}
    if calibrate and (engine.muted or not engine.pair):
        return {"error": "Unmute and check your Windows audio devices first."}
    engine.checking = True
    engine.cancel_check = False
    gate.muted = True
    gate.talking_secs = None
    pair = engine.pair
    levels = SoundCheck([], [], [], [], [])
    was_muted = engine.muted

    def active():
        if (engine.cancel_check or engine.gate is not gate or engine.status != "idle"
                or (calibrate and engine.muted) or engine.muted != was_muted):
            raise ValueError("Sound check stopped.")

    def step(message, readings):
        active()
        output.echo.measurements = readings
        engine.on_event({"type": "sound_check", "message": message})

    async def wait(seconds):
        for _ in range(round(seconds * 10)):
            active()
            await asyncio.sleep(0.1)

    async def play():
        rate = output.sample_rate
        samples = np.frombuffer(pcm, dtype=np.int16)
        if source_rate != rate:
            samples = np.interp(np.arange(0, len(samples), source_rate / rate),
                                np.arange(len(samples)), samples).astype(np.int16)
        size = rate // 25
        for i in range(0, len(samples), size):
            active()
            frame = OutputAudioRawFrame(audio=samples[i:i+size].tobytes(),
                                        sample_rate=rate, num_channels=1)
            if not await output.write_audio_frame(frame):
                raise ValueError("Check your speakers and try again.")
        await wait(0.4)

    try:
        style = engine.manager.app_settings.get("plugin.personality.style") or "friendly"

        def prepare():
            return asyncio.run(render(language, mode, voice, style, names))

        if cloud:
            if calibrate or language != "en":
                raise ValueError("Choose English to compare this voice.")
            pcm, source_rate = await cloud_sample(engine)
            await play()
            return {"message": "Deepgram preview finished. Your local voice is unchanged."}
        if not calibrate:
            saved = engine.manager.app_settings
            settings = {**(saved.all() if hasattr(saved, "all") else saved), **(draft or {}),
                        "language": language, "tts": mode}
            settings["piper_voice" if voice in PIPER_VOICES else "kokoro_voice"] = voice
            pcm, source_rate, heard = await asyncio.to_thread(
                lambda: asyncio.run(preview(settings, style, names, backup)))
            await play()
            return {"message": f"{heard} Nothing was changed by this preview."}
        pcm, source_rate = await asyncio.to_thread(prepare)
        step("1/5   Stay quiet for five seconds.", levels.quiet)
        await wait(5)
        step("2/5   Say two sentences in your normal voice.", levels.speech)
        await wait(8)
        step("3/5   Say Stop, Next song, and Pause.", levels.short)
        await wait(5)
        step("4/5   Listen to Jarvis without speaking.", levels.playback)
        await play()
        step("5/5   Talk over Jarvis now. Say Stop twice.", levels.interrupt)
        await play()
        active()
        current_pair = await asyncio.to_thread(device_pair, engine.device_index)
        active()
        if pair != current_pair:
            raise ValueError("Audio devices changed. Please retry.")
        profile = levels.profile()
        settings = engine.manager.app_settings
        profiles = {**settings.get("audio_profiles"), pair: profile}
        settings.set("audio_profiles", profiles)
        gate.apply_profile(profile)
        return {"message": f"Calibrated {pair}. Saved levels only."}
    except ValueError as exc:
        return {"error": str(exc)}
    finally:
        output.echo.measurements = None
        gate.recent = gate.recent[:0]
        gate.muted = engine.muted
        engine.checking = False


CHECK_STEPS = (("quiet", "Stay quiet for two seconds.", CHECK_QUIET_SECS),
               ("speech", "Now talk in your normal voice for five seconds.", CHECK_SPEECH_SECS))


async def check_microphone(engine):
    """ "Check my microphone": listens for seven seconds with the command gate closed and says
    one thing about the level. Input only: nothing is played, transcribed, sent, written to a
    file or saved, and no setting changes. Events "mic_check" carry the step and the level."""
    gate = engine.gate
    if not gate or engine.status != "idle" or engine.checking or gate.held:
        return {"error": "Wait until Jarvis is ready."}
    if engine.muted:
        return {"error": "The microphone is muted. Unmute it first."}
    engine.checking = True
    engine.cancel_check = False
    gate.muted = True
    parts = {}
    try:
        for name, message, seconds in CHECK_STEPS:
            gate.tap = heard = []
            for tick in range(seconds * 10):
                if (engine.cancel_check or engine.gate is not gate or engine.muted
                        or engine.status != "idle"):
                    return {"error": "Microphone check stopped.", "result": "stopped"}
                await asyncio.sleep(0.1)
                last = np.frombuffer(b"".join(heard[-5:]), dtype=np.int16)
                engine.on_event({"type": "mic_check", "step": name, "message": message,
                                 "left": round(seconds - (tick + 1) / 10, 1),
                                 "level": round(max(peak_dbfs(last), -90.0), 1)})
            parts[name] = np.frombuffer(b"".join(heard), dtype=np.int16)
        return judge_microphone(parts["quiet"], parts["speech"], engine.manager.app_settings.get("gain"))
    finally:
        gate.tap = None
        gate.recent = gate.recent[:0]
        gate.muted = engine.muted
        engine.checking = False
