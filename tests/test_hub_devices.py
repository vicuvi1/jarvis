"""Hub review 12: what two devices share through the always-on hub, and what a paired device may
do. Stand-in devices and a stand-in model only."""
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.db import connect
from core.hub import JarvisHub
from plugins.companion.devices import Devices

PLUGINS_DIR = Path(__file__).parents[1] / "plugins"
JPEG = b"\xff\xd8\xff\xe0MADE-UP"


class Model:
    """Remembers what each question carried."""

    def __init__(self):
        self.asked = []
        self.messages = self.beta = SimpleNamespace(create=self.create)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    async def create(self, **kwargs):
        self.asked.append(kwargs["messages"][-1]["content"])
        return SimpleNamespace(content=[SimpleNamespace(type="text", text="Seen.")], stop_reason="end_turn",
                               model="claude-haiku-5-5", usage=SimpleNamespace(input_tokens=1, output_tokens=1))

    async def close(self):
        pass


@pytest.fixture
async def hub(tmp_path):
    (tmp_path / "none").mkdir()
    model = Model()
    running = JarvisHub(db_path=tmp_path / "jarvis.db", plugins_dir=tmp_path / "none",
                        data_dir=tmp_path / "plugins", client=model)
    await running.start()
    running.model = model
    yield running
    await running.stop()


def has_picture(content) -> bool:
    return isinstance(content, list) and content[0]["type"] == "image"


async def share(hub, session):
    picture = {"data": JPEG, "problem": "not yet", "session": session}
    await hub.manager.bus.publish("shared_picture", picture)
    assert picture["problem"] == ""


async def test_a_picture_goes_with_the_question_of_the_phone_that_shared_it(hub):
    """Before: one slot for everybody, so the next question of any device got the picture."""
    await share(hub, "1")
    await hub.ask("What is the weather?", channel="phone", session_id="2")
    assert not has_picture(hub.model.asked[-1])
    await hub.ask("And on Telegram?", channel="telegram", session_id="telegram")
    assert not has_picture(hub.model.asked[-1])
    await hub.ask("What is in this photo?", channel="phone", session_id="1")
    assert has_picture(hub.model.asked[-1])
    await hub.ask("And now?", channel="phone", session_id="1")
    assert not has_picture(hub.model.asked[-1])


async def test_two_phones_each_get_their_own_picture_and_an_old_one_is_dropped(hub, monkeypatch):
    await share(hub, "1")
    await share(hub, "2")
    await hub.ask("Mine?", channel="phone", session_id="2")
    assert has_picture(hub.model.asked[-1]) and set(hub._shared_pictures) == {"1"}
    real = time.monotonic()
    monkeypatch.setattr("core.hub.time.monotonic", lambda: real + 301)
    await hub.ask("Mine, much later?", channel="phone", session_id="1")
    assert not has_picture(hub.model.asked[-1]) and hub._shared_pictures == {}


async def test_private_chat_takes_no_picture(hub):
    hub.manager.private = True
    picture = {"data": JPEG, "problem": "not yet", "session": "1"}
    await hub.manager.bus.publish("shared_picture", picture)
    assert "Private chat" in picture["problem"] and hub._shared_pictures == {}


# What a paired device is

def paired(devices, name) -> str:
    """Pairs a made-up device and gives its token."""
    return devices.pair(devices.new_code(), "1234", name)


def test_a_revoked_device_is_nobody_and_the_other_one_is_untouched(tmp_path):
    devices = Devices(connect(tmp_path / "jarvis.db"))
    first, second = paired(devices, "Phone"), paired(devices, "Tablet")
    one, two = devices.find(first), devices.find(second)
    assert one["id"] != two["id"] and (one["name"], two["name"]) == ("Phone", "Tablet")
    assert devices.revoke(one["id"]) == 1
    assert devices.find(first) is None and devices.find(second)["id"] == two["id"]
    assert devices.check_pin(one["id"], "1234") is False and devices.check_pin(two["id"], "1234") is True
    assert devices.find("") is None and devices.find("made-up-token") is None


def test_a_token_has_no_age_of_its_own(tmp_path):
    """As it is today: a paired device stays paired until it is revoked (or five wrong PINs).
    Written down so that a change to expiring tokens is a decision, not an accident."""
    db = connect(tmp_path / "jarvis.db")
    devices = Devices(db)
    phone = paired(devices, "Phone")
    db.execute("UPDATE devices SET last_seen = 0")
    assert devices.find(phone) is not None


def test_a_restored_backup_never_brings_an_unpaired_phone_back(tmp_path):
    """Found with throwaway data: a backup from before a phone was unpaired paired it again.
    scripts/restore.py now unpairs every phone in the restored data."""
    import shutil

    from core.backup import unpair_restored_phones

    data = tmp_path / "data"
    (data / "plugins").mkdir(parents=True)
    db = connect(data / "plugins" / "companion.db")
    devices = Devices(db)
    token = paired(devices, "Phone")
    db.commit()
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    db.close()
    shutil.copy(data / "plugins" / "companion.db", tmp_path / "older.db")
    db = connect(data / "plugins" / "companion.db")
    Devices(db).revoke()
    db.commit()
    db.close()
    for file in (data / "plugins").iterdir():
        file.unlink()
    shutil.copy(tmp_path / "older.db", data / "plugins" / "companion.db")  # the restore
    assert Devices(connect(data / "plugins" / "companion.db")).find(token) is not None  # the risk
    assert unpair_restored_phones(data) == 1
    assert Devices(connect(data / "plugins" / "companion.db")).find(token) is None
    assert unpair_restored_phones(data) == 0 and unpair_restored_phones(tmp_path / "nothing") == 0


def test_a_feedback_reference_belongs_to_one_phone_and_one_answer():
    """Round 3, 09: the reference a phone gets for feedback is bound to that phone's own completed answer."""
    from plugins.companion.feedback import REF_SECS, Refs

    refs, now = Refs(), time.time()
    refs.question("r1", "phone_turns", now)
    assert refs.open(1, "r1", now) is None, "not answered yet"
    answer = refs.answered(1, "r1")
    assert answer["source"] == "phone_turns" and "r1" not in answer["answer"] and refs.answered(1, "r1") is None
    assert refs.answered(2, "never-asked") is None
    ref, same = refs.open(1, "r1", now)
    assert same == answer and refs.open(2, "r1", now) is None, "the other phone gets no reference to it"
    assert refs.find(1, ref, now)["answer"] == answer["answer"]
    assert refs.find(2, ref, now) is None and refs.find(1, "guessed", now) is None and refs.find(1, None, now) is None
    assert refs.find(1, ref, now + REF_SECS + 1) is None, "it grows old"
    assert [refs.too_many(2, now + i) for i in range(11)][-1] and not refs.too_many(1, now)
    refs.forget(1)
    assert refs.find(1, ref, now) is None and refs.open(1, "r1", now) is None
