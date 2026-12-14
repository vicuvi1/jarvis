"""Reading and checking plugin.json files."""
import json
import re
from pathlib import Path

PERMISSIONS = {"secrets", "network", "files", "system", "plugins", "history", "agent", "maintenance"}
SETTING_TYPES = {"string": str, "number": (int, float), "integer": int, "boolean": bool}
NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")


class ManifestError(Exception):
    """plugin.json is missing or invalid. The message lists every problem found."""


def load_manifest(folder: Path) -> dict:
    """Read and validate folder/plugin.json. Returns the manifest with defaults filled in."""
    path = folder / "plugin.json"
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ManifestError("plugin.json is missing") from None
    except json.JSONDecodeError as error:
        raise ManifestError(f"plugin.json is not valid JSON: {error}") from None
    if not isinstance(manifest, dict):
        raise ManifestError("plugin.json must be a JSON object")
    manifest = {"enabled": True, "permissions": [], "settings": {}, **manifest}
    problems = manifest_problems(manifest, folder.name)
    if problems:
        raise ManifestError("; ".join(problems))
    return manifest


def manifest_problems(manifest: dict, folder_name: str) -> list[str]:
    problems = []
    for key in ("name", "version", "description", "class"):
        if not isinstance(manifest.get(key), str) or not manifest[key]:
            problems.append(f'"{key}" must be a non-empty string')
    name = manifest.get("name")
    if isinstance(name, str) and name != folder_name:
        problems.append(f'"name" must match the folder name "{folder_name}"')
    if isinstance(name, str) and not NAME_PATTERN.match(name):
        problems.append('"name" may only use lowercase letters, digits and _')
    if not isinstance(manifest["enabled"], bool):
        problems.append('"enabled" must be true or false')
    permissions = manifest["permissions"]
    if not isinstance(permissions, list) or not set(permissions) <= PERMISSIONS:
        problems.append(f'"permissions" must be a list of: {", ".join(sorted(PERMISSIONS))}')
    if not isinstance(manifest["settings"], dict):
        problems.append('"settings" must be an object')
    else:
        for key, field in manifest["settings"].items():
            problems += [f'setting "{key}": {p}' for p in setting_field_problems(field)]
    return problems


def setting_field_problems(field) -> list[str]:
    if not isinstance(field, dict):
        return ["must be an object"]
    problems = []
    if field.get("type") not in SETTING_TYPES:
        problems.append(f'"type" must be one of: {", ".join(SETTING_TYPES)}')
    if not isinstance(field.get("title"), str):
        problems.append('"title" is required')
    if "enum" in field and not isinstance(field["enum"], list):
        problems.append('"enum" must be a list')
    if field.get("secret") and field.get("type") != "string":
        problems.append('a "secret" setting must be a string')
    if not problems and "default" in field:
        problems += [f"default: {p}" for p in value_problems(field, field["default"])]
    return problems


def value_problems(field: dict, value) -> list[str]:
    """Problems with a value for a setting field (empty list = valid)."""
    expected = SETTING_TYPES[field["type"]]
    if isinstance(value, bool) and field["type"] != "boolean":
        return [f"must be a {field['type']}"]
    if not isinstance(value, expected):
        return [f"must be a {field['type']}"]
    if "enum" in field and value not in field["enum"]:
        return [f"must be one of {field['enum']}"]
    if "min" in field and value < field["min"]:
        return [f"must be at least {field['min']}"]
    if "max" in field and value > field["max"]:
        return [f"must be at most {field['max']}"]
    return []
