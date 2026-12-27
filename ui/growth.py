"""The desktop bridge only accepts the room's local actions."""
ACTIONS = ("view", "toggle", "limits", "add", "later", "never", "model", "try", "resolve", "feedback", "track", "untrack")


def growth(app, action, value=None):
    if app.manager.private:
        return {"private": True}
    if action not in ACTIONS:
        return {"error": "Unknown Growth action."}
    plugin = app.plugin("growth")
    if not plugin or not hasattr(plugin, "watcher"):
        return {"error": "Growth is starting or disabled. Check Settings → Plugins."}
    try:
        return plugin.watcher.page(action, value)
    except ValueError as error:
        return {"error": str(error)}
