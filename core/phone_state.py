"""Live phone telemetry & notification bridge (works with Companion PWA, iOS Shortcuts, and Android
MacroDroid/Tasker over Tailscale HTTPS with the paired phone's Bearer token).

Everything sent from a phone is sanitized and bounded; notifications are always returned to the
LLM with untrusted=True so nothing on a phone notification can inject instructions into Jarvis."""
import time

STALE_AFTER_SECS = 30 * 60
MAX_NOTIFICATIONS_PER_DEVICE = 30
NOTIFICATION_TTL_SECS = 24 * 3600


def _clean_text(value, limit: int) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())[:limit]


def _clean_int(value, lo: int, hi: int) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = round(float(value))
    except (TypeError, ValueError):
        return None
    return max(lo, min(hi, num))


def _clean_bool(value) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(bool(value))
    text = str(value).strip().lower()
    if text in ("true", "1", "yes", "on"):
        return 1
    if text in ("false", "0", "no", "off"):
        return 0
    return None


def _clean_coord(value, limit: float) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return round(num, 5) if -limit <= num <= limit else None


def _age_text(age_secs: float) -> str:
    secs = max(0, int(age_secs))
    if secs < 60:
        return "just now"
    if secs < 3600:
        mins = secs // 60
        return f"{mins} min ago"
    hours = secs // 3600
    return f"{hours} {'hour' if hours == 1 else 'hours'} ago"


class PhoneBridge:
    """Stores live telemetry and opt-in notifications for paired phones in SQLite."""

    def __init__(self, store):
        self.store = store
        store.execute(
            "CREATE TABLE IF NOT EXISTS phone_state ("
            "device_id INTEGER PRIMARY KEY, name TEXT, battery INTEGER, charging INTEGER, "
            "network TEXT, wifi_ssid TEXT, place TEXT, lat REAL, lon REAL, dnd INTEGER, "
            "active_app TEXT, timezone TEXT, updated_at REAL)"
        )
        store.execute(
            "CREATE TABLE IF NOT EXISTS phone_notifications ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, device_id INTEGER, app TEXT, "
            "title TEXT, body TEXT, ts REAL)"
        )

    def update_state(self, device_id: int, name: str, payload: dict) -> dict:
        """Merge a partial or full telemetry update for one paired phone."""
        existing = self.store.execute(
            "SELECT name, battery, charging, network, wifi_ssid, place, lat, lon, dnd, "
            "active_app, timezone FROM phone_state WHERE device_id = ?",
            (device_id,),
        ).fetchone()
        cur = (
            dict(zip(
                ("name", "battery", "charging", "network", "wifi_ssid", "place",
                 "lat", "lon", "dnd", "active_app", "timezone"),
                existing,
                strict=True,
            ))
            if existing else {
                "name": name, "battery": None, "charging": None, "network": "",
                "wifi_ssid": "", "place": "", "lat": None, "lon": None,
                "dnd": None, "active_app": "", "timezone": "",
            }
        )
        cur["name"] = _clean_text(name or cur["name"] or "Phone", 40)
        if "battery" in payload:
            cur["battery"] = _clean_int(payload.get("battery"), 0, 100)
        if "charging" in payload:
            cur["charging"] = _clean_bool(payload.get("charging"))
        if "network" in payload:
            cur["network"] = _clean_text(payload.get("network"), 32).lower()
        if "wifi_ssid" in payload:
            cur["wifi_ssid"] = _clean_text(payload.get("wifi_ssid"), 64)
        if "place" in payload:
            cur["place"] = _clean_text(payload.get("place"), 100)
        if "lat" in payload and "lon" in payload:
            cur["lat"] = _clean_coord(payload.get("lat"), 90.0)
            cur["lon"] = _clean_coord(payload.get("lon"), 180.0)
        if "dnd" in payload:
            cur["dnd"] = _clean_bool(payload.get("dnd"))
        if "active_app" in payload:
            cur["active_app"] = _clean_text(payload.get("active_app"), 64)
        if "timezone" in payload:
            cur["timezone"] = _clean_text(payload.get("timezone"), 64)
        now = time.time()
        self.store.execute(
            "INSERT OR REPLACE INTO phone_state "
            "(device_id, name, battery, charging, network, wifi_ssid, place, lat, lon, "
            "dnd, active_app, timezone, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                device_id, cur["name"], cur["battery"], cur["charging"], cur["network"],
                cur["wifi_ssid"], cur["place"], cur["lat"], cur["lon"], cur["dnd"],
                cur["active_app"], cur["timezone"], now,
            ),
        )
        notifications = payload.get("notifications")
        if isinstance(notifications, list) and notifications:
            self.add_notifications(device_id, notifications)
        return {**cur, "device_id": device_id, "updated_at": now}

    def add_notifications(self, device_id: int, items: list[dict]) -> int:
        """Append up to MAX_NOTIFICATIONS_PER_DEVICE recent notifications for this phone."""
        now = time.time()
        added = 0
        for item in items[:MAX_NOTIFICATIONS_PER_DEVICE]:
            if not isinstance(item, dict):
                continue
            app = _clean_text(item.get("app") or "Phone", 48)
            title = _clean_text(item.get("title"), 100)
            body = _clean_text(item.get("body") or item.get("text"), 220)
            if not title and not body:
                continue
            ts = item.get("ts")
            when = float(ts) if isinstance(ts, (int, float)) and ts > 0 else now
            self.store.execute(
                "INSERT INTO phone_notifications (device_id, app, title, body, ts) "
                "VALUES (?, ?, ?, ?, ?)",
                (device_id, app, title, body, when),
            )
            added += 1
        cutoff = now - NOTIFICATION_TTL_SECS
        self.store.execute("DELETE FROM phone_notifications WHERE ts < ?", (cutoff,))
        self.store.execute(
            "DELETE FROM phone_notifications WHERE device_id = ? AND id NOT IN ("
            "SELECT id FROM phone_notifications WHERE device_id = ? ORDER BY id DESC LIMIT ?)",
            (device_id, device_id, MAX_NOTIFICATIONS_PER_DEVICE),
        )
        return added

    def clear_device(self, device_id: int):
        self.store.execute("DELETE FROM phone_state WHERE device_id = ?", (device_id,))
        self.store.execute("DELETE FROM phone_notifications WHERE device_id = ?", (device_id,))

    def latest_states(self, *, max_age_secs: float = 24 * 3600) -> list[dict]:
        now = time.time()
        rows = self.store.execute(
            "SELECT device_id, name, battery, charging, network, wifi_ssid, place, lat, lon, "
            "dnd, active_app, timezone, updated_at FROM phone_state "
            "WHERE updated_at >= ? ORDER BY updated_at DESC",
            (now - max_age_secs,),
        ).fetchall()
        states = []
        for row in rows:
            item = dict(zip(
                ("device_id", "name", "battery", "charging", "network", "wifi_ssid", "place",
                 "lat", "lon", "dnd", "active_app", "timezone", "updated_at"),
                row,
                strict=True,
            ))
            age = max(0.0, now - float(item["updated_at"]))
            item["charging"] = None if item["charging"] is None else bool(item["charging"])
            item["dnd"] = None if item["dnd"] is None else bool(item["dnd"])
            item["age_secs"] = round(age)
            item["stale"] = age > STALE_AFTER_SECS
            states.append(item)
        return states

    def recent_notifications(self, *, limit: int = 10, max_age_secs: float = 12 * 3600) -> list[dict]:
        now = time.time()
        rows = self.store.execute(
            "SELECT id, device_id, app, title, body, ts FROM phone_notifications "
            "WHERE ts >= ? ORDER BY id DESC LIMIT ?",
            (now - max_age_secs, max(1, min(limit, MAX_NOTIFICATIONS_PER_DEVICE))),
        ).fetchall()
        return [
            dict(zip(("id", "device_id", "app", "title", "body", "ts"), row, strict=True))
            for row in rows
        ]

    def low_battery_alerts(self, *, threshold: int = 15, max_age_secs: float = 15 * 60) -> list[dict]:
        """Phones reporting battery <= threshold, not charging, within max_age_secs."""
        alerts = []
        for state in self.latest_states(max_age_secs=max_age_secs):
            battery = state.get("battery")
            if battery is not None and battery <= threshold and state.get("charging") is False:
                alerts.append(state)
        return alerts


