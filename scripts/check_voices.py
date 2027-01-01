"""Do the voices and the speech recognition really work? Each voice says known sentences and Parakeet or
Whisper writes down what it heard; each recogniser hears the same sentences.

    python scripts/check_voices.py                 # everything that runs on this PC
    python scripts/check_voices.py voices          # only part: voices, supertonic, piper, hearing, turns, online
    python scripts/check_voices.py online          # the online voices whose keys are saved (a few letters each)

Uses the app's own factories (make_tts, make_stt), nothing is played or recorded, and only the made-up
sentences below leave the PC, with "online". First use downloads the models. Ends with 1 when something failed.
"""
import asyncio
import re
import sys
import time
import unicodedata
from functools import lru_cache
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ENGLISH = ("The weather in London is sunny today, and it will rain tomorrow evening.",
           "Your next meeting starts at half past ten with the design team.")
ROMANIAN = ("Vremea este frumoasă astăzi, dar mâine seară va ploua.",
            "Următoarea întâlnire începe la ora zece și jumătate.")
OTHERS = {"de": "Das Wetter ist heute schön, aber morgen wird es regnen.",
          "fr": "Il fait beau aujourd'hui, mais demain il va pleuvoir.",
          "es": "Hoy hace buen tiempo, pero mañana va a llover.",
          "it": "Oggi il tempo è bello, ma domani pioverà.",
          "pt": "Hoje o tempo está bom, mas amanhã vai chover.",
          "nl": "Het weer is vandaag mooi, maar morgen gaat het regenen.",
          "pl": "Dzisiaj jest ładna pogoda, ale jutro będzie padać.",
          "ru": "Сегодня хорошая погода, но завтра будет дождь.",
          "uk": "Сьогодні гарна погода, але завтра буде дощ."}
RATE = 16000
MOST_WRONG = 0.25  # share of wrong words: a listener still understands the sentence
BROKEN = 0.6  # between the two it works, but badly


def plain(text: str) -> list[str]:
    folded = unicodedata.normalize("NFD", text.lower())
    folded = "".join(letter for letter in folded if not unicodedata.combining(letter))
    folded = re.sub(r"\b10[.:]30\b", "half past ten", folded)
    return re.findall(r"\w+", re.sub(r"\bto (?=day|morrow)", "to", folded))


def wrong_words(said: str, heard: str) -> float:
    """Word error rate: words changed, missing or added, per word that was said."""
    said, heard = plain(said), plain(heard)
    row = list(range(len(heard) + 1))
    for i, word in enumerate(said, 1):
        before, row[0] = row[0], i
        for j, other in enumerate(heard, 1):
            before, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, before + (word != other))
    return row[-1] / max(1, len(said))


@lru_cache(maxsize=1)
def whisper():
    from faster_whisper import WhisperModel

    return WhisperModel("small", device="cpu", compute_type="int8")


def hear(samples: np.ndarray, language: str) -> str:
    if language == "en":
        from voice.parakeet import transcribe

        return transcribe(samples)
    parts, _ = whisper().transcribe(samples.astype(np.float32) / 32768, language=language)
    return " ".join(part.text for part in parts)


def at_rate(samples: np.ndarray, rate: int) -> np.ndarray:
    if rate == RATE:
        return samples
    from scipy.signal import resample_poly

    return np.clip(resample_poly(samples.astype(float), RATE, rate), -32768, 32767).astype(np.int16)


async def say(tts, text: str) -> tuple[np.ndarray, float, float]:
    """(16 kHz sound, ms to the first sound, seconds of work per second of speech)."""
    from pipecat.frames.frames import TTSAudioRawFrame

    async def nothing(*_args, **_kwargs):
        pass

    tts.cache_dir, tts.stop_ttfb_metrics, tts.start_tts_usage_metrics = None, nothing, nothing
    start, first, sounds, rate = time.perf_counter(), 0.0, [], RATE
    async for frame in tts.run_tts(text, f"check-{start}"):
        if isinstance(frame, TTSAudioRawFrame):
            first = first or (time.perf_counter() - start) * 1000
            sounds.append(np.frombuffer(frame.audio, np.int16))
            rate = frame.sample_rate
        elif getattr(frame, "error", ""):
            raise RuntimeError(frame.error)
    if not sounds:
        raise RuntimeError("no sound")
    sound = np.concatenate(sounds)
    return at_rate(sound, rate), first, (time.perf_counter() - start) / (len(sound) / rate)


