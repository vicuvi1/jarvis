import json
import textwrap
import threading
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest
from pipecat.frames.frames import ErrorFrame, TTSAudioRawFrame

from voice import reply_cache
from voice.reply_cache import MAX_BYTES_PER_REPLY, MAX_REPLIES, ReplyCache
from voice.speech import FirstClauseAggregator, warm_up


class LocalVoice:
    def __init__(self):
        self._settings = SimpleNamespace(voice="first", language="en", speed=1)
        self.calls = 0
        self.fail = False

    async def stop_ttfb_metrics(self):
        pass

    async def run_tts(self, text, context_id):
        self.calls += 1
        for audio in (b"ab", b"cd"):
            yield TTSAudioRawFrame(audio=audio, sample_rate=24000, num_channels=1,
                                   context_id=context_id)
        if self.fail:
            yield ErrorFrame(error="failed")


class Voice(ReplyCache, LocalVoice):
    async def speak(self, text, context="turn"):
        return [frame async for frame in self.run_tts(text, context)]


async def test_replay_preserves_pcm_with_new_frames_and_context():
    voice = Voice()
    original = await voice.speak("Next one.")
    replay = await voice.speak("Next one.", "another")
    assert voice.calls == 1
    assert [f.audio for f in replay] == [b"ab", b"cd"]
    assert all(f.context_id == "another" and f.sample_rate == 24000 for f in replay)
    assert not {f.id for f in original}.intersection(f.id for f in replay)
    voice._settings.voice = "second"
    await voice.speak("Next one.")
    assert voice.calls == 2


async def test_warmup_and_exact_numeric_matches_only():
    voice = Voice()
    await warm_up(voice)
    await voice.speak("Done.")
    await voice.speak("It's 12:45.")
    await voice.speak("It's 12:45.")
    await voice.speak("It's 12:46.")
    assert voice.calls == 3
    for _ in range(2):
        await voice.speak("It's 12:46. Call Alex.")
    assert voice.calls == 5
    for i in range(100):
        await voice.speak(f"Volume {i}.")
    assert len(voice._replies) == MAX_REPLIES


async def test_interruption_and_error_never_cache_audio():
    voice = Voice()
    stream = voice.run_tts("Paused.", "cut")
    await anext(stream)
    await stream.aclose()
    voice.fail = True
    await voice.speak("Paused.")
    voice.fail = False
    await voice.speak("Paused.")
    assert voice.calls == 3


async def test_first_question_starts_before_next_token():
    aggregator = FirstClauseAggregator()
    assert [item.text async for item in aggregator.aggregate("Which one?")] == ["Which one?"]
    assert not [item async for item in aggregator.aggregate(" The blue one.")]
    assert (await aggregator.flush()).text == "The blue one."


# Phase 06: bounded memory, safe disk clips, cache identity and a disk budget.

PCM = b"\x01\x00" * 50


def texts(voice):
    return [part for key in voice._replies for part in key
            if isinstance(part, str) and part.endswith(".")]


class DiskVoice(Voice):
    """Every allowed phrase is already on disk: no speech service should run."""

    def __init__(self, on_disk=lambda key: True):
        super().__init__()
        self.loads = 0
        self.on_disk = on_disk

    def _load(self, key):
        if not self.on_disk(key):
            return None
        self.loads += 1
        return [(PCM, 24000, 1)]


async def test_eighty_disk_hits_keep_exactly_the_newest_sixty_four():
    voice = DiskVoice()
    for i in range(80):
        frames = await voice.speak(f"Volume {i}.")
        assert b"".join(f.audio for f in frames) == PCM
        assert voice.from_cache is True
        assert len(voice._replies) <= MAX_REPLIES
    assert voice.calls == 0 and voice.loads == 80
    assert len(voice._replies) == MAX_REPLIES == 64
    assert texts(voice) == [f"Volume {i}." for i in range(16, 80)]


