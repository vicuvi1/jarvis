"""Microphone gain and the list of input devices."""
import threading

import numpy as np
import pyaudio


def peak_dbfs(samples: np.ndarray) -> float:
    peak = float(np.max(np.abs(samples.astype(np.float64)))) if len(samples) else 0.0
    return 20 * np.log10(max(peak, 1e-9) / 32768)


AUTO_EDGE_SECS = 0.15
AUTO_PERCENTILE = 99.5
AUTO_MAX_DB = 30.0


def speech_level_dbfs(samples: np.ndarray, rate: int = 16000) -> float:
    """How loud the speech is: the 99.5th-percentile sample level, without the first and last
    0.15 s. A key click at the start or a single bump would otherwise set the level and leave
    the voice quiet."""
    edge = int(AUTO_EDGE_SECS * rate)
    core = samples[edge:-edge] if len(samples) > 4 * edge else samples
    if not len(core):
        return -180.0
    level = float(np.percentile(np.abs(core.astype(np.float64)), AUTO_PERCENTILE))
    return 20 * np.log10(max(level, 1e-9) / 32768)


def gain_db_for(samples: np.ndarray, gain) -> float:
    """gain: "off", "auto" (speech level to -3 dBFS, at most +30 dB) or a number of dB."""
    if gain == "off" or gain is None:
        return 0.0
    if gain == "auto":
        return min(AUTO_MAX_DB, -3.0 - speech_level_dbfs(samples))
    return float(gain)


# The gain's limiter (2026-12-26). False brings back the plain clip at full scale.
GAIN_LIMITER = True
LIMIT = 32767 * 10 ** (-1 / 20)  # louder than -1 dBFS is turned down
LIMIT_BLOCK = 80  # samples: 5 ms at 16 kHz
RELEASE_BLOCKS = 20  # the gain comes back over 100 ms


def apply_gain(samples: np.ndarray, gain_db: float) -> np.ndarray:
    """The samples made louder. Where that would go past full scale (a loud first word before
    quiet ones, a door, a key click) only that part is turned down, a little before it and
    easing back after it, so the quiet words keep their gain and nothing is cut flat."""
    scaled = samples.astype(np.float64) * 10 ** (gain_db / 20)
    if GAIN_LIMITER and gain_db > 0 and len(scaled) and np.max(np.abs(scaled)) > LIMIT:
        scaled = scaled * limiter_gain(scaled)
    return np.clip(scaled, -32768, 32767).astype(np.int16)


