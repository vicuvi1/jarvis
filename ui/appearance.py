"""Local desktop appearance preferences. Kept separate from engine settings."""

CHOICES = {
    "tint": {"0", "58", "-44", "violet", "ice", "mint", "rose"},
    "geometry": {"rings", "helix", "facets"},
    "detail": {"fine", "normal", "rich"},
    "motion": {"auto", "still"},
    "backdrop": {"midnight", "ink", "violet", "slate"},
    "density": {"compact", "regular", "airy"},
    "side": {"left", "right"},
}
RANGES = {"width": (48, 72), "brightness": (45, 145), "strength": (0, 140), "speed": (25, 175)}


def valid_look(values):
    if not isinstance(values, dict) or values.keys() != CHOICES.keys() | RANGES.keys():
        return False
    for key, value in values.items():
        if not isinstance(value, str):
            return False
        if key in CHOICES:
            if value not in CHOICES[key]:
                return False
        else:
            low, high = RANGES[key]
            if not (len(value) <= 3 and value.isdecimal() and low <= int(value) <= high):
                return False
    return True


def save_appearance(settings, data) -> bool:
    if not isinstance(data, dict) or not valid_look(data.get("current")):
        return False
    presets = data.get("presets")
    if not isinstance(presets, list):
        return False
    names = set()
    for item in presets:
        if not isinstance(item, dict) or item.keys() != {"name", "values"}:
            return False
        name = item["name"]
        if not isinstance(name, str) or not name.strip() or len(name) > 40 or name.lower() in names:
            return False
        if not valid_look(item["values"]):
            return False
        names.add(name.lower())
    settings.set("signal_appearance", {"current": data["current"], "presets": presets})
    return True
