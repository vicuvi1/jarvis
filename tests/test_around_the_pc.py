"""Finding files, window layouts, copied texts, the screen box, waiting alerts, a second PC and photos from the phone."""
import asyncio
import json
import sqlite3
from types import SimpleNamespace

from PIL import Image

from core import alerts
from core.alerts import Alert
from plugins.windows import layouts
from plugins.windows.layouts import Layouts, matches
from tests.test_first_plugins import jarvis, say  # noqa: F401
from ui import sync as sync_module
from ui.box import boxed_picture
from ui.sync import Sync


async def test_find_my_file_shows_buttons(jarvis, tmp_path, monkeypatch):  # noqa: F811
    files, shown = jarvis.manager.plugins["files"].plugin, []

    async def on_found(found):
        shown.append(found)

    jarvis.manager.bus.subscribe("found_files", on_found)
    monkeypatch.setattr(files, "folders", lambda: [tmp_path])
    for name in ("Tax 2025.pdf", "Tax notes.docx", "Holiday.pdf"):
        (tmp_path / name).write_bytes(b"x")
    assert await say(jarvis, "Find the PDF about tax") == "I found it: Tax 2025."
    assert [file["name"] for file in shown[-1]] == ["Tax 2025.pdf"]
    assert (await say(jarvis, "Where is my tax document?")).startswith("I found 2.")
    await files.find({"query": "holiday"})
    assert [file["name"] for file in shown[-1]] == ["Holiday.pdf"]


def test_windows_find_their_places_again():
    saved = [{"program": "chrome", "title": "Lecture - Chrome"}, {"program": "notepad", "title": "todo"}, {"program": "slack", "title": "x"}]
    pairs, missing = matches(saved, [(1, "Mail - Chrome", "chrome"), (2, "Lecture 3 - Chrome", "chrome"), (3, "a", "notepad")])
    assert [handle for handle, _ in pairs] == [2, 3] and missing == ["slack"]


def test_a_layout_is_saved_and_restored(monkeypatch):
    moved = []
    monkeypatch.setattr(layouts, "place_of", lambda window: {"show": 1, "box": [window, 0, 10, 10]})
    monkeypatch.setattr(layouts, "put_at", lambda window, place: moved.append((window, place["box"][0])) or True)
    kept = Layouts(sqlite3.connect(":memory:"))
    assert kept.save("study", [(5, "Notes", "notepad"), (6, "Program Manager", "explorer")]) == 1
    assert kept.restore("study", [(9, "Notes", "notepad")]) == (1, []) and moved == [(9, 5)]
    assert kept.restore("work", []) is None and kept.names() == ["study"] and kept.delete("study")


def test_pinned_copies_stay(jarvis):  # noqa: F811
    clipboard = jarvis.manager.plugins["clipboard"].plugin
    clipboard.ctx.settings.set("history_size", 5)
    clipboard.remember("my address")
    clipboard.pin(clipboard.overview()[0]["id"], True)
    for number in range(8):
        clipboard.remember(f"text {number}")
    clipboard.ctx.store.execute("UPDATE copied SET ts = 0")
    assert [one["text"] for one in clipboard.overview()] == ["my address"]
    clipboard.remember("my address")
    assert len(clipboard.overview()) == 1
    clipboard.clear()
    assert clipboard.overview() == []


def test_the_box_waits_for_the_picture():
    numbers, picture = iter([1, 1, 1, 2]), Image.new("RGB", (4, 4))
    assert boxed_picture(lambda: None, lambda: next(numbers), lambda: picture, lambda secs: None) is picture
    assert boxed_picture(lambda: None, lambda: 1, lambda: picture, lambda secs: None) is None
    changed = iter([1, 2])
    assert boxed_picture(lambda: None, lambda: next(changed), lambda: ["a file.txt"], lambda secs: None) is None


def test_alerts_wait_while_something_is_full_screen(monkeypatch):
    settings = {"quiet_full_screen": True}
    email = Alert("New email", "email")
    assert alerts.allowed(settings, "alerts_voice", email)
    monkeypatch.setattr(alerts, "full_screen", lambda: True)
    assert not alerts.allowed(settings, "alerts_voice", email) and not alerts.allowed(settings, "alerts_desktop", email)
    assert alerts.allowed(settings, "alerts_voice", Alert("Pasta", "timer"))
    assert alerts.allowed({"quiet_full_screen": False}, "alerts_voice", email)


async def test_waiting_alerts_are_told_in_one_go(monkeypatch):
    from ui import app as app_module

    said, busy = [], [True]

    async def publish(topic, text):
        said.append(text)

    async def nothing(approvals):
        pass

    monkeypatch.setattr(alerts, "full_screen", lambda: busy[0])
    monkeypatch.setattr(app_module, "HELD_CHECK_SECS", 0.01)
    app = SimpleNamespace(settings={}, held_alerts=[], open_approvals=[], tray=None, show_approvals=nothing,
                          manager=SimpleNamespace(bus=SimpleNamespace(publish=publish)))
    app.tell_held_alerts = lambda: app_module.JarvisApp.tell_held_alerts(app)
    for text in ("The hotel job is done.", "New email from Ana."):
        await app_module.JarvisApp.notify(app, Alert(text, "job_done"))
    await asyncio.sleep(0.03)
    assert said == []
    busy[0] = False
    await asyncio.sleep(0.05)
    assert said == ["While something was full screen: The hotel job is done. New email from Ana."]


async def test_protocols_go_to_the_second_pc_without_triggers(jarvis, tmp_path, monkeypatch):  # noqa: F811
    protocols = jarvis.manager.plugins["protocols"].plugin
    app = SimpleNamespace(settings={"sync_folder": str(tmp_path)}, plugin=lambda name: protocols)
    one = Sync(app, lambda: {"app": {}, "plugins": {}, "enabled": {}}, lambda path: {"count": 2})
    protocols.save("study", [{"do": "say", "text": "Good luck"}])
    monkeypatch.setattr(sync_module, "this_pc", lambda: "Laptop")
    assert "Saved" in one.send()["message"]
    assert [step["do"] for step in json.loads((tmp_path / "Jarvis on Laptop.json").read_text())["protocols"][0]["steps"]] == ["say"]
    monkeypatch.setattr(sync_module, "this_pc", lambda: "Desktop")
    assert [other["pc"] for other in one.state()["others"]] == ["Laptop"]
    protocols.delete(protocols.find("study")["id"])
    assert one.take("Laptop")["message"] == "Took over 2 settings and 1 protocols from Laptop."
    assert protocols.find("study") and one.take("Laptop")["message"].startswith("Took over 2 settings and 0")
    assert one.take("../secrets")["error"]


async def test_a_photo_from_the_phone(jarvis):  # noqa: F811
    companion = jarvis.manager.plugins["companion"].plugin
    assert "can't take pictures" in await companion.take_picture({"id": 1}, b"x")
    got = []

    async def on_picture(picture):
        got.append(picture["data"])
        picture["problem"] = ""

    jarvis.manager.bus.subscribe("shared_picture", on_picture)
    assert await companion.take_picture({"id": 1}, b"jpeg") == "" and got == [b"jpeg"]
    lines = companion.ctx.store.execute("SELECT device, text FROM chat").fetchall()
    assert len(lines) == 1 and lines[0][0] == 1 and "I have your photo" in lines[0][1]
