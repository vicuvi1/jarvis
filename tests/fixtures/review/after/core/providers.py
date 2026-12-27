"""The caller says what takes over each role; nothing is chosen for the owner."""
CLAUDE = "claude"


def remove(settings, provider_id: str, instead: dict):
    settings.set("providers", [p for p in settings.get("providers") if p["id"] != provider_id])
    for key in ("brain", "jobs_brain"):
        if settings.get(key) == provider_id:
            settings.set(key, instead[key])
