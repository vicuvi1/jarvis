"""The page for a voice part that stopped, and a start where nothing waits for what isn't needed yet."""
import asyncio
import time
from types import SimpleNamespace

from tests.test_engine import engine  # noqa: F401
from ui import broken
from voice import engine as engine_module

LOG = """2027-01-05 09:00:00.100 | INFO     | ui.app:run:1 - Hello
2027-01-05 09:00:01.100 | ERROR    | voice.engine:_restart:1 - Voice engine failed to start
Traceback (most recent call last):
  File "C:\\Users\\Alex\\AppData\\Local\\Programs\\Jarvis\\voice\\engine.py", line 5, in _start
OSError: [Errno -9999] Unanticipated host error, key sk-ant-REDACTED, alex@example.com
2027-01-05 09:00:02.100 | INFO     | ui.app:run:1 - Something the user should not find in it
"""


def test_plain_words_for_what_happened():
    assert "microphone or the speakers" in broken.what_happened("OSError: [Errno -9999] Unanticipated host error")
    assert "disk is full" in broken.what_happened("OSError: [Errno 28] No space left on device")
    assert "couldn't be downloaded" in broken.what_happened("ConnectError: getaddrinfo failed")
    assert "Install again" in broken.what_happened("ImportError: DLL load failed while importing onnxruntime")
    assert broken.what_happened("KeyError: 'x'") == broken.UNKNOWN


def test_the_report_has_the_error_and_nothing_private(tmp_path):
    (tmp_path / "jarvis.log").write_text(LOG, encoding="utf-8")
    text = broken.report("OSError: host error", {"stt": "parakeet"}, [("lights", "failed", "no address"), ("web", "loaded", None)],
                         tmp_path / "jarvis.log")
    assert "Unanticipated host error" in text and "stt = parakeet" in text and "- lights: no address" in text
    for private in ("Alex", "alex@example.com", "sk-ant", "should not find"):
        assert private not in text


def test_slow_servers_join_after_the_microphone_is_ready(engine, monkeypatch):  # noqa: F811
    joined, started = [], []

    async def load_all():
        pass

    async def start_all():
        started.append("servers")
        await asyncio.sleep(0.2)

    monkeypatch.setattr(engine_module, "load_ears", lambda parakeet: time.sleep(0.02))
    monkeypatch.setattr(engine_module, "input_devices", list)
    monkeypatch.setattr(engine_module, "RETRY_AFTER_FAILURE_SECS", 60)
    monkeypatch.setattr(engine_module, "add_mcp_tools", lambda *args: joined.append("tools"))
    engine.manager.load_all = load_all
    engine.mcp = SimpleNamespace(start_all=start_all, tools=lambda: {"browser__open": 1})
    began = time.perf_counter()
    engine.run(engine._restart({}, "key"))
    assert time.perf_counter() - began < 0.15 and not joined
    engine.brain = SimpleNamespace(router=SimpleNamespace(confirm=SimpleNamespace(detach=lambda: None)))
    time.sleep(0.3)
    assert started == ["servers"] and joined == ["tools"]


def test_new_tools_reach_the_conversation_that_is_open():
    from brain import pipeline

    seen = {}
    context = SimpleNamespace(set_tools=lambda tools: seen.update(tools=tools))
    llm = SimpleNamespace(register_function=lambda name, handler: seen.setdefault("names", []).append(name))
    brain = SimpleNamespace(llm=llm, router=SimpleNamespace(confirm=None), user_aggregator=SimpleNamespace(context=context))
    tool = SimpleNamespace(name="open", description="Opens a page", input_schema={}, risk="safe")
    source = SimpleNamespace(tools=lambda: {"browser__open": (SimpleNamespace(server=None), tool)})
    empty = SimpleNamespace(tools=dict)
    pipeline.add_mcp_tools(brain, empty, source, print)
    assert seen["names"] == ["browser__open"] and [one.name for one in seen["tools"].standard_tools] == ["browser__open"]
