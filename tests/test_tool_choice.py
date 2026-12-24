"""The tool-choice test itself (scripts/tool_choice.py), without a real Claude: the sentences are
usable, the scoring is right, and no tool ever runs."""
from types import SimpleNamespace

import pytest

from scripts import tool_choice
from tests.routing_harness import Harness

CORPUS = tool_choice.load_corpus()
FINE = CORPUS["always_fine"]


@pytest.fixture
async def env():
    async with Harness() as running:
        yield running


def item(*expect, **more):
    return {"id": "X1", "area": "a", "text": "Do it", "expect": list(expect), **more}


def call(tool, **args):
    return {"tool": tool, "args": args}


class FakeClaude:
    """Answers every question with the same content blocks and keeps the requests."""

    def __init__(self, *content):
        self.requests = []
        self.messages = SimpleNamespace(create=self.create)
        self.content = content

    async def create(self, **request):
        self.requests.append(request)
        return SimpleNamespace(content=self.content, stop_reason="tool_use",
                               model=request["model"],
                               usage=SimpleNamespace(input_tokens=10, output_tokens=5))


async def test_every_sentence_reaches_claude_and_names_real_tools(env):
    ids = [sentence["id"] for sentence in CORPUS["items"]]
    assert len(set(ids)) == len(ids) >= 100
    _, tools = await tool_choice.voice_request(env.manager)
    schemas = {tool["name"]: tool["input_schema"]["properties"] for tool in tools}
    assert set(FINE) <= set(schemas)
    for sentence in CORPUS["items"]:
        for expected in sentence["expect"]:
            for tool in tool_choice.as_list(expected["tool"]):
                assert set(expected.get("args", {})) <= set(schemas[tool]), sentence["id"]
        assert set(sentence.get("fine", [])) <= set(schemas), sentence["id"]
    caught = [sentence["text"] for sentence in CORPUS["items"]
              if (await env.run(sentence, {}))["route"] != "ai"]
    assert caught == []


async def test_the_request_has_every_plugins_tools_and_is_cached(env):
    system, tools = await tool_choice.voice_request(env.manager)
    names = {tool["name"] for tool in tools}
    assert {"google__gmail_send", "todo__add", "weather__forecast"} <= names
    assert not any(name.startswith("hidden_browser__") for name in names)
    assert system[-1]["cache_control"]["type"] == "ephemeral"
    assert "plugin_data" in system[-1]["text"]


async def test_asking_only_reads_the_choice_and_runs_nothing(env, monkeypatch):
    ran = []
    for _, tool in env.manager.tools().values():
        monkeypatch.setattr(tool, "handler", lambda args: ran.append(args))
    system, tools = await tool_choice.voice_request(env.manager)
    claude = FakeClaude(SimpleNamespace(type="tool_use", id="1", name="google__gmail_send",
                                        input={"to": "ana@example.com", "body": "10 minutes"}))
    sentence = next(one for one in CORPUS["items"] if one["id"] == "EML4")
    results = await tool_choice.ask_all(claude, "claude-haiku-5-5", system, tools,
                                        [sentence, sentence], CORPUS)
    assert [result["verdict"] for result in results] == ["right", "right"]
    assert ran == []
    request = claude.requests[0]
    assert request["thinking"] == {"type": "disabled"} and request["tools"] == tools
    assert request["messages"][0]["content"].endswith("[Now: Wednesday 14 January 2026, 10:30]")


def test_the_verdicts():
    dentist = item(call("timers__set_reminder", when="T15:00", text="dentist"))
    asked = call("timers__set_reminder", when="2026-01-16T15:00", text="Call the Dentist")

    def verdict(sentence, *calls):
        return tool_choice.judge(sentence, list(calls), FINE)[0]

    assert verdict(dentist, asked) == "right"
    assert verdict(dentist, asked, call("memory__remember", fact="x")) == "right"
    assert verdict(dentist, asked, call("todo__add", task="x")) == "extra call"
    assert verdict(dentist, call("todo__add", task="dentist")) == "wrong tool"
    assert verdict(dentist) == "no tool"
    assert verdict(dentist, call("timers__set_reminder", text="dentist")) == "wrong details"
    assert verdict(item()) == "right"
    assert verdict(item(), call("web__search", query="x")) == "extra call"
    assert verdict(item(fine=["web__search"]), call("web__search", query="x")) == "right"


def test_two_expected_calls_need_two_calls():
    both = item(call("tasks__start", goal="hotel"), call("tasks__start", goal="flight"))
    hotel, flight = call("tasks__start", goal="A hotel"), call("tasks__start", goal="Flights")
    assert tool_choice.judge(both, [flight, hotel], FINE)[0] == "right"
    assert tool_choice.judge(both, [hotel], FINE)[0] == "no tool"


def test_how_arguments_are_compared():
    assert tool_choice.fits(70, 70) and not tool_choice.fits(70, 7)
    assert tool_choice.fits(["ten", "10"], "I'm 10 minutes late")
    assert tool_choice.fits("fri", ["Friday"])
    assert tool_choice.fits(True, True) and not tool_choice.fits(True, False)


def test_the_report_and_the_comparison():
    sentences = [item(call("todo__add")) | {"id": "A"}, item() | {"id": "B"}]
    good = {"verdict": "right", "why": "", "said": ""}
    bad = {"verdict": "no tool", "why": "expected todo__add, got none", "said": "Sure, added."}
    old = [{"id": "A", **good}, {"id": "B", **bad}]
    new = [{"id": "A", **bad}, {"id": "B", **good}]
    text = tool_choice.report(sentences, new)
    assert "1 of 2 right" in text and "Sure, added." in text
    changed = tool_choice.changes(sentences, old, new)
    assert "worse   A" in changed and "better  B" in changed
    assert "nothing" in tool_choice.changes(sentences, old, old)
