"""Microphone gain and the list of input devices."""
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


def existing_input_device(index: int | None) -> int | None:
    """The saved microphone if it is still plugged in, else None (Windows' default mic)."""
    if index is None:
        return None
    return index if any(device["index"] == index for device in input_devices()) else None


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
    return None, "default" if chosen is None else "chosen_missing"


def microphone_to_use(chosen: int | None, favourite: str, devices: list[dict]) -> int | None:
    return resolve_microphone(chosen, favourite, devices)[0]


NOT_A_MICROPHONE = ("cable output", "vb-audio", "voicemeeter", "steam streaming", "stereo mix", "virtual")
BLUETOOTH_HANDSFREE = ("hands-free", "hands free", "ag audio", "bthhf", "hfp")


def is_real_microphone(name: str) -> bool:
    """False for the devices of audio programs, which carry other apps' sound and never a voice."""
    return not any(word in name.lower() for word in NOT_A_MICROPHONE)


def is_bluetooth_handsfree(name: str) -> bool:
    """True for Windows Bluetooth Hands-Free Profile (HFP) headset mics, which force earbuds out
    of high-quality A2DP stereo into low-bandwidth mono call audio while the mic is open."""
    low = (name or "").lower()
    return any(word in low for word in BLUETOOTH_HANDSFREE)


def non_bluetooth_microphone(devices: list[dict]) -> dict | None:
    """First real, non-Bluetooth-Hands-Free microphone (e.g. laptop array, webcam, USB mic)."""
    for device in devices:
        name = str(device.get("name") or "")
        if name and is_real_microphone(name) and not is_bluetooth_handsfree(name):
            return device
    return None


def input_devices() -> list[dict]:
    """Microphones from Windows' default audio API (MME), as {"index", "name"}."""
    audio = pyaudio.PyAudio()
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
