"""Microphone gain and the list of input devices."""
import numpy as np
import pyaudio


def peak_dbfs(samples: np.ndarray) -> float:
    peak = float(np.max(np.abs(samples.astype(np.float64)))) if len(samples) else 0.0
    return 20 * np.log10(max(peak, 1e-9) / 32768)


def gain_db_for(samples: np.ndarray, gain) -> float:
    """gain: "off", "auto" (loudest sample to -3 dBFS) or a number of dB."""
    if gain == "off" or gain is None:
        return 0.0
    if gain == "auto":
        return -3.0 - peak_dbfs(samples)
    return float(gain)


def apply_gain(samples: np.ndarray, gain_db: float) -> np.ndarray:
    scaled = samples.astype(np.float64) * 10 ** (gain_db / 20)
    return np.clip(scaled, -32768, 32767).astype(np.int16)


def existing_input_device(index: int | None) -> int | None:
    """The saved microphone if it is still plugged in, else None (Windows' default mic)."""
    if index is None:
        return None
    return index if any(device["index"] == index for device in input_devices()) else None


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
