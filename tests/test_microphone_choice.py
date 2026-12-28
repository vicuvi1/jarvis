"""Microphone 06: the microphone that was chosen is the one that is used, and the gain never
flattens a loud beginning or leaves the quiet end unheard. All sound here is made up."""
import numpy as np
import pytest

from voice import audio
from voice.audio import (
    apply_gain,
    capture_report,
    gain_db_for,
    microphone_choice,
    microphone_to_use,
    resolve_microphone,
)

USB = [{"index": 7, "name": "Microphone (USB)"}, {"index": 8, "name": "Microphone (USB) #2"}]
RATE = 16000


def test_the_second_usb_microphone_is_the_second_one_in_either_order():
    """B01. Before: asking for "#2" (index 8) gave 7, and the reversed list gave another answer."""
    for devices in (USB, USB[::-1]):
        assert resolve_microphone(8, "Microphone (USB) #2", devices) == (8, "favourite")
        assert resolve_microphone(8, "Microphone (USB)", devices) == (7, "favourite")
        assert microphone_to_use(None, "Microphone (USB) #2", devices) == 8


def test_a_name_cut_at_31_letters_still_finds_its_one_microphone():
    long_name = "Headset (Galaxy Buds Hands-Free AG Audio)"
    devices = [{"index": 1, "name": "Webcam"}, {"index": 4, "name": long_name[:31]}]
    assert resolve_microphone(1, long_name, devices) == (4, "favourite")
    assert resolve_microphone(1, long_name[:29], devices) == (4, "favourite")


@pytest.mark.parametrize("order", [1, -1])
def test_two_that_fit_are_never_guessed_between(order):
    twins = [{"index": 3, "name": "Microphone (USB Audio Device)"}, {"index": 5, "name": "Microphone (USB Audio Device)"}][::order]
    assert resolve_microphone(5, "Microphone (USB Audio Device)", twins) == (5, "favourite")
    assert resolve_microphone(3, "Microphone (USB Audio Device)", twins) == (3, "favourite")
    assert resolve_microphone(None, "Microphone (USB Audio Device)", twins) == (None, "favourite_ambiguous")
    cut = [{"index": 3, "name": "Microphone (USB Audio"}, {"index": 5, "name": "Microphone (USB Audio Dev"}][::order]
    assert resolve_microphone(None, "Microphone (USB Audio Device)", cut) == (None, "favourite_ambiguous")
    other = [*twins, {"index": 9, "name": "Webcam"}]
    assert resolve_microphone(9, "Microphone (USB Audio Device)", other) == (9, "favourite_ambiguous")


def test_default_fixed_and_missing_choices_say_why():
    """B02. A number that now belongs to nothing is never used; a microphone that was picked and
    isn't connected leaves Windows' default, and says so."""
    assert resolve_microphone(None, "", USB) == (None, "default")
    assert resolve_microphone(8, "", USB) == (8, "chosen")
    assert resolve_microphone(9, "", USB) == (None, "chosen_missing")
    assert resolve_microphone(8, "Headset (Buds)", USB) == (8, "chosen")
    assert resolve_microphone(None, "Headset (Buds)", []) == (None, "chosen_missing")


def test_picking_a_microphone_remembers_its_name():
    """One choice (phase 5): the name finds the earbuds again after they were away, on any number."""
    assert microphone_choice(8, USB) == {"favourite_mic": "Microphone (USB) #2", "input_device": None}
    twins = [{"index": 2, "name": "USB mic"}, {"index": 5, "name": "USB mic"}]
    assert microphone_choice(5, twins) == {"favourite_mic": "USB mic", "input_device": 5}
    assert microphone_choice(None, USB) == microphone_choice(99, USB) == {"favourite_mic": "", "input_device": None}
    assert microphone_choice(0, [{"index": 0, "name": "Microsoft Sound Mapper - Input"}]) == {"favourite_mic": "", "input_device": None}


# Gain

def clipped(samples) -> int:
    return int(np.count_nonzero(np.abs(samples.astype(np.int32)) >= 32767))


def level(samples) -> float:
    return 20 * np.log10(max(float(np.sqrt(np.mean(samples.astype(np.float64) ** 2))), 1e-9) / 32768)


def tone(amplitude, samples, hz=220):
    return (amplitude * np.sin(2 * np.pi * hz * np.arange(samples) / RATE)).astype(np.int16)


def loud_then_quiet():
    """The assignment's stress input, as a voice-like tone: a loud first tenth of a second."""
    return np.concatenate([tone(8000, 1600), tone(400, 14400)])


