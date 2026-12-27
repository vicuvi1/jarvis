"""Roadmap phase 3, slice 2: core/llm.py with stand-in clients (no network)."""
from types import SimpleNamespace

import anthropic
import httpx
import pytest

from core import llm, providers
from core.usage import calls_since
from tests.test_first_plugins import claude_says, jarvis, tasks_with, text  # noqa: F401


def claude_client(response=None, error=None):
    sent = []

    async def create(**request):
        sent.append(request)
        if error:
            raise error
        return response

    messages = SimpleNamespace(create=create)
    return SimpleNamespace(messages=messages, beta=SimpleNamespace(messages=messages)), sent


def claude_reply(*blocks, stop="end_turn"):
    usage = SimpleNamespace(input_tokens=1000, output_tokens=500, cache_read_input_tokens=2000,
                            cache_creation_input_tokens=None)
    return SimpleNamespace(content=list(blocks), stop_reason=stop, model="claude-opus-5-6",
                           usage=usage)


def openai_client(message, finish="stop", usage=(120, 30)):
    sent = []

    async def create(**request):
        sent.append(request)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message, finish_reason=finish)],
            usage=SimpleNamespace(prompt_tokens=usage[0], completion_tokens=usage[1],
                                  prompt_tokens_details=None))

    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))), sent


PROVIDER = {"id": "p1", "name": "Groq", "base_url": "https://api.groq.com/openai/v1",
            "model": "llama-3.3", "price_in": 1.0, "price_out": 2.0}


async def test_claude_call_logs_its_usage_and_keeps_claudes_features():
    client, sent = claude_client(claude_reply(SimpleNamespace(type="text", text="Hello.")))
    logged = []
    reply = await llm.complete([{"role": "user", "content": "Hi"}], system="Be brief.",
                               model="claude-opus-5-6", max_tokens=100, effort="medium",
                               fallbacks=True, cache=True, client=client,
                               log_usage=lambda *args, **kw: logged.append((args, kw)))
    assert reply.text == "Hello." and reply.stop_reason == "end_turn"
    assert sent[0]["betas"] == [llm.FALLBACK_BETA, llm.BINDING_BETA]
    assert sent[0]["fallbacks"] == "default" and sent[0]["thinking"] == llm.ADAPTIVE
    assert sent[0]["output_config"] == {"effort": "medium"}
    assert sent[0]["cache_control"] == {"type": "ephemeral"}
    assert logged == [(("claude-opus-5-6", 1000, 500, 2000, 0), {})]
    assert reply.dollars == pytest.approx((1000 * 4 + 500 * 20 + 2000 * 0.2) / 1e6)


async def test_a_plain_claude_call_uses_the_normal_endpoint():
    client, sent = claude_client(claude_reply(SimpleNamespace(type="text", text="Ok")))
    await llm.complete([], system="", model="claude-haiku-5-5", max_tokens=10, client=client,
                       thinking={"type": "disabled"})
    assert "betas" not in sent[0] and sent[0]["thinking"] == {"type": "disabled"}


async def test_errors_become_one_kind():
    request = httpx.Request("POST", "https://api.anthropic.com")
    offline, _ = claude_client(error=anthropic.APIConnectionError(request=request))
    with pytest.raises(llm.LLMError) as caught:
        await llm.complete([], system="", model="m", max_tokens=1, client=offline)
    assert caught.value.kind == "offline"
    limited, _ = claude_client(error=anthropic.RateLimitError(
        "slow down", response=httpx.Response(429, request=request), body=None))
    with pytest.raises(llm.LLMError) as caught:
        await llm.complete([], system="", model="m", max_tokens=1, client=limited)
    assert caught.value.kind == "limit"