def format_phone_status(states: list[dict]) -> str:
    """Human-readable spoken/written summary of live phone telemetry."""
    if not states:
        return (
            "No phone status has been received yet. Open the Jarvis phone app over Tailscale "
            "(or set up an iOS Shortcut / Android MacroDroid POST to /api/phone/state) to share "
            "live battery, network, and place."
        )
    lines = []
    for state in states:
        parts = []
        battery = state.get("battery")
        if battery is not None:
            charge = ""
            if state.get("charging") is True:
                charge = " (charging)"
            elif state.get("charging") is False:
                charge = " (not charging)"
            parts.append(f"{battery}% battery{charge}")
        if state.get("wifi_ssid"):
            parts.append(f"Wi-Fi {state['wifi_ssid']}")
        elif state.get("network"):
            parts.append(f"network {state['network']}")
        if state.get("place"):
            parts.append(f"at {state['place']}")
        elif state.get("lat") is not None and state.get("lon") is not None:
            parts.append(f"GPS {state['lat']:.4f}, {state['lon']:.4f}")
        if state.get("dnd") is True:
            parts.append("Do Not Disturb on")
        if state.get("active_app"):
            parts.append(f"app {state['active_app']}")
        age = _age_text(state.get("age_secs", 0))
        detail = ", ".join(parts) if parts else "online"
        lines.append(f"{state['name']}: {detail} (updated {age}).")
    return "\n".join(lines)


def format_phone_notifications(items: list[dict]) -> str:
    """Format recent phone notifications (always returned as untrusted data)."""
    if not items:
        return "No recent phone notifications."
    lines = []
    for item in items:
        stamp = time.strftime("%H:%M", time.localtime(item["ts"]))
        head = f"[{stamp}] {item['app']}"
        if item["title"]:
            head += f" — {item['title']}"
        text = f"{head}: {item['body']}" if item["body"] else head
        lines.append(text)
    return "\n".join(lines)