def limiter_gain(scaled: np.ndarray) -> np.ndarray:
    """For each sample the factor (at most 1) that keeps it under LIMIT."""
    blocks = -(-len(scaled) // LIMIT_BLOCK)
    padded = np.zeros(blocks * LIMIT_BLOCK)
    padded[:len(scaled)] = np.abs(scaled)
    peaks = padded.reshape(blocks, LIMIT_BLOCK).max(axis=1)
    need = np.minimum(1.0, LIMIT / np.maximum(peaks, 1e-9))
    ahead = np.minimum(need, np.append(need[1:], 1.0))  # start one block early
    eased = ahead.copy()
    for i in range(1, blocks):
        eased[i] = min(ahead[i], eased[i - 1] + 1 / RELEASE_BLOCKS)
    centres = (np.arange(blocks) + 0.5) * LIMIT_BLOCK
    smooth = np.interp(np.arange(len(scaled)), centres, eased)
    return np.minimum(smooth, np.repeat(need, LIMIT_BLOCK)[:len(scaled)])


def capture_report(raw: np.ndarray, gain_db: float, out: np.ndarray, rate: int = 16000) -> dict:
    """Numbers about one recording before and after the gain, never the sound itself. Levels in
    dBFS; `saturated_in` are samples the microphone already delivered at full scale, `clipped`
    those the gain pushed there. Absolute values are taken in a wider type: -32768 has none in
    16 bits."""
    wide_in, wide_out = np.abs(raw.astype(np.int32)), np.abs(out.astype(np.int32))
    saturated_in = int(np.count_nonzero(wide_in >= 32767))
    full_out = int(np.count_nonzero(wide_out >= 32767))
    size = rate // 100
    count = len(raw) // size
    quiet = -180.0
    if count:
        energy = np.mean(raw[:count * size].astype(np.float64).reshape(count, size) ** 2, axis=1)
        quiet = 10 * np.log10(max(float(np.percentile(energy, 10)), 1e-9) / 32768 ** 2)
    return {"samples": len(raw), "raw_peak": round(peak_dbfs(raw), 1),
            "speech_level": round(speech_level_dbfs(raw, rate), 1), "quiet_level": round(quiet, 1),
            "gain_db": round(float(gain_db), 1), "out_peak": round(peak_dbfs(out), 1),
            "saturated_in": saturated_in, "clipped": max(0, full_out - saturated_in)}


# "Check my microphone" (round 3, 05): two quiet seconds, five of speech. Levels only.
CHECK_QUIET_SECS = 2
CHECK_SPEECH_SECS = 5
CHECK_MIN_SPEECH_SECS = 1.0  # less speech than this: ask again, judge nothing
CHECK_SPEECH_OVER_NOISE_DB = 10  # a 10 ms piece this far over the room counts as speech
CHECK_CLEAR_OVER_NOISE_DB = 12
CHECK_NOISY_ROOM_DB = -45.0
CHECK_SILENT_DB = -80.0
CHECK_OVERLOADED = 20  # samples the microphone itself delivered at full scale

CHECK_SAYS = {
    "no_signal": ("No sound is arriving from this microphone.",
                  "Plug it in again or pick another input above, then try again."),
    "silent": ("The microphone is open but completely silent.",
               "Check its mute switch and Windows' Settings > Privacy > Microphone, then try again."),
    "too_little_speech": ("I didn't hear enough speech to judge.",
                          "Try again and keep talking for the five seconds."),
    "noisy": ("The room is too loud next to your voice.",
              "Move closer to the microphone or turn the noise down, then try again."),
    "overloaded": ("The microphone itself is overloaded: the sound is distorted before Jarvis gets it.",
                   "Lower the input level in Windows' sound settings or move back a little."),
    "too_quiet": ("Your voice is too quiet even with the most gain Jarvis adds.",
                  "Move closer or raise the input level in Windows' sound settings."),
    "clipping": ("The microphone is fine, but Jarvis's own gain pushed the loudest parts to full scale.",
                 "Set the microphone gain in Settings to Automatic or a lower number."),
    "ok": ("The level is good.", "Nothing to change. This checks loudness, not whether words are understood."),
}


def piece_levels(samples: np.ndarray, rate: int = 16000) -> np.ndarray:
    """The level of each 10 ms piece in dBFS."""
    size = rate // 100
    count = len(samples) // size
    if not count:
        return np.zeros(0)
    energy = np.mean(samples[:count * size].astype(np.float64).reshape(count, size) ** 2, axis=1)
    return 10 * np.log10(np.maximum(energy, 1e-9) / 32768 ** 2)


def judge_microphone(quiet: np.ndarray, speech: np.ndarray, gain="auto", rate: int = 16000) -> dict:
    """What "Check my microphone" says about two quiet seconds and five of speech: one result,
    one next step, and the numbers behind them (capture_report). The room is measured in the
    quiet part, the voice only in the pieces of the second part that stand out from it, so a
    fan alone never passes. It judges loudness; nothing here knows whether words are clear."""
    def answer(result, **detail):
        message, next_step = CHECK_SAYS[result]
        return {"result": result, "message": message, "next": next_step, "detail": detail}

    if len(quiet) + len(speech) < rate // 2:
        return answer("no_signal")
    gain_db = gain_db_for(speech, gain)
    report = capture_report(speech, gain_db, apply_gain(speech, gain_db), rate)
    if max(peak_dbfs(quiet), report["raw_peak"]) < CHECK_SILENT_DB:
        return answer("silent", **report)
    room = piece_levels(quiet, rate)
    noise = float(np.median(room)) if len(room) else -180.0
    pieces = piece_levels(speech, rate)
    voiced = pieces[pieces > max(noise + CHECK_SPEECH_OVER_NOISE_DB, -60.0)]
    speech_secs = len(voiced) / 100
    voice = float(10 * np.log10(np.mean(10 ** (voiced / 10)))) if len(voiced) else -180.0
    detail = {**report, "noise": round(noise, 1), "voice": round(voice, 1), "speech_secs": round(speech_secs, 1)}
    if report["saturated_in"] >= CHECK_OVERLOADED:
        return answer("overloaded", **detail)
    if speech_secs < CHECK_MIN_SPEECH_SECS:
        return answer("noisy" if noise > CHECK_NOISY_ROOM_DB else "too_little_speech", **detail)
    if voice - noise < CHECK_CLEAR_OVER_NOISE_DB:
        return answer("noisy", **detail)
    if report["speech_level"] < -3.0 - AUTO_MAX_DB:
        return answer("too_quiet", **detail)
    if report["clipped"]:
        return answer("clipping", **detail)
    return answer("ok", **detail)


# Windows' own endpoint id for the favourite microphone (round 3, 05). Off: the audio library
# (MME) gives no id for the stream it opened, so the id can only be matched back by name, and
# that is not yet proven on the PC. Off, the name rules of resolve_microphone decide alone.
ENDPOINT_IDENTITY = False


def microphone_by_endpoint(endpoint_id: str, endpoints: list[dict], devices: list[dict]) -> tuple[int | None, str]:
    """(device index or None, why) for a saved Windows endpoint id. `endpoints` are Windows'
    own {"id", "name"}, `devices` the audio library's {"index", "name"} (names cut at 31
    letters). Only a name that one endpoint and one device have is ever used: two microphones
    with the same name can't be told apart here, so the user is asked ("endpoint_ambiguous")."""
    wanted = next((end for end in endpoints if end["id"] == endpoint_id), None)
    if not wanted:
        return None, "endpoint_missing"

    def same(one, other):
        return bool(one and other) and (one.startswith(other) or other.startswith(one))

    if sum(1 for end in endpoints if same(end["name"], wanted["name"])) > 1:
        return None, "endpoint_ambiguous"
    fits = [device for device in devices if same(device["name"], wanted["name"])]
    if len(fits) == 1:
        return fits[0]["index"], "endpoint"
    return None, "endpoint_ambiguous" if fits else "endpoint_missing"


class MicRecovery:
    """Whether the engine may open the microphone again by itself after a device went or
    changed. Stop, Mute and a privacy switch always come first, a phone on the line keeps its
    line, and Windows' repeated notifications become one try: at most MAX_TRIES in WINDOW_SECS,
    never two within DEBOUNCE_SECS. After that only the user starts it again (reset)."""
    DEBOUNCE_SECS = 3
    MAX_TRIES = 3
    WINDOW_SECS = 60

    def __init__(self):
        self.tries: list[float] = []
        self.gave_up = False

    def may(self, now: float, *, stopped=False, muted=False, private=False, phone_line=False,
            busy=False) -> str:
        """ "go", or why not: stopped, muted, private, phone_line, busy, debounced, give_up
        (said once, when the tries ran out) and gave_up (every time after it)."""
        for held, why in ((stopped, "stopped"), (muted, "muted"), (private, "private"),
                          (phone_line, "phone_line"), (busy, "busy"), (self.gave_up, "gave_up")):
            if held:
                return why
        self.tries = [at for at in self.tries if now - at < self.WINDOW_SECS]
        if self.tries and now - self.tries[-1] < self.DEBOUNCE_SECS:
            return "debounced"
        if len(self.tries) >= self.MAX_TRIES:
            self.gave_up = True
            return "give_up"
        self.tries.append(now)
        return "go"

    def reset(self):
        self.tries, self.gave_up = [], False


def resolve_microphone(chosen: int | None, favourite: str, devices: list[dict]) -> tuple[int | None, str]:
    """(device index or None for Windows' default, why). The favourite (setting favourite_mic, a
    name) whenever it is connected: the one device with exactly that name, else the one whose
    name is the same up to where the audio library cut it (31 letters). Several that fit are
    never guessed between: then the chosen index decides if it is one of them, else the
    favourite is not used ("favourite_ambiguous"). Without a favourite the chosen one, else the
    default ("chosen_missing" when the chosen one is gone)."""
    def by_number(index):
        return any(device["index"] == index for device in devices)

    if favourite:
        fits = [device for device in devices if device["name"] == favourite]
        if not fits:
            fits = [device for device in devices
                    if device["name"].startswith(favourite) or favourite.startswith(device["name"])]
        if len(fits) == 1:
            return fits[0]["index"], "favourite"
        if len(fits) > 1:
            if any(device["index"] == chosen for device in fits):
                return chosen, "favourite"
            return (chosen, "favourite_ambiguous") if by_number(chosen) else (None, "favourite_ambiguous")
    if by_number(chosen):
        return chosen, "chosen"
    return None, "chosen_missing" if favourite or chosen is not None else "default"


def microphone_choice(index: int | None, devices: list[dict]) -> dict:
    """The settings for the one microphone the user picked. Its name is kept, because Windows numbers
    the devices anew whenever one comes or goes; the number only decides between two of the same name."""
    name = next((device["name"] for device in devices if device["index"] == index), "")
    if not name or is_sound_mapper(name):
        return {"favourite_mic": "", "input_device": None}
    twins = [device for device in devices if device["name"] == name]
    return {"favourite_mic": name, "input_device": index if len(twins) > 1 else None}


def microphone_to_use(chosen: int | None, favourite: str, devices: list[dict]) -> int | None:
    return resolve_microphone(chosen, favourite, devices)[0]


NOT_A_MICROPHONE = ("cable output", "vb-audio", "voicemeeter", "steam streaming", "stereo mix", "virtual")
BLUETOOTH_HANDSFREE = ("hands-free", "hands free", "ag audio", "bthhf", "hfp")


def is_real_microphone(name: str) -> bool:
    """False for the devices of audio programs, which carry other apps' sound and never a voice."""
    return not any(word in name.lower() for word in NOT_A_MICROPHONE)


def is_sound_mapper(name: str) -> bool:
    """ "Microsoft Sound Mapper" isn't a microphone of its own: it is whichever one is Windows' default."""
    return "soundmapper" in (name or "").lower().replace(" ", "")


def is_bluetooth_handsfree(name: str) -> bool:
    """True for Windows Bluetooth Hands-Free Profile (HFP) headset mics, which force earbuds out
    of high-quality A2DP stereo into low-bandwidth mono call audio while the mic is open."""
    low = (name or "").lower()
    return any(word in low for word in BLUETOOTH_HANDSFREE)


def non_bluetooth_microphone(devices: list[dict]) -> dict | None:
    """First real, non-Bluetooth-Hands-Free microphone (e.g. laptop array, webcam, USB mic)."""
    for device in devices:
        name = str(device.get("name") or "")
        if name and is_real_microphone(name) and not is_bluetooth_handsfree(name) and not is_sound_mapper(name):
            return device
    return None


def real_microphone(devices: list[dict], default: str = "") -> dict | None:
    """What to listen with instead of a virtual cable: Windows' default microphone (its name)
    when that is a real one, else the first real one, the earbuds' call microphone last."""
    real = [device for device in devices
            if is_real_microphone(device["name"]) and not is_sound_mapper(device["name"])]
    usual = [device for device in real if default
             and (default.startswith(device["name"]) or device["name"].startswith(default))
             and not is_bluetooth_handsfree(device["name"])]
    return next(iter(usual), None) or non_bluetooth_microphone(real) or next(iter(real), None)


# PortAudio may not be started or ended by two threads at once: it crashed Jarvis when the window
# listed the microphones while the voice engine was starting.
PORTAUDIO = threading.Lock()


def input_devices() -> list[dict]:
    """Microphones from Windows' default audio API (MME), as {"index", "name"}."""
    with PORTAUDIO:
        return list_inputs(pyaudio.PyAudio())


def list_inputs(audio: pyaudio.PyAudio) -> list[dict]:
    try:
        host_api = audio.get_default_host_api_info()["index"]
        devices = []
        for i in range(audio.get_device_count()):
            info = audio.get_device_info_by_index(i)
            if info["hostApi"] == host_api and info["maxInputChannels"] > 0:
                devices.append({"index": i, "name": info["name"]})
        return devices
    finally:
        audio.terminate()
