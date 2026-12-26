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


def apply_gain(samples: np.ndarray, gain_db: float) -> np.ndarray:
    scaled = samples.astype(np.float64) * 10 ** (gain_db / 20)
    return np.clip(scaled, -32768, 32767).astype(np.int16)


def existing_input_device(index: int | None) -> int | None:
    """The saved microphone if it is still plugged in, else None (Windows' default mic)."""
    if index is None:
        return None
    return index if any(device["index"] == index for device in input_devices()) else None


def microphone_to_use(chosen: int | None, favourite: str, devices: list[dict]) -> int | None:
    """The favourite one whenever it is connected (setting favourite_mic, a name), else the chosen
    one, else None: Windows' default."""
    for device in devices:
        if favourite and (device["name"].startswith(favourite) or favourite.startswith(device["name"])):
            return device["index"]
    return chosen if any(device["index"] == chosen for device in devices) else None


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
