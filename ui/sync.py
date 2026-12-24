"""Two PCs with Jarvis, through a folder both share (Google Drive, OneDrive).

This PC writes one file there, "Jarvis on <name>.json": its settings (never keys) and its protocols. The other
PC shows that file and takes it over only when the user clicks. Memories have their own folder (the memory
plugin's "folder"). A protocol comes over without what starts it by itself, never takes the place of one with
the same name, and stays behind when it types private text (that is only in this PC's keyring).
"""
import json
import platform
import re
from datetime import datetime
from pathlib import Path

from core.backup import cloud_folders
from plugins.protocols.steps import flat

NAME = re.compile(r"Jarvis on (.+)\.json")
KIND = "jarvis-settings"
LARGEST_FILE_BYTES = 5_000_000


def this_pc() -> str:
    return re.sub(r"[^\w -]", "", platform.node())[:40] or "this PC"


class Sync:
    def __init__(self, app, settings_data, read_file):
        """settings_data(): the settings as a dict without secrets. read_file(path): take a file over."""
        self.app, self.settings_data, self.read_file = app, settings_data, read_file

    def folder(self) -> Path | None:
        chosen = str(self.app.settings.get("sync_folder") or "").strip()
        return Path(chosen) if chosen else None

    def state(self) -> dict:
        """For Settings: the folder, folders to suggest, and the other PCs' files."""
        folder = self.folder()
        return {"folder": str(folder or ""), "suggested": [str(one / "Jarvis sync") for one in cloud_folders()],
                "pc": this_pc(), "others": self.others(folder) if folder else []}

    def others(self, folder: Path) -> list[dict]:
        found = []
        try:
            for path in folder.glob("Jarvis on *.json"):
                name = NAME.fullmatch(path.name)
                if name and name[1] != this_pc():
                    found.append({"pc": name[1], "when": path.stat().st_mtime})
        except OSError:
            return []
        return sorted(found, key=lambda one: -one["when"])

    def protocols(self) -> list[dict]:
        plugin = self.app.plugin("protocols")
        return [{"name": one["name"], "steps": one["steps"]} for one in plugin.all()
                if not any(step.get("secret") for step in flat(one["steps"]))] if plugin else []

    def send(self) -> dict:
        folder = self.folder()
        if not folder:
            return self.state() | {"error": "Choose a folder first."}
        data = {"kind": KIND, **self.settings_data(), "protocols": self.protocols(), "saved": datetime.now().isoformat(timespec="seconds")}
        try:
            folder.mkdir(parents=True, exist_ok=True)
            partial = folder / f"Jarvis on {this_pc()}.part"
            partial.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
            partial.replace(folder / f"Jarvis on {this_pc()}.json")
        except OSError:
            return self.state() | {"error": f"Windows couldn't write in {folder}."}
        return self.state() | {"message": "Saved. Open Settings on the other PC to take it over."}

    def take(self, pc: str) -> dict:
        folder = self.folder()
        if not folder or pc not in [one["pc"] for one in self.others(folder)]:
            return self.state() | {"error": "That file isn't there any more."}
        path = folder / f"Jarvis on {pc}.json"
        result = self.read_file(path)
        if result.get("error"):
            return self.state() | result
        added, left = self.add_protocols(path)
        words = f"Took over {result['count']} settings and {added} protocols from {pc}."
        return self.state() | {"message": words + (f" {left} didn't fit this PC and stayed out." if left else "")}

    def add_protocols(self, path: Path) -> tuple[int, int]:
        """(added, left out). A protocol goes through the same checks as one made on this PC."""
        plugin, added, left = self.app.plugin("protocols"), 0, 0
        if not plugin or path.stat().st_size > LARGEST_FILE_BYTES:
            return 0, 0
        listed = json.loads(path.read_text(encoding="utf-8")).get("protocols")
        for one in listed if isinstance(listed, list) else []:
            try:
                if not plugin.find(one["name"]):
                    plugin.save(one["name"], one["steps"], note="From another PC")
                    added += 1
            except Exception:  # noqa: BLE001 - a broken or unknown step costs only that protocol
                left += 1
        return added, left