async def test_a_provider_gets_openai_messages_and_answers_in_claudes_shape():
    call = SimpleNamespace(id="c9", function=SimpleNamespace(name="notes__add", arguments='{"text": "milk"}'))
    client, sent = openai_client(SimpleNamespace(content="Adding it.", tool_calls=[call]),
                                 finish="tool_calls")
    logged = []
    messages = [
        {"role": "user", "content": "Note milk"},
        {"role": "assistant", "content": [SimpleNamespace(type="text", text="Looking."),
                                          SimpleNamespace(type="tool_use", id="c1", name="notes__list",
                                                          input={})]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1",
                                      "content": [{"type": "text", "text": "none"},
                                                  {"type": "image", "source": {}}]},
                                     {"type": "text", "text": "Go on."}]},
    ]
    tools = [{"name": "notes__add", "description": "Add a note.",
              "input_schema": {"type": "object", "properties": {"text": {"type": "string"}}}},
             {"type": "web_search_20250305", "name": "web_search"}]
    reply = await llm.complete(messages, system="Be brief.", model="claude-opus-5-6",
                               max_tokens=100, tools=tools, effort="high", provider=PROVIDER,
                               client=client, log_usage=lambda *a, **kw: logged.append((a, kw)))
    request = sent[0]
    assert request["model"] == "llama-3.3" and "effort" not in str(request)
    assert [m["role"] for m in request["messages"]] == ["system", "user", "assistant", "tool", "user"]
    assert request["messages"][2]["tool_calls"][0]["function"]["name"] == "notes__list"
    assert request["messages"][3] == {"role": "tool", "tool_call_id": "c1",
                                      "content": "none\n[picture left out]"}
    assert [t["function"]["name"] for t in request["tools"]] == ["notes__add"]
    assert reply.stop_reason == "tool_use" and reply.text == "Adding it."
    assert [(c.id, c.name, c.input) for c in reply.tool_calls] == [("c9", "notes__add", {"text": "milk"})]
    assert reply.dollars == pytest.approx((120 * 1 + 30 * 2) / 1e6)
    assert logged == [(("llama-3.3", 120, 30, 0, 0), {"provider": "Groq", "dollars": reply.dollars})]


async def test_a_background_job_can_be_done_by_another_provider(jarvis, monkeypatch):  # noqa: F811
    plugin, claude_sent = tasks_with(jarvis, monkeypatch, [])
    call = SimpleNamespace(id="c1", function=SimpleNamespace(name="clock__now", arguments="{}"))
    answers = [(SimpleNamespace(content=None, tool_calls=[call]), "tool_calls"),
               (SimpleNamespace(content="It is late.", tool_calls=None), "stop")]
    sent = []

    class FakeOpenAI:
        def __init__(self, **options):
            assert options["base_url"] == PROVIDER["base_url"] and options["api_key"] == "k"
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

        async def create(self, **request):
            sent.append(request)
            message, finish = answers.pop(0)
            return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason=finish)],
                                   usage=SimpleNamespace(prompt_tokens=100, completion_tokens=10))

        async def close(self):
            pass

    monkeypatch.setattr(llm.openai, "AsyncOpenAI", FakeOpenAI)
    monkeypatch.setattr(llm.providers, "api_key", lambda provider: "k")
    settings = jarvis.manager.app_settings
    settings.set("providers", [PROVIDER])
    settings.set("jobs_brain", "p1")

    await jarvis.manager.run_tool("tasks__start", {"goal": "What time is it?"})
    await plugin.latest.running
    assert not claude_sent and len(sent) == 2
    assert sent[0]["model"] == "llama-3.3"
    assert "computer" not in str([tool["function"]["name"] for tool in sent[0]["tools"]])
    assert [m["role"] for m in sent[1]["messages"]][-2:] == ["assistant", "tool"]
    assert plugin.latest.progress.status == "done"
    used = calls_since(jarvis.manager.db, 0)
    assert {(call["provider"], call["model"]) for call in used} == {("Groq", "llama-3.3")}


async def test_claude_jobs_still_get_the_screen_tools(jarvis, monkeypatch):  # noqa: F811
    plugin, claude_sent = tasks_with(jarvis, monkeypatch, [claude_says(text("Done."))])
    await jarvis.manager.run_tool("tasks__start", {"goal": "Tidy my desktop"})
    await plugin.latest.running
    assert any(tool.get("type", "").startswith("computer_") for tool in claude_sent[0]["tools"])


def test_removing_a_provider_gives_its_jobs_back_to_claude(jarvis, monkeypatch):  # noqa: F811
    """Round 4/01: only when the owner says so; without their word nothing is removed."""
    settings = jarvis.manager.app_settings
    settings.set("providers", [PROVIDER])
    settings.set("jobs_brain", "p1")
    monkeypatch.setattr(providers.Secrets, "delete", lambda self, name: None)
    with pytest.raises(providers.InUse):
        providers.remove(settings, "p1")
    assert settings.get("jobs_brain") == "p1"
    providers.remove(settings, "p1", {"jobs_brain": "claude"})
    assert settings.get("jobs_brain") == "claude"


def test_a_saved_earlier_model_moves_to_todays_one(tmp_path):
    from core.db import connect, use_current_models

    db = connect(tmp_path / "jarvis.db")
    db.execute("INSERT INTO settings VALUES ('plugin.tasks.model', '\"claude-sonnet-5-5\"')")
    db.execute("INSERT INTO settings VALUES ('plugin.meetings.model', '\"claude-haiku-5-5\"')")
    use_current_models(db)
    assert dict(db.execute("SELECT key, value FROM settings")) == {
        "plugin.tasks.model": '"claude-sonnet-5-6"', "plugin.meetings.model": '"claude-haiku-5-5"'}