class Report:
    def __init__(self):
        self.failed = 0

    def line(self, name: str, ok: bool, detail: str, weak: bool = False):
        self.failed += not ok and not weak
        print(f"{'ok  ' if ok else 'weak' if weak else 'FAIL'} {name:<46} {detail}", flush=True)

    async def voice(self, name: str, make, sentences, language: str):
        try:
            tts = make()
            await say(tts, sentences[0])  # loading the model isn't counted
            wrong, firsts, speeds, heard = [], [], [], []
            for text in sentences:
                sound, first, speed = await say(tts, text)
                loud = np.abs(sound.astype(int))
                clipped = float((loud >= 32767).mean())
                if loud.max() < 1500 or clipped > 0.001:
                    raise RuntimeError(f"bad sound: loudest {loud.max()}, {clipped:.2%} clipped")
                heard.append(await asyncio.to_thread(hear, sound, language))
                wrong.append(wrong_words(text, heard[-1]))
                firsts.append(first)
                speeds.append(speed)
        except Exception as error:  # noqa: BLE001
            self.line(name, False, f"{type(error).__name__}: {error}"[:300])
            return
        ok = max(wrong) <= MOST_WRONG
        self.line(name, ok, f"{np.mean(wrong):4.0%} wrong words, first sound {np.mean(firsts):5.0f} ms, "
                            f"{np.mean(speeds):.2f} x real time" + ("" if ok else f"  heard: {heard}"),
                  weak=max(wrong) <= BROKEN)


async def voices(report: Report):
    """Every Kokoro voice, and the full model with the default one."""
    from voice.speech import KOKORO_VOICES, make_tts

    for voice in KOKORO_VOICES:
        await report.voice(f"natural {voice}", lambda v=voice: make_tts("en", "natural", v), ENGLISH, "en")
    await report.voice("kokoro int8 bm_george_fable", lambda: make_tts("en", "kokoro", "bm_george_fable"), ENGLISH, "en")


async def supertonic(report: Report):
    """The other natural voice on this PC, which speaks both languages."""
    from voice import room
    from voice.speech import make_tts
    from voice.supertonic import VOICES

    usual = room.knobs({}, "local")
    for language, sentences in (("en", ENGLISH), ("ro", ROMANIAN)):
        for voice in VOICES if language == "en" else [usual["voice"]]:
            await report.voice(f"supertonic {voice}, {language}", lambda v=voice, one=language: make_tts(
                one, "supertonic", local=usual | {"voice": v}), sentences, language)


async def piper(report: Report):
    from voice.speech import LANGUAGES, PIPER_VOICES, make_tts

    for voice in PIPER_VOICES:
        await report.voice(f"piper {voice}", lambda v=voice: make_tts("en", "piper", v), ENGLISH, "en")
    for language in LANGUAGES:
        if language != "en":
            sentences = ROMANIAN if language == "ro" else (OTHERS[language],)
            await report.voice(f"piper {LANGUAGES[language][1]}", lambda one=language: make_tts(one), sentences, language)


