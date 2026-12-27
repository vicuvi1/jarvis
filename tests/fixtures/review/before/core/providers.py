"""As on 7f1579a: removing the service that answers hands its work to Claude."""
CLAUDE = "claude"


def remove(settings, provider_id: str):
    settings.set("providers", [p for p in settings.get("providers") if p["id"] != provider_id])
    for key in ("brain", "jobs_brain"):
        if settings.get(key) == provider_id:
            settings.set(key, CLAUDE)
