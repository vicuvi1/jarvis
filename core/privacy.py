"""Fields allowed in persistent tool diagnostics."""
import re


def logged_args(name: str, args: dict) -> dict:
    """Only retain diagnostic fields with known, non-private values."""
    app = args.get("name")
    if name == "system__open_app" and isinstance(app, str) and re.fullmatch(r"[\w .-]{1,60}", app):
        return {"name": args["name"]}
    if name == "system__set_volume" and isinstance(args.get("level"), int):
        return {"level": args["level"]}
    return {}
