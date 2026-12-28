import asyncio
from types import SimpleNamespace

from core.db import add_history
from core.llm import ADAPTIVE, BINDING_BETA, FALLBACK_BETA
from tests.test_first_plugins import claude_says, jarvis, say, text  # noqa: F401


def opinion_with(jarvis, monkeypatch, replies: list):  # noqa: F811
    """The second_opinion plugin with Claude replaced by scripted replies."""
    plugin = jarvis.manager.plugins["second_opinion"].plugin
    sent = []

    async def create(**request):
        sent.append(request)
        return replies.pop(0)

    async def close():
        pass

    plugin.client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)),
                                    close=close)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    return plugin, sent


async def test_think_harder_sends_the_last_question_and_reads_the_answer(jarvis, monkeypatch):  # noqa: F811
    plugin, sent = opinion_with(jarvis, monkeypatch, [
        claude_says(text("Fixing for five years is the safer choice. I'm fairly sure."))])
    db = jarvis.manager.db
    add_history(db, "user", "I have a 200,000 euro mortgage.")
    add_history(db, "user", "Should I fix the rate for five years?")
    add_history(db, "user", "Get a second opinion on that.")

    assert await say(jarvis, "Get a second opinion on that.") == (
        "Let me get a second opinion. One moment.")
    await plugin.running
    assert jarvis.announced == [("Second opinion: Fixing for five years is the safer choice. "
                                 "I'm fairly sure. That cost about 1 cent.")]
    request = sent[0]
    assert request["model"] == "claude-opus-5-6" and request["fallbacks"] == "default"
    assert request["thinking"] == ADAPTIVE
    assert request["output_config"] == {"effort": "high"}
    assert request["betas"] == [FALLBACK_BETA, BINDING_BETA] and "tools" not in request
    question = request["messages"][0]["content"]
    assert question.endswith("The question: Should I fix the rate for five years?")
    assert "200,000 euro mortgage" in question and "second opinion" not in question

    logged = db.execute("SELECT source, model, tokens_in, tokens_out FROM usage").fetchall()
    assert logged == [("second_opinion", "claude-opus-5-6", 1000, 500)]
    context = (await jarvis.manager.prompt_context())["second_opinion"]
    assert "Should I fix the rate" in context and "safer choice" in context


async def test_a_question_in_the_sentence_a_refusal_and_no_question(jarvis, monkeypatch):  # noqa: F811
    cheap = claude_says(text("Rent."))
    cheap.usage = SimpleNamespace(input_tokens=100, output_tokens=50, cache_read_input_tokens=0,
                                  cache_creation_input_tokens=0)
    plugin, sent = opinion_with(jarvis, monkeypatch, [cheap, claude_says(stop_reason="refusal")])

    assert await say(jarvis, "Get a second opinion") == plugin_module(plugin).NO_QUESTION
    assert await say(jarvis, "Think harder") is None
    thinking, think = asyncio.Event(), plugin.think

    async def slowly(question):
        await thinking.wait()
        await think(question)

    monkeypatch.setattr(plugin, "think", slowly)
    await say(jarvis, "Get a second opinion on whether I should rent or buy")
    assert await say(jarvis, "Ask a smarter model about taxes") == (
        "I'm still thinking about the last one. One moment.")
    thinking.set()
    await plugin.running
    assert sent[0]["messages"][0]["content"] == "whether I should rent or buy"
    assert jarvis.announced == ["Second opinion: Rent."]

    started = await jarvis.manager.run_tool("second_opinion__ask", {"question": "Is it safe?"})
    assert started.content.startswith("Let me get") and not started.is_error
    await plugin.running
    assert jarvis.announced[-1].startswith(
        "Second opinion: The stronger model declined to answer that.")


def plugin_module(plugin):
    import sys

    return sys.modules[type(plugin).__module__]
