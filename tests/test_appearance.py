"""The desktop's appearance is independent of voice and provider preferences."""
from types import SimpleNamespace

from core.db import connect
from core.settings import DEFAULTS, Settings
from ui.app import Api

LOOK = {"geometry": "helix", "detail": "normal", "tint": "violet", "motion": "auto",
        "speed": "90", "strength": "115", "brightness": "100", "density": "regular",
        "backdrop": "violet", "width": "62", "side": "left"}


def test_appearance_persists_outside_engine_settings(tmp_path):
    path = tmp_path / "appearance.db"
    db = connect(path)
    api = Api(SimpleNamespace(settings=Settings(db)))
    data = {"current": LOOK, "presets": [{"name": "Evening", "values": LOOK}]}
    assert api.save_appearance(data)
    db.close()
    reopened = connect(path)
    try:
        settings = Settings(reopened)
        assert settings.get("signal_appearance") == data
        assert settings.all() == DEFAULTS
    finally:
        reopened.close()


def test_invalid_preset_does_not_overwrite_the_current_look(tmp_path):
    db = connect(tmp_path / "appearance.db")
    try:
        settings = Settings(db)
        api = Api(SimpleNamespace(settings=settings))
        data = {"current": LOOK, "presets": []}
        assert api.save_appearance(data)
        for change in ({"speed": "0"}, {"tint": "unknown"}, {"side": None}, {"other": "data"}):
            assert not api.save_appearance(data | {"current": LOOK | change})
        assert not api.save_appearance(data | {"presets": [{"name": " ", "values": LOOK}]})
        assert settings.get("signal_appearance") == data
    finally:
        db.close()