CASES = {
    "loud start": loud_then_quiet,
    "quiet start": lambda: np.concatenate([tone(300, 8000), tone(6000, 8000)]),
    "late door slam": lambda: np.concatenate([tone(500, 12800), tone(20000, 800), tone(500, 2400)]),
    "key tap": lambda: np.concatenate([np.full(40, 12000, dtype=np.int16), tone(600, 15960)]),
    "alternating signed peaks": lambda: np.tile(np.array([32767, -32768], dtype=np.int16), 8000),
    "silence": lambda: np.zeros(RATE, dtype=np.int16),
}


def test_the_stress_input_clipped_before_and_does_not_now(monkeypatch):
    samples = loud_then_quiet()
    gain = gain_db_for(samples, "auto")
    monkeypatch.setattr(audio, "GAIN_LIMITER", False)
    assert gain == 30 and clipped(apply_gain(samples, gain)) > 300
    monkeypatch.setattr(audio, "GAIN_LIMITER", True)
    assert clipped(apply_gain(samples, gain)) == 0


@pytest.mark.parametrize("name", list(CASES))
def test_no_clean_sound_is_pushed_to_full_scale(name):
    """B03."""
    samples = CASES[name]()
    out = apply_gain(samples, gain_db_for(samples, "auto"))
    report = capture_report(samples, gain_db_for(samples, "auto"), out)
    assert report["clipped"] == 0, report
    if name == "silence":
        assert not out.any() and report["raw_peak"] <= -180
    if name == "alternating signed peaks":
        assert report["saturated_in"] == 16000 and report["clipped"] == 0


def test_the_limiter_keeps_the_quiet_words_a_peak_cap_would_lose():
    """The two fixes on the same sound. A cap on the whole recording's peak clips nothing but
    leaves the quiet words about 18 dB lower; the limiter clips nothing and keeps their gain."""
    samples = loud_then_quiet()
    gain = gain_db_for(samples, "auto")
    quiet = slice(4000, 16000)
    peak = float(np.max(np.abs(samples.astype(np.int32))))
    capped = apply_gain(samples, min(gain, 20 * np.log10(32767 / peak)))
    limited = apply_gain(samples, gain)
    assert clipped(capped) == 0 and clipped(limited) == 0
    assert level(limited[quiet]) - level(capped[quiet]) > 15
    assert abs(level(limited[quiet]) - (level(samples[quiet]) + gain)) < 0.5
    first_word = level(limited[:1600])
    assert -8 < first_word < 0


def test_sound_that_fits_is_exactly_what_it_was(monkeypatch):
    samples = tone(3000, RATE)
    for gain in (0.0, 6.0, gain_db_for(samples, "auto"), -6.0):
        with_limiter = apply_gain(samples, gain)
        monkeypatch.setattr(audio, "GAIN_LIMITER", False)
        assert np.array_equal(with_limiter, apply_gain(samples, gain))
        monkeypatch.setattr(audio, "GAIN_LIMITER", True)
    assert gain_db_for(samples, "off") == 0 and gain_db_for(samples, 12) == 12


def test_the_gain_returns_within_a_tenth_of_a_second_and_never_jumps():
    samples = np.concatenate([tone(500, 4000), tone(20000, 400), tone(500, 8000)])
    factors = audio.limiter_gain(samples.astype(np.float64) * 10 ** (30 / 20))
    assert factors.min() < 0.2 and factors[:3000].min() == 1
    assert factors[4400 + audio.LIMIT_BLOCK * (audio.RELEASE_BLOCKS + 2):].min() == 1
    after = factors[4480:]
    assert np.max(np.abs(np.diff(after))) < 0.01


def test_the_numbers_of_a_recording_say_whose_fault_the_clipping_is():
    hot = np.concatenate([np.full(100, 32767, dtype=np.int16), np.full(50, -32768, dtype=np.int16), tone(4000, RATE)])
    report = capture_report(hot, 0.0, apply_gain(hot, 0.0))
    assert (report["saturated_in"], report["clipped"], report["raw_peak"]) == (150, 0, 0.0)
    quiet = tone(200, RATE)
    report = capture_report(quiet, gain_db_for(quiet, "auto"), apply_gain(quiet, gain_db_for(quiet, "auto")))
    assert report["gain_db"] == 30 and report["speech_level"] < -40 and report["clipped"] == 0
    assert set(report) == {"samples", "raw_peak", "speech_level", "quiet_level", "gain_db", "out_peak",
                           "saturated_in", "clipped"}
