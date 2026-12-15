"""Tests for Phase 5: voice tool-schema filtering and zero pipecat references in plugins."""
from pathlib import Path

from brain.tool_bridge import tools_schema
from tests.test_first_plugins import jarvis  # noqa: F401


async def test_voice_schema_skips_worker_only_and_unconfigured_tools(jarvis):  # noqa: F811
    names = {tool.name for tool in tools_schema(jarvis.manager).standard_tools}
    assert "clock__now" not in names
    assert not any(name.startswith("hidden_browser__") for name in names)
    assert not any(name.startswith("coding__") for name in names)
    assert "phone__send" not in names
    # Background worker still has hidden_browser tools.
    assert "hidden_browser__open" in jarvis.manager.all_tools()


def test_no_plugin_imports_pipecat_or_hardcodes_cache():
    import ast

    for path in Path("plugins").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert all(not a.name.startswith("pipecat") for a in node.names), path
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("pipecat"), path
    assert "pipecat" not in Path("plugins/selfcheck/plugin.py").read_text(encoding="utf-8").lower()
