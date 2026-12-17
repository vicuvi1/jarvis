"""Other AI providers: saving one, letting it answer, and what it costs."""
import asyncio
import json
import sqlite3

import keyring
import pytest
from aiohttp import web
from pipecat.frames.frames import LLMContextFrame, LLMFullResponseEndFrame, LLMTextFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineWorker
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.workers.runner import WorkerRunner

from brain.pipeline import build_brain
from core import providers
from core.db import connect
from core.settings import Settings
from core.usage import log_usage, spend_report
from tests.conftest import MemoryKeyring
from tests.test_brain import manager  # noqa: F401
from voice.engine import EventTap

FORM = {"name": "Groq", "base_url": "https://api.groq.com/openai/v1/", "model": "some-model",
        "key": "gsk-secret", "price_in": "0.5", "price_out": "2"}


@pytest.fixture
def settings(tmp_path):
    before = keyring.get_keyring()
    keyring.set_keyring(MemoryKeyring())
    db = connect(tmp_path / "settings.db")
    yield Settings(db)
    db.close()
    keyring.set_keyring(before)


def test_the_key_goes_to_the_keyring_and_not_into_the_settings(settings):
    provider = providers.add(settings, FORM)
    assert provider["base_url"] == "https://api.groq.com/openai/v1"
    assert "gsk-secret" not in json.dumps(settings.all())
    assert providers.api_key(provider) == "gsk-secret"
    assert providers.chosen(settings.all()) is None

    settings.set("brain", provider["id"])
    assert providers.chosen(settings.all())["name"] == "Groq"
    providers.remove(settings, provider["id"])
    assert settings.get("brain") == "claude" and settings.get("providers") == []
    assert providers.api_key(provider) == "no-key"


@pytest.mark.parametrize("change, message", [
    ({"model": " "}, "name and a model"),
    ({"base_url": "http://api.groq.com/v1"}, "https://"),
    ({"base_url": "groq"}, "https://"),
    ({"price_in": "cheap"}, "must be numbers"),
    ({"price_in": "nan"}, "must be numbers"),
    ({"price_out": ""}, "both prices"),
    ({"name": "Claude"}, "another name"),
])
def test_a_wrong_form_is_explained(settings, change, message):
    with pytest.raises(ValueError, match=message):
        providers.add(settings, FORM | change)
    assert settings.get("providers") == []


def test_a_model_on_this_pc_needs_no_https_key_or_price(settings):
    provider = providers.add(settings, {"name": "Ollama", "model": "x",
                                        "base_url": "http://localhost:11434/v1"})
    assert providers.dollars(provider, 1000, 1000) is None


def test_spending_per_source_model_and_day(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    log_usage(db, "voice", "claude-haiku-5-5", 1_000_000, 0)
    log_usage(db, "voice", "big", 100, 50, provider="Groq", dollars=0.25)
    log_usage(db, "tasks", "local", 10, 5, provider="Ollama")
    report = spend_report(db, 0)
    assert report["total"]["dollars"] == pytest.approx(0.35)
    assert report["total"]["calls"] == 3 and report["total"]["unpriced"] == 1
    assert [group["name"] for group in report["by_source"]] == ["questions", "background tasks"]
    assert [group["name"] for group in report["by_model"]] == [
        "Groq · big", "Claude · claude-haiku-5-5", "Ollama · local"]
    assert len(report["by_day"]) == 1 and len(report["recent"]) == 3
    assert spend_report(db, 9e12)["total"] is None
    db.close()


def test_an_old_database_gets_the_new_usage_columns(tmp_path):
    old = sqlite3.connect(tmp_path / "jarvis.db")
    old.execute("CREATE TABLE usage (id INTEGER PRIMARY KEY, ts REAL, source TEXT, model TEXT, "
                "tokens_in INTEGER, tokens_out INTEGER, cache_read INTEGER, cache_write INTEGER)")
    old.execute("INSERT INTO usage VALUES (1, 5, 'voice', 'claude-haiku-5-5', 1000000, 0, 0, 0)")
    old.commit()
    old.close()
    for _ in range(2):
        db = connect(tmp_path / "jarvis.db")
        assert spend_report(db, 0)["total"]["dollars"] == pytest.approx(0.10)
        db.close()


async def test_the_chosen_provider_answers_and_its_cost_is_logged(manager, settings):  # noqa: F811
    """The real Pipecat service against a small server that speaks the OpenAI protocol."""
    requests = []

    async def answer(request):
        requests.append((request.headers["Authorization"], await request.json()))
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await response.prepare(request)
        base = {"id": "1", "object": "chat.completion.chunk", "created": 1, "model": "some-model"}
        chunks = [
            base | {"choices": [{"index": 0, "delta": {"role": "assistant", "content": "Hello."}}]},
            base | {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
            base | {"choices": [], "usage": {"prompt_tokens": 1000, "completion_tokens": 100,
                                             "total_tokens": 1100,
                                             "prompt_tokens_details": {"cached_tokens": 400}}},
        ]
        for chunk in chunks:
            await response.write(f"data: {json.dumps(chunk)}\n\n".encode())
        await response.write(b"data: [DONE]\n\n")
        return response

    app = web.Application()
    app.router.add_post("/v1/chat/completions", answer)
    server = web.AppRunner(app)
    await server.setup()
    site = web.TCPSite(server, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    provider = providers.add(settings, FORM | {"base_url": f"http://127.0.0.1:{port}/v1"})
    brain = build_brain(manager, "claude-key", lambda text: None, provider=provider)
    said, finished = [], asyncio.Event()

    def on_frame(frame):
        if isinstance(frame, LLMTextFrame):
            said.append(frame.text)
        else:
            finished.set()

    worker = PipelineWorker(Pipeline([brain.llm, EventTap((LLMTextFrame, LLMFullResponseEndFrame),
                                                          on_frame)]), cancel_on_idle_timeout=False)
    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    running = asyncio.create_task(runner.run())
    try:
        await worker.queue_frame(LLMContextFrame(LLMContext([{"role": "user", "content": "Hi"}])))
        await asyncio.wait_for(finished.wait(), 20)
    finally:
        await runner.cancel()
        await running
        await server.cleanup()

    assert "".join(said) == "Hello."
    authorization, body = requests[0]
    assert authorization == "Bearer gsk-secret" and body["model"] == "some-model"
    assert "You are Jarvis" in body["messages"][0]["content"]
    call = spend_report(manager.db, 0)["recent"][0]
    assert (call["provider"], call["tokens_in"], call["tokens_out"]) == ("Groq", 1000, 100)
    assert call["dollars"] == pytest.approx((1000 * 0.5 + 100 * 2) / 1_000_000)
