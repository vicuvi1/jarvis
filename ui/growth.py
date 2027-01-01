"""The desktop bridge only accepts the room's local actions."""
from plugins.growth.center import ACTIONS as CENTER

ACTIONS = ("review_progress", "view", "toggle", "limits", "add", "later", "never", "restore", "handoff", "model", "try", "resolve", "feedback", "track",
           "untrack", "review_auto", "review_now", "review_stop", "review_source", "review_preview", "scope_preview", "scope", "local_only", "same_reviewer",
           "catalog_refresh", "night", "night_connect", "night_models", "night_model", "night_set", "night_start", "night_stop",
           "night_decide", "night_copy", *CENTER)


def growth(app, action, value=None):
    if app.manager.private:
        return {"private": True}
    if action not in ACTIONS:
        return {"error": "Unknown Growth action."}
    plugin = app.plugin("growth")
    if not plugin or not hasattr(plugin, "watcher"):
        return {"error": "Growth is starting or disabled. Check Settings → Plugins."}
    try:
        if action == "source_add":  # the folder comes from Windows' own picker, never from the page
            import webview

            chosen = app.window.create_file_dialog(webview.FileDialog.FOLDER)
            value = {"path": chosen[0] if chosen else ""}
        if action == "night_connect" and isinstance(value, dict) and value.get("service") == "Claude" and value.get("key"):
            # Everything of Jarvis that asks Claude gets the new key, as when it is pasted in the settings
            if problem := app.connect_claude(str(value["key"]))["error"]:
                raise ValueError(problem)
            value = {"service": "Claude"}
        result = plugin.watcher.page(action, value)
        if action in ("apply_learning", "undo_learning") and result.get("changed") and not result.get("repeat"):
            app.settings_changed({result["changed"]})
            key = result["changed"]
            app.send({"type": "growth_changed", "learned": {key: app.settings.get(key)}})
        return result
    except ValueError as error:
        return {"error": str(error)}