async def test_mixed_disk_and_generated_stay_bounded_and_a_used_old_entry_survives():
    voice = DiskVoice(on_disk=lambda key: any(part == f"Volume {n}." for part in key
                                              for n in range(0, 200, 2)))
    await voice.speak("Done.")
    for i in range(150):
        await voice.speak(f"Volume {i}.")
        assert len(voice._replies) <= MAX_REPLIES
        if i % 20 == 0:
            await voice.speak("Done.")
            assert voice.from_cache is True
    assert voice.calls == 76 and voice.loads == 75
    assert "Done." in texts(voice)
    assert texts(voice)[-1] == "Volume 149."
    calls = voice.calls
    await voice.speak("Done.")
    assert voice.calls == calls


async def test_a_memory_hit_refreshes_recency():
    voice = Voice()
    for i in range(MAX_REPLIES):
        await voice.speak(f"Volume {i}.")
    await voice.speak("Volume 0.")
    await voice.speak("Volume 500.")
    assert "Volume 0." in texts(voice) and "Volume 1." not in texts(voice)


async def test_disallowed_text_is_never_cached_in_memory_or_on_disk(tmp_path):
    voice = Voice()
    voice.cache_dir = tmp_path
    for text in ("Done. Call Alex.", "Volume 50. Your code is 4821.",
                 "It's 12:45 at Alex's.", "Your PIN is 1234.", "Volume 1000."):
        await voice.speak(text)
        await voice.speak(text)
    assert voice.calls == 10
    assert not voice._replies and not list(tmp_path.iterdir())


def saved_clip(tmp_path):
    clips = [path for path in tmp_path.iterdir() if path.suffix == ".wav"]
    assert len(clips) == 1
    return clips[0]


def write_wav(path, frames, channels=1, width=2, rate=24000):
    with wave.open(str(path), "wb") as clip:
        clip.setnchannels(channels)
        clip.setsampwidth(width)
        clip.setframerate(rate)
        clip.writeframes(frames)


def garbage(path):
    path.write_bytes(b"RIFF\x00\x00not a wave file at all")


def truncated(path):
    write_wav(path, PCM)
    path.write_bytes(path.read_bytes()[:-10])


def empty(path):
    write_wav(path, b"")


def three_channels(path):
    write_wav(path, b"\x01\x00" * 60, channels=3)


def eight_bit(path):
    write_wav(path, b"\x01" * 60, width=1)


