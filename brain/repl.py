"""Chat with Jarvis by typing: the same brain as the voice app, without audio.

    .venv\\Scripts\\python -m brain.repl

Plugin intents answer instantly ("[instant]"); everything else goes to Claude Haiku, which
can call plugin tools. Empty line to quit.
"""
import asyncio
import time

from pipecat.frames.frames import (
    LLMFullResponseEndFrame,
    LLMTextFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    TranscriptionFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineWorker
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.workers.runner import WorkerRunner

from brain.mcp_servers import McpManager
from brain.pipeline import build_brain
from core.db import connect
from core.log import setup_logging
from core.plugin_manager import PluginManager
from core.settings import Settings, env_var

REPLY_TIMEOUT_SECS = 30


class TextInput(FrameProcessor):
    """Start of the pipeline: pushes typed text as if it were one spoken, finished turn."""

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)

    async def send(self, text: str):
        await self.push_frame(ProposedUserStartedSpeakingFrame())
        await self.push_frame(
            TranscriptionFrame(text=text, user_id="", timestamp=str(time.time()), finalized=True)
        )
        await self.push_frame(ProposedUserStoppedSpeakingFrame())


class ReplyPrinter(FrameProcessor):
    """Prints Claude's streamed reply and sets `done` when a reply is complete."""

    def __init__(self):
        super().__init__()
        self.done = asyncio.Event()
        self.printing = False

    def say(self, text: str):
        print(f"Jarvis [instant]: {text}")
        self.done.set()

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, LLMTextFrame):
            if not self.printing:
                print("Jarvis: ", end="")
                self.printing = True
            print(frame.text, end="", flush=True)
        elif isinstance(frame, LLMFullResponseEndFrame) and self.printing:
            print()
            self.printing = False
            self.done.set()
        await self.push_frame(frame, direction)


async def chat(
    manager: PluginManager, api_key: str, lines=None, language: str = "en", mcp=None
):
    """Run the REPL. lines: optional list of inputs instead of the keyboard (for tests)."""
    printer = ReplyPrinter()
    text_input = TextInput()
    brain = build_brain(manager, api_key, printer.say, language, mcp)
    pipeline = Pipeline([
        text_input,
        brain.router,
        brain.user_aggregator,
        brain.llm,
        printer,
        brain.assistant_aggregator,
    ])
    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(PipelineWorker(pipeline, cancel_on_idle_timeout=False))
    run_task = asyncio.create_task(runner.run())
    await asyncio.sleep(0.5)
    inputs = iter(lines) if lines is not None else None
    while True:
        line = next(inputs, "") if inputs else await asyncio.to_thread(input, "You: ")
        if not line.strip():
            break
        if inputs:
            print(f"You: {line}")
        printer.done.clear()
        await text_input.send(line.strip())
        try:
            await asyncio.wait_for(printer.done.wait(), REPLY_TIMEOUT_SECS)
        except TimeoutError:
            print("(no reply)")
        await asyncio.sleep(0.3)
    await runner.cancel()
    await run_task


async def main():
    setup_logging()
    api_key = env_var("ANTHROPIC_API_KEY")
    if not api_key:
        print('ANTHROPIC_API_KEY is not set. Run: setx ANTHROPIC_API_KEY "sk-ant-..."')
        return
    db = connect()
    manager = PluginManager(Settings(db), db)
    await manager.load_all()
    mcp = McpManager(Settings(db), db)
    await mcp.start_all()
    loaded = [name for name, info in manager.plugins.items() if info.status == "loaded"]
    servers = [f"{name} ({state.status})" for name, state in mcp.servers.items()
               if mcp.is_enabled(name)]
    print(f"Plugins: {', '.join(loaded) or 'none'}. MCP servers: {', '.join(servers) or 'none'}.")
    print("Type a message, empty line to quit.")
    await chat(manager, api_key, language=Settings(db).get("language"), mcp=mcp)
    await manager.teardown_all()
    await mcp.stop_all()


if __name__ == "__main__":
    asyncio.run(main())
