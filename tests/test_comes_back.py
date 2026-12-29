"""The part of Jarvis that listens and runs commands lives on one thread. On 2026-12-29 the PC ran out
of memory, Windows' wait for the next event failed with a MemoryError, that thread ended quietly, and
Jarvis looked fine while it heard nothing for four hours. Now it goes on (core/loops.py run_loop)."""
import asyncio
import threading
import time

import pytest

import plugins.media.plugin as media
from core import loops
from tests.test_engine import engine  # noqa: F401 - the fixture
from tests.test_whole_engine import ask_aloud, whole_engine  # noqa: F401 - the fixture


def break_down(loop, times: int = 1, error: BaseException | None = None):
    """The next `times` waits for an event fail, like on a PC without memory."""
    real, left = loop._selector.select, [times]

    def no_memory(timeout=None):
        left[0] -= 1
        if not left[0]:
            loop._selector.select = real
        raise error or MemoryError()

    loop._selector.select = no_memory
    loop.call_soon_threadsafe(lambda: None)  # it was waiting: let it come round to the next wait


def wait_for(what, secs: float = 10):
    until = time.monotonic() + secs
    while not what() and time.monotonic() < until:
        time.sleep(0.02)
    return what()


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(loops, "LOOP_WAITS", (0.05, 0.1))


@pytest.fixture
def thread(quick):
    """A loop on a thread of its own, and how often it broke."""
    loop, broke = asyncio.new_event_loop(), []
    runner = threading.Thread(target=loops.run_loop, args=(loop, "test", lambda: broke.append(1)), daemon=True)
    runner.start()
    loop.broke = broke
    yield loop
    loop.call_soon_threadsafe(loop.stop)
    runner.join(5)
    assert not runner.is_alive(), "stop still ends it"
    loop.close()


def ask(loop, coroutine, secs: float = 5):
    return asyncio.run_coroutine_threadsafe(coroutine, loop).result(timeout=secs)


@pytest.mark.parametrize("error", [MemoryError(), OSError(1450, "no system resources"), SystemExit(1)])
def test_the_loop_goes_on_after_an_error_with_everything_that_waited_on_it(thread, error):
    began = asyncio.run_coroutine_threadsafe(asyncio.sleep(0.4, "still there"), thread)
    time.sleep(0.05)
    break_down(thread, error=error)
    assert began.result(timeout=5) == "still there"
    assert ask(thread, asyncio.sleep(0, "answers")) == "answers"
    assert thread.broke == [1]


def test_it_goes_on_after_many_errors_in_a_row_too(thread):
    break_down(thread, times=5)
    assert ask(thread, asyncio.sleep(0, "answers")) == "answers"
    assert len(thread.broke) == 5


def test_writing_the_error_down_may_fail_too(thread, monkeypatch):
    """Without memory even the log line can fail; that must not end the thread after all."""
    real, tries = loops.logger.opt, []

    def no_memory(*args, **kwargs):
        tries.append(1)
        if len(tries) == 1:
            raise MemoryError
        return real(*args, **kwargs)

    monkeypatch.setattr(loops.logger, "opt", no_memory)
    break_down(thread)
    assert ask(thread, asyncio.sleep(0, "answers")) == "answers"
    assert len(tries) == 2


def test_the_voice_part_starts_again_and_the_window_says_so_at_once(engine, quick, monkeypatch):  # noqa: F811
    started = []

    async def start(settings, api_key):
        started.append(settings)

    monkeypatch.setattr(engine, "_start", start)
    monkeypatch.setattr("voice.engine.RESTART_DELAY_SECS", 0.05)
    engine.run(engine._restart({"stt": "parakeet"}, "key"))
    engine.events.clear()
    break_down(engine.loop, times=3)
    assert wait_for(lambda: len(started) == 2), "started again with the same settings"
    assert wait_for(lambda: engine.events[-1:] == [{"type": "status", "value": "idle"}])
    assert engine.events[0] == {"type": "status", "value": "loading"}, "never 'Ready' while it can't hear"
    engine.run(asyncio.sleep(0.3))
    assert len(started) == 2 and not engine.coming_back, "once, also when it broke three times in a row"
    break_down(engine.loop)
    assert wait_for(lambda: len(started) == 3), "and again the next time"


def test_nothing_starts_again_after_jarvis_was_stopped(engine, quick, monkeypatch):  # noqa: F811
    monkeypatch.setattr("voice.engine.RESTART_DELAY_SECS", 0.05)
    break_down(engine.loop)
    engine.run(asyncio.sleep(0.3))
    assert engine.events == []


def test_a_question_is_answered_after_the_memory_ran_out(whole_engine, quick, monkeypatch):  # noqa: F811
    """The real engine: the same crash as that evening, and then somebody talks to Jarvis."""
    voice = whole_engine.engine
    before = whole_engine.microphone
    whole_engine.events.clear()
    break_down(voice.loop)
    assert wait_for(lambda: {"type": "status", "value": "idle"} in whole_engine.events), "it is back"
    assert whole_engine.microphone is not before, "with a new microphone stream"
    assert "It's" in ask_aloud(whole_engine)


def test_the_music_controls_go_on_too(quick):
    loop = asyncio.new_event_loop()
    runner = threading.Thread(target=media.run_media_loop, args=(loop,), daemon=True)
    runner.start()
    assert ask(loop, asyncio.sleep(0, True))
    break_down(loop)
    assert ask(loop, asyncio.sleep(0, "answers")) == "answers"
    loop.call_soon_threadsafe(loop.stop)
    runner.join(5)
    loop.close()