def oversized(path):
    write_wav(path, b"\x01\x00" * (MAX_BYTES_PER_REPLY // 2 + 1))


def odd_rate(path):
    write_wav(path, PCM, rate=1000)


@pytest.mark.parametrize("damage", [garbage, truncated, empty, three_channels, eight_bit,
                                    oversized, odd_rate])
async def test_a_malformed_clip_on_disk_is_a_safe_miss(tmp_path, damage):
    first = Voice()
    first.cache_dir = tmp_path
    await first.speak("Done.")
    damage(saved_clip(tmp_path))
    again = Voice()
    again.cache_dir = tmp_path
    frames = await again.speak("Done.")
    assert again.calls == 1 and again.from_cache is False
    assert b"".join(f.audio for f in frames) == b"abcd"
    with wave.open(str(saved_clip(tmp_path)), "rb") as clip:
        assert clip.readframes(clip.getnframes()) == b"abcd"


async def test_an_oversized_clip_is_refused_before_it_is_read(tmp_path, monkeypatch):
    first = Voice()
    first.cache_dir = tmp_path
    await first.speak("Done.")
    oversized(saved_clip(tmp_path))
    reads = []
    real_open = wave.open
    monkeypatch.setattr(reply_cache.wave, "open",
                        lambda *args, **kwargs: reads.append(args) or real_open(*args, **kwargs))
    again = Voice()
    again.cache_dir = tmp_path
    again._save = lambda key, chunks: None
    await again.speak("Done.")
    assert again.calls == 1 and reads == []


async def test_a_failed_or_interrupted_generation_leaves_nothing_on_disk(tmp_path):
    voice = Voice()
    voice.cache_dir = tmp_path
    stream = voice.run_tts("Paused.", "cut")
    await anext(stream)
    await stream.aclose()
    voice.fail = True
    await voice.speak("Paused.")
    assert not voice._replies and not list(tmp_path.iterdir())


async def test_a_clip_is_written_whole_in_the_same_folder_then_moved(tmp_path, monkeypatch):
    seen = []
    real_replace = reply_cache.os.replace

    def replace(source, target):
        source, target = Path(source), Path(target)
        assert source.parent == target.parent == tmp_path
        assert not target.exists()
        with wave.open(str(source), "rb") as clip:
            seen.append(clip.readframes(clip.getnframes()))
        real_replace(source, target)

    monkeypatch.setattr(reply_cache.os, "replace", replace)
    voice = Voice()
    voice.cache_dir = tmp_path
    await voice.speak("Done.")
    assert seen == [b"abcd"]
    assert [path.suffix for path in tmp_path.iterdir()] == [".wav"]


async def test_a_failed_write_leaves_no_clip_and_no_temporary_file(tmp_path, monkeypatch):
    def refuse(source, target):
        raise PermissionError("in use")

    monkeypatch.setattr(reply_cache.os, "replace", refuse)
    voice = Voice()
    voice.cache_dir = tmp_path
    frames = await voice.speak("Done.")
    assert b"".join(f.audio for f in frames) == b"abcd"
    assert not list(tmp_path.iterdir())


def test_concurrent_writes_and_reads_never_see_half_a_clip(tmp_path):
    key = ("Done.",)
    first, second, reader = Voice(), Voice(), Voice()
    for voice in (first, second, reader):
        voice.cache_dir = tmp_path
    chunks = [(b"\x02\x00" * 4000, 24000, 1)]
    seen, problems = [], []

    def write(voice):
        for _ in range(40):
            voice._save(key, chunks)

    def read():
        for _ in range(200):
            loaded = reader._load(key)
            if loaded is not None:
                seen.append(loaded)
                if loaded != chunks:
                    problems.append(len(loaded[0][0]))

    threads = [threading.Thread(target=write, args=(first,)),
               threading.Thread(target=write, args=(second,)), threading.Thread(target=read)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not problems
    assert reader._load(key) == chunks
    assert [path.suffix for path in tmp_path.iterdir()] == [".wav"]


async def test_same_text_under_two_voices_and_two_engines_is_kept_apart(tmp_path):
    voice = Voice()
    voice.cache_dir = tmp_path
    await voice.speak("Done.")
    voice._settings.voice = "second"
    await voice.speak("Done.")
    int8, full = Voice(), Voice()
    int8.voice_engine, full.voice_engine = "kokoro", "natural"
    for engine in (int8, full):
        engine.cache_dir = tmp_path
        await engine.speak("Done.")
        assert engine.calls == 1
    assert len([path for path in tmp_path.iterdir() if path.suffix == ".wav"]) == 4


async def test_a_clip_from_an_older_cache_format_is_not_reused(tmp_path, monkeypatch):
    first = Voice()
    first.cache_dir = tmp_path
    await first.speak("Done.")
    monkeypatch.setattr(reply_cache, "FORMAT_VERSION", reply_cache.FORMAT_VERSION + 1)
    again = Voice()
    again.cache_dir = tmp_path
    await again.speak("Done.")
    assert again.calls == 1


def fill(folder, count, size, start=1_000_000):
    paths = []
    for i in range(count):
        path = folder / f"{i:020x}.wav"
        write_wav(path, b"\x00" * size)
        reply_cache.os.utime(path, (start + i, start + i))
        paths.append(path)
    return paths


async def test_the_disk_budget_prunes_only_the_oldest_cache_clips(tmp_path, monkeypatch):
    monkeypatch.setattr(reply_cache, "DISK_BUDGET_BYTES", 40_000)
    monkeypatch.setattr(reply_cache, "DISK_KEEP_BYTES", 30_000)
    old = fill(tmp_path, 10, 4_000)
    unrelated = [tmp_path / "notes.txt", tmp_path / "123.wav", tmp_path / "keep" / "a.wav"]
    for path in unrelated:
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"\x00" * 9_000)
    voice = Voice()
    voice.cache_dir = tmp_path
    await voice.speak("Done.")
    clips = [p for p in tmp_path.iterdir() if p.suffix == ".wav" and len(p.stem) == 20]
    assert sum(p.stat().st_size for p in clips) <= 30_000
    assert all(path.exists() for path in unrelated)
    assert not old[0].exists() and old[-1].exists()
    assert len([p for p in clips if p not in old]) == 1


async def test_a_clip_used_from_disk_is_kept_when_the_budget_prunes(tmp_path, monkeypatch):
    monkeypatch.setattr(reply_cache, "DISK_BUDGET_BYTES", 40_000)
    monkeypatch.setattr(reply_cache, "DISK_KEEP_BYTES", 30_000)
    first = Voice()
    first.cache_dir = tmp_path
    await first.speak("Done.")
    used = saved_clip(tmp_path)
    reply_cache.os.utime(used, (1, 1))
    fill(tmp_path, 10, 4_000)
    again = Voice()
    again.cache_dir = tmp_path
    await again.speak("Done.")
    assert again.calls == 0
    await again.speak("Okay.")
    assert used.exists()


async def test_the_folder_is_not_scanned_for_every_phrase(tmp_path, monkeypatch):
    scans = []
    real_scandir = reply_cache.os.scandir
    monkeypatch.setattr(reply_cache.os, "scandir",
                        lambda path: scans.append(path) or real_scandir(path))
    voice = Voice()
    voice.cache_dir = tmp_path
    for _ in range(10):
        await voice.speak("Done.")
    for i in range(5):
        await voice.speak(f"Volume {i}.")
    assert len(scans) <= 1


PLUGIN = """
from core.plugin import BasePlugin, Intent

class Switch(BasePlugin):
    runs = 0

    def intents(self):
        return [Intent(patterns=["lights on"], handler=self.lights)]

    async def lights(self, match):
        Switch.runs += 1
        return "Done."
"""


async def test_a_cached_reply_never_stands_in_for_running_the_command(tmp_path):
    from brain.confirm import ConfirmGate
    from brain.router import Router
    from core.db import connect
    from core.plugin_manager import PluginManager
    from core.settings import Settings

    folder = tmp_path / "plugins" / "switch"
    folder.mkdir(parents=True)
    (folder / "plugin.json").write_text(json.dumps(
        {"name": "switch", "version": "1", "description": "test", "class": "Switch"}))
    (folder / "plugin.py").write_text(textwrap.dedent(PLUGIN))
    db = connect(tmp_path / "jarvis.db")
    manager = PluginManager(Settings(db), db, plugins_dir=tmp_path / "plugins",
                            data_dir=tmp_path / "data")
    await manager.load_all()
    router, voice = Router(manager, ConfirmGate()), Voice()
    for _ in range(3):
        answer = await router.answer("lights on")
        await voice.speak(answer.text)
    assert type(manager.plugins["switch"].plugin).runs == 3
    assert voice.calls == 1
    await manager.teardown_all()
    db.close()


async def test_a_leftover_temporary_clip_is_pruned_first_and_foreign_temp_files_stay(
        tmp_path, monkeypatch):
    monkeypatch.setattr(reply_cache, "DISK_BUDGET_BYTES", 10_000)
    monkeypatch.setattr(reply_cache, "DISK_KEEP_BYTES", 8_000)
    leftover = tmp_path / ("0" * 20 + ".wav.abc123.tmp")
    leftover.write_bytes(b"\x00" * 10_000)
    reply_cache.os.utime(leftover, (1, 1))
    foreign = tmp_path / "download.tmp"
    foreign.write_bytes(b"\x00" * 9_000)
    voice = Voice()
    voice.cache_dir = tmp_path
    await voice.speak("Done.")
    assert not leftover.exists() and foreign.exists()
    assert saved_clip(tmp_path).exists()


async def test_cancelling_a_disk_replay_keeps_the_clip_and_the_bound(tmp_path):
    first = Voice()
    first.cache_dir = tmp_path
    await first.speak("Done.")
    again = Voice()
    again.cache_dir = tmp_path
    stream = again.run_tts("Done.", "cut")
    await anext(stream)
    await stream.aclose()
    assert again.calls == 0 and len(again._replies) == 1
    assert b"".join(f.audio for f in await again.speak("Done.")) == b"abcd"
