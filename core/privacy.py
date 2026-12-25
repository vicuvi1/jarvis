"""Fields allowed in persistent tool diagnostics, and what never belongs in a log or report."""
import re

SECRET = re.compile(r"\b(?:sk|pk|rk|key|tok)[-_][\w-]{12,}|\bBearer\s+\S+|\b[A-Za-z0-9_\-]{32,}\b")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
USER_FOLDER = re.compile(r"(?i)([a-z]:\\+users\\+|/home/|/Users/)[^\\/\s\"']+")


def without_private(text: str) -> str:
    """Without keys, email addresses and the Windows user name."""
    return USER_FOLDER.sub(r"\1[me]", EMAIL.sub("[email]", SECRET.sub("[hidden]", text)))


def logged_args(name: str, args: dict) -> dict:
    """Only retain diagnostic fields with known, non-private values."""
    app = args.get("name")
    if name == "system__open_app" and isinstance(app, str) and re.fullmatch(r"[\w .-]{1,60}", app):
        return {"name": args["name"]}
    if name == "system__set_volume" and isinstance(args.get("level"), int):
        return {"level": args["level"]}
    return {}
