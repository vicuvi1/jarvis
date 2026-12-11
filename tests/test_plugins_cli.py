import builtins

from core import plugins_cli
from tests.test_first_plugins import jarvis  # noqa: F401


async def test_risky_intents_ask_first_in_text_mode(jarvis, monkeypatch, capsys):  # noqa: F811
    await plugins_cli.handle(jarvis.manager, "Note: buy milk")
    monkeypatch.setattr(builtins, "input", lambda prompt: "no")
    await plugins_cli.handle(jarvis.manager, "Delete the last note")
    assert "(not run)" in capsys.readouterr().out
    assert jarvis.manager.plugins["notes"].plugin.ctx.store.execute(
        "SELECT COUNT(*) FROM notes").fetchone()[0] == 1
    monkeypatch.setattr(builtins, "input", lambda prompt: "yes")
    await plugins_cli.handle(jarvis.manager, "Delete the last note")
    assert "Deleted: buy milk" in capsys.readouterr().out


async def test_risky_tools_ask_first_in_text_mode(jarvis, monkeypatch, capsys):  # noqa: F811
    monkeypatch.setattr(builtins, "input", lambda prompt: "no")
    await plugins_cli.handle(jarvis.manager, "/tool system__lock_pc")
    assert "(not run)" in capsys.readouterr().out
