"""No internet: a question for Claude gets a spoken "I'm offline", instant commands still work."""
import asyncio
from types import SimpleNamespace

import anthropic
import httpx2
from pipecat.frames.frames import ErrorFrame
from pipecat.processors.frame_processor import FrameProcessor

import voice.engine as engine_module
from tests.test_brain import manager  # noqa: F401
from tests.test_engine import engine  # noqa: F401
from tests.test_interrupt import Talk
from voice.engine import CLAUDE_UNREACHABLE, OFFLINE


def no_connection() -> anthropic.APIConnectionError:
    return anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com"))


class Front(FrameProcessor):
    """First in the pipeline, where the engine's error tap sits: remembers the errors."""

    def __init__(self):
        super().__init__()
        self.errors = []

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, ErrorFrame):
            self.errors.append(frame)
        await self.push_frame(frame, direction)


def speaking_engine(engine, monkeypatch):  # noqa: F811
    """The engine with a brain to blame; returns the list of what it says on its own."""
    spoken = []

    async def announce(text):
        spoken.append(text)

    monkeypatch.setattr(engine, "_announce", announce)
    engine.brain = SimpleNamespace(llm=object())
    return spoken


def report(engine, *errors):  # noqa: F811
    async def errors_arrive():
        for error in errors:
            engine._on_error(error)
        await asyncio.sleep(0)

    engine.run(errors_arrive())


def test_no_connection_is_said_as_offline(engine, monkeypatch):  # noqa: F811
    spoken = speaking_engine(engine, monkeypatch)
    report(engine, ErrorFrame("Unknown error occurred: Connection error.",
                              exception=no_connection(), processor=engine.brain.llm))
    assert spoken == [OFFLINE]
    assert engine.events == [{"type": "error", "message": OFFLINE, "reason": "offline", "turn": True},
                             {"type": "status", "value": "idle"}]


def test_offline_is_said_after_every_question_that_needed_claude(engine, monkeypatch):  # noqa: F811
    spoken = speaking_engine(engine, monkeypatch)
    error = ErrorFrame("Connection error.", exception=no_connection(),
                       processor=engine.brain.llm)
    report(engine, error, error)
    assert spoken == [OFFLINE, OFFLINE]


def test_a_server_error_is_not_offline_but_a_timeout_is(engine, monkeypatch):  # noqa: F811
    spoken = speaking_engine(engine, monkeypatch)
    request = httpx2.Request("POST", "https://api.anthropic.com")
    report(engine,
           ErrorFrame("500", processor=engine.brain.llm,
                      category=engine_module.ErrorCategory.SERVER),
           ErrorFrame("timed out", exception=anthropic.APITimeoutError(request=request),
                      processor=engine.brain.llm))
    assert spoken == [CLAUDE_UNREACHABLE, OFFLINE]


class NoInternet:
    """Stands in for the Anthropic client while the connection is down."""

    def __init__(self):
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    async def create(self, **request):
        raise no_connection()


async def test_offline_claude_fails_clearly_and_instant_commands_still_work(
        manager, engine, monkeypatch):  # noqa: F811
    spoken = speaking_engine(engine, monkeypatch)
    said = []
    async with Talk(manager, Front(), [["Blue light scatters most."]]) as talk:
        online = talk.brain.llm._client
        talk.brain.llm._client = NoInternet()
        talk.brain.router.on_say = said.append
        engine.brain = talk.brain

        await talk.ask("Why is the sky blue?")
        await talk.until(lambda: talk.gate.errors)
        report(engine, *talk.gate.errors)
        assert spoken == [OFFLINE]

        await talk.ask("lights on")
        await talk.until(lambda: said)
        assert said == ["Lights are on."]

        talk.brain.llm._client = online
        await talk.ask("Why is the sky blue?")
        await talk.until(lambda: talk.seen.text == "Blue light scatters most.")
        assert len(talk.gate.errors) == 1
