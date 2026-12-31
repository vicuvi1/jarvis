"""A protocol that switches a plug on, off and on again (a router that hangs) did the last step only on
paper: the action journal took it for the first one and the run still said "done"."""
from core.plugin import Tool, ToolResult
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_protocols import pc, settle  # noqa: F401
from tests.test_smart_protocols import run_body


async def test_two_steps_that_do_the_same_both_run(pc, monkeypatch):  # noqa: F811
    did = []

    async def switch(args):
        did.append(args["on"])
        return ToolResult("Done.")

    plug = Tool(name="switch", description="", input_schema={}, handler=switch, risk="confirm",
                confirm_prompt="Switch the plug?")
    monkeypatch.setattr(pc.plugin.ctx, "agent_tools", lambda: {"lights__switch": plug})
    monkeypatch.setattr(pc.plugin.ctx, "run_agent_tool", lambda name, args: switch(args))

    async def yes(question, *rest):
        return True

    monkeypatch.setattr("plugins.protocols.runner.Run.yes_or_stop", yes)
    await run_body(pc, [{"do": "tool", "tool": "lights__switch", "args": {"on": on}} for on in ("yes", "no", "yes")])
    assert did == ["yes", "no", "yes"]
    assert pc.jarvis.announced[-1] == "Day: done."
