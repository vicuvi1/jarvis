""" "Only my voice": a sentence that opened a turn without the talk key counts only when it sounds
like the user. A small speaker model (WeSpeaker ResNet34, through onnx-asr, on the CPU) turns a
recording into a list of numbers; two recordings of one person give nearly the same direction.

The user's voice print is the average of some of their own recordings, kept in one file on this PC
(data/my_voice.npy) and deleted with "Forget my voice". The talk key always works for anybody.
"""
import time
from functools import lru_cache
from pathlib import Path

import numpy as np

from core.paths import DATA_DIR

MODEL = "Wespeaker/wespeaker-voxceleb-resnet34-LM"
PRINT_FILE = DATA_DIR / "my_voice.npy"
RATE = 16000
# 1 is the same direction, 0 has nothing in common. Sentences of one person on one microphone are
# usually above 0.6, other people below 0.3: a wrong "not you" is worse than a stranger's sentence.
SAME_PERSON = 0.42
SHORTEST_SECS = 0.65
LEARN_FROM, FEWEST = 12, 5


@lru_cache(maxsize=1)
def load_model():
    import onnxruntime
    from onnx_asr.manager import Manager
    from onnx_asr.model_specs import create_se_resolver

    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = 2
    return Manager({"sess_options": options}).create_se(create_se_resolver(MODEL))


def voice_print(samples: np.ndarray) -> np.ndarray:
    """One recording (16 kHz, int16) as a direction of length 1."""
    found = np.asarray(load_model().embedding(samples.astype(np.float32) / 32768, sample_rate=RATE)).reshape(-1)
    return found / (np.linalg.norm(found) or 1.0)


def learn(recordings: list[np.ndarray], file: Path = PRINT_FILE) -> dict:
    """Average the user's recordings and keep the result, after a check on this PC: each recording
    must be recognised by the average of the others. Returns {"used", "ms"}, the milliseconds one
    look takes here; ValueError says in plain words why it didn't work."""
    long_enough = [one for one in recordings if len(one) >= SHORTEST_SECS * 1.5 * RATE][:LEARN_FROM]
    if len(long_enough) < FEWEST:
        raise ValueError(f"I need at least {FEWEST} longer sentences said with the talk key. Keep recordings "
                         "on in the talk log, talk to me a bit, and press Learn again.")
    voice_print(long_enough[0])  # loading the model doesn't count in the time below
    began = time.perf_counter()
    prints = np.array([voice_print(one) for one in long_enough])
    ms = round((time.perf_counter() - began) * 1000 / len(prints))
    average = prints.mean(axis=0)
    missed = 0
    for one in prints:
        others = average * len(prints) - one
        missed += np.dot(one, others / np.linalg.norm(others)) < SAME_PERSON
    if missed > len(prints) // 6:
        raise ValueError(f"I didn't recognise you in {missed} of {len(prints)} of your own sentences, so this would "
                         "ignore you too often. Nothing was changed.")
    file.parent.mkdir(parents=True, exist_ok=True)
    np.save(file, average / np.linalg.norm(average))
    return {"used": len(prints), "ms": ms}


def forget(file: Path = PRINT_FILE):
    file.unlink(missing_ok=True)


class MyVoice:
    """Answers "is that the user?" for the gate. When it can't tell, the answer is yes."""

    def __init__(self, file: Path = PRINT_FILE):
        self.mine = np.load(file) if file.exists() else None
        self.last_ms = 0

    def is_me(self, samples: np.ndarray) -> bool:
        if self.mine is None or len(samples) < SHORTEST_SECS * RATE:
            return True
        began = time.perf_counter()
        alike = float(np.dot(voice_print(samples), self.mine))
        self.last_ms = round((time.perf_counter() - began) * 1000)
        return alike >= SAME_PERSON