async def sample(language: str) -> list[tuple[str, np.ndarray]]:
    """The sentences as a microphone would hear them: a voice of this PC, quieter, with a little noise."""
    from voice.speech import make_tts

    tts = make_tts("en", "natural", "am_michael") if language == "en" else make_tts(language)
    noise = np.random.default_rng(1)
    found = []
    for text in ENGLISH if language == "en" else ROMANIAN:
        sound, _, _ = await say(tts, text)
        sound = sound * (6000 / np.abs(sound.astype(int)).max())
        sound = np.concatenate([np.zeros(RATE // 3), sound, np.zeros(RATE // 3)])
        found.append((text, (sound + noise.normal(0, 40, len(sound))).astype(np.int16)))
    return found


async def hearing(report: Report):
    """Each recogniser the settings offer that runs on this PC, through the service the engine uses."""
    from pipecat.frames.frames import TranscriptionFrame

    from voice.stt import STT_OPTIONS, make_stt

    english, romanian = await sample("en"), await sample("ro")
    tries = [(name, "en", english) for name in STT_OPTIONS if name != "deepgram"]
    tries += [(name, "ro", romanian) for name in ("parakeet", "whisper-small.en")]
    for name, language, sentences in tries:
        title = f"{name} hears {'English' if language == 'en' else 'Romanian'}"
        try:
            stt = make_stt(name, None, language)

            async def nothing(*_args, **_kwargs):
                pass

            stt.start_processing_metrics = stt.stop_processing_metrics = nothing
            wrong, times, heard = [], [], []
            for text, sound in [sentences[0], *sentences]:  # the first one also loads the model
                start = time.perf_counter()
                words = [f.text async for f in stt.run_stt(sound.tobytes()) if isinstance(f, TranscriptionFrame)]
                times.append((time.perf_counter() - start) * 1000)
                heard.append(" ".join(words))
                wrong.append(wrong_words(text, heard[-1]))
        except Exception as error:  # noqa: BLE001
            report.line(title, False, f"{type(error).__name__}: {error}"[:300])
            continue
        ok = max(wrong) <= MOST_WRONG
        report.line(title, ok, f"{np.mean(wrong[1:]):4.0%} wrong words, {np.mean(times[1:]):5.0f} ms a sentence"
                    + ("" if ok else f"  heard: {heard[1:]}"), weak=max(wrong) <= BROKEN)


async def turns(report: Report):
    """Noticing speech (Silero), the end of a sentence (Smart Turn), who speaks, and a voice message."""
    import io

    import av
    from pipecat.audio.vad.silero import SileroVADAnalyzer

    from voice.my_voice import SAME_PERSON, voice_print
    from voice.speech import make_tts
    from voice.voice_note import words
    from voice.wake_word import NORMAL_VAD, load_turn_model

    (text, sound), (_, second) = await sample("en")
    vad = SileroVADAnalyzer(sample_rate=RATE, params=NORMAL_VAD)
    vad.set_sample_rate(RATE)
    size = vad.num_frames_required()

    def confidence(samples):
        return [float(np.max(vad.voice_confidence(samples[i:i + size].tobytes())))
                for i in range(0, len(samples) - size, size)]

    quiet = np.random.default_rng(2).normal(0, 60, RATE * 2).astype(np.int16)
    heard, silent = np.mean(np.array(confidence(sound)) > 0.6), np.mean(np.array(confidence(quiet)) > 0.6)
    report.line("Silero notices speech, not noise", heard > 0.5 and silent < 0.05,
                f"speech in {heard:.0%} of a sentence, in {silent:.0%} of noise")

    turn = load_turn_model()
    whole = turn._predict_endpoint(sound.astype(np.float32) / 32768)["probability"]
    cut = turn._predict_endpoint(sound[:int(len(sound) * 0.7)].astype(np.float32) / 32768)["probability"]
    report.line("Smart Turn knows a finished sentence", whole > 0.5 > cut, f"whole {whole:.2f}, cut off {cut:.2f}")

    other, _, _ = await say(make_tts("en", "natural", "af_heart"), ENGLISH[0])
    me = voice_print(sound)
    same, stranger = float(me @ voice_print(second)), float(me @ voice_print(other))
    report.line("Only my voice", same > SAME_PERSON > stranger, f"same person {same:.2f}, another one {stranger:.2f}")

    file = io.BytesIO()
    with av.open(file, "w", format="ogg") as container:
        stream = container.add_stream("libopus", rate=48000, layout="mono")
        frame = av.AudioFrame.from_ndarray(sound.reshape(1, -1), format="s16", layout="mono")
        frame.sample_rate = RATE
        for packet in [*stream.encode(frame), *stream.encode(None)]:
            container.mux(packet)
    note = await asyncio.to_thread(words, file.getvalue())
    report.line("A voice message from the phone", wrong_words(text, note) <= MOST_WRONG, note)


async def online(report: Report):
    """The online voices alone, without the voice on this PC behind them."""
    from core.settings import env_var
    from voice import room
    from voice.cartesia import RECOMMENDED, CartesiaVoice
    from voice.edge import EDGE_VOICES, EDGE_VOICES_RO, EdgeVoice
    from voice.services import SERVICES
    from voice.speech import OpenAIVoice, make_tts
    from voice.speech_plan import voice_key

    tries = [(f"edge {voice}", lambda v=voice: EdgeVoice(v), ENGLISH, "en") for voice in EDGE_VOICES]
    tries += [(f"edge {voice}", lambda v=voice: EdgeVoice(v), ROMANIAN, "ro") for voice in EDGE_VOICES_RO]
    if key := env_var("CARTESIA_API_KEY"):
        tries += [("cartesia, English", lambda: CartesiaVoice(key, next(iter(RECOMMENDED)), "", "en"), ENGLISH, "en"),
                  ("cartesia, Romanian", lambda: CartesiaVoice(key, "", "", "ro"), ROMANIAN, "ro")]
    if openai := env_var("OPENAI_API_KEY"):
        tries.append(("openai", lambda: OpenAIVoice(openai, "ash"), ENGLISH, "en"))
    for place, service in SERVICES.items():
        if key := voice_key(place):
            tries.append((place, lambda s=service, k=key, p=place: s(k, room.knobs({}, p)), ENGLISH, "en"))
    for name, make, sentences, language in tries:
        await report.voice(name, lambda m=make, one=language: make_tts(one, "piper", None, (m(),), online_only=True),
                           sentences, language)


PARTS = {"voices": voices, "supertonic": supertonic, "piper": piper, "hearing": hearing, "turns": turns, "online": online}


async def main() -> int:
    report = Report()
    for part in sys.argv[1:] or [name for name in PARTS if name != "online"]:
        await PARTS[part](report)
    print(f"{report.failed} failed" if report.failed else "Everything works.")
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
