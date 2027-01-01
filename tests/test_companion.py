"""The companion app's server: pairing, devices, the API, approvals from the phone."""
import asyncio

import pytest
from aiohttp.test_utils import TestClient, TestServer

from core.approvals import PendingAction
from plugins.companion.devices import Devices
from plugins.companion.plugin import bindable, phone_may_answer
from plugins.companion.server import make_app
from tests.test_first_plugins import jarvis  # noqa: F401


@pytest.fixture
async def companion(jarvis, tmp_path, monkeypatch):  # noqa: F811
    plugin = jarvis.manager.plugins["companion"].plugin
    monkeypatch.setattr(plugin, "folder", lambda: tmp_path / "Jarvis")
    client = TestClient(TestServer(make_app(plugin)))
    await client.start_server()
    plugin.hosts = {f"{client.host}:{client.port}"}
    plugin.client = client
    plugin.manager = jarvis.manager
    yield plugin
    await client.close()


async def paired(companion, pin="1234") -> dict:
    code = companion.devices.new_code()
    response = await companion.client.post("/api/pair", json={"code": code, "pin": pin, "name": "Pixel"})
    assert response.status == 200
    return {"Authorization": f"Bearer {(await response.json())['token']}"}


def waiting(manager, summary="Send the report to Dana", source="job", tool="google__gmail_send"):
    ran = []

    async def run():
        ran.append(True)
        return "Sent."

    action = PendingAction(prompt=f"{summary}? Say yes or no.", run=run, from_tool=False,
                           source=source, tool=tool)
    manager.approvals.add(action)
    return action, ran


async def test_without_a_device_token_nothing_answers(companion):
    for path in ("/api/state", "/api/files", "/api/events"):
        assert (await companion.client.get(path)).status == 401
    wrong = {"Authorization": "Bearer not-a-real-token"}
    assert (await companion.client.get("/api/state", headers=wrong)).status == 401
    page = await companion.client.get("/")
    assert page.status == 200 and "frame-ancestors 'none'" in page.headers["Content-Security-Policy"]


async def test_another_host_name_is_refused(companion):
    response = await companion.client.get("/", headers={"Host": "evil.example:443"})
    assert response.status == 421


async def test_pairing_needs_the_fresh_code_once(companion):
    code = companion.devices.new_code()
    bad = await companion.client.post("/api/pair", json={"code": "000000" if code != "000000" else "111111",
                                                         "pin": "1234"})
    assert bad.status == 403
    again = await companion.client.post("/api/pair", json={"code": code, "pin": "1234"})
    assert again.status == 403, "a wrong try ends the code"
    headers = await paired(companion)
    state = await (await companion.client.get("/api/state", headers=headers)).json()
    assert state["device"] == "Pixel" and state["approvals"] == []


def test_codes_expire_and_pins_are_4_to_6_digits(tmp_path):
    import sqlite3
    devices = Devices(sqlite3.connect(tmp_path / "d.db", isolation_level=None))
    code = devices.new_code(now=1000)
    assert devices.pair(code, "1234", "x", now=1000 + 301) is None
    assert devices.pair(devices.new_code(), "12", "x") is None
    token = devices.pair(devices.new_code(), "123456", "x")
    stored = devices.db.execute("SELECT token_hash, pin_hash FROM devices").fetchone()
    assert token not in stored and "123456" not in stored


async def test_a_revoked_device_is_shut_out(companion):
    headers = await paired(companion)
    assert (await companion.client.get("/api/state", headers=headers)).status == 200
    assert "Unpaired 1 phone" in await companion.unpair(None)
    assert (await companion.client.get("/api/state", headers=headers)).status == 401


async def test_only_files_jarvis_made_can_be_opened(companion, tmp_path):
    folder = tmp_path / "Jarvis"
    folder.mkdir()
    (folder / "Report.pdf").write_bytes(b"%PDF")
    (tmp_path / "secret.txt").write_text("no")
    headers = await paired(companion)
    files = await (await companion.client.get("/api/files", headers=headers)).json()
    assert [f["name"] for f in files] == ["Report.pdf"]
    ok = await companion.client.get(f"/api/files/{files[0]['id']}", headers=headers)
    assert ok.status == 200 and await ok.read() == b"%PDF"
    for path in ("/api/files/../", "/api/files/..%2Fsecret.txt", "/api/files/%2e%2e%2fsecret.txt",
                 "/api/files/secret.txt"):
        assert (await companion.client.get(path, headers=headers)).status == 404, path


async def test_a_question_from_the_phone_gets_only_its_own_answer(companion):
    headers = await paired(companion)
    asked = []

    async def on_ask(question):
        asked.append(question)

    companion.manager.bus.subscribe("ask", on_ask)
    response = await companion.client.post("/api/ask", json={"text": "What's on today?"}, headers=headers)
    request_id = (await response.json())["request_id"]
    assert asked == [{"text": "What's on today?", "request_id": request_id, "channel": "phone", "device_id": 1}]
    queue = companion.listen(companion.devices.find(headers["Authorization"][7:]))
    await companion.manager.bus.publish("reply", {"text": "Asked at the PC", "request_id": "pc0000000001"})
    await companion.manager.bus.publish("reply", {"text": "Two meetings.", "request_id": request_id})
    event = queue.get_nowait()
    assert event.pop("ts") > 0 and event == {"type": "reply", "request_id": request_id, "text": "Two meetings."}
    assert queue.empty()


async def test_parts_of_an_answer_go_to_the_phone_that_asked_and_never_crowd_out_the_answer(companion):
    headers = await paired(companion)
    request_id = (await (await companion.client.post("/api/ask", json={"text": "Hi"}, headers=headers)).json())["request_id"]
    queue = companion.listen(companion.devices.find(headers["Authorization"][7:]))
    other = companion.listen({"id": 999})
    publish = companion.manager.bus.publish
    await publish("reply_part", {"text": "At the PC", "step": "", "request_id": "pc0000000001", "channel": "typed"})
    assert queue.empty()
    for _ in range(300):  # a phone that doesn't read
        await publish("reply_part", {"text": "Two", "step": "", "steps": [], "request_id": request_id, "channel": "phone"})
    await publish("reply", {"text": "Two meetings.", "request_id": request_id})
    events = [queue.get_nowait() for _ in range(queue.qsize())]
    assert events[0] == {"type": "part", "request_id": request_id, "text": "Two", "step": "", "steps": []}
    assert len(events) <= 51 and events[-1]["type"] == "reply" and other.empty()


async def test_phone_approvals_follow_the_rules(companion):
    headers = await paired(companion, pin="2468")
    manager = companion.manager
    job, _ = waiting(manager)
    voice, _ = waiting(manager, "Turn on Wi-Fi", source="voice", tool="system__wifi")
    pay, _ = waiting(manager, "Pay the electricity bill", tool="web__pay")
    delete, _ = waiting(manager, "Delete old photos", tool="files__delete")
    answers = []

    async def on_answer(answer):
        answers.append(answer)

    manager.bus.subscribe("answer_approval", on_answer)
    for action in (voice, pay, delete):
        refused = await companion.client.post(f"/api/approvals/{action.id}", json={"yes": True, "pin": "2468"},
                                              headers=headers)
        assert refused.status == 403
    wrong = await companion.client.post(f"/api/approvals/{job.id}", json={"yes": True, "pin": "1111"},
                                        headers=headers)
    assert wrong.status == 403 and answers == []
    ok = await companion.client.post(f"/api/approvals/{job.id}", json={"yes": True, "pin": "2468"},
                                     headers=headers)
    assert ok.status == 200 and answers == [{"id": job.id, "yes": True}]


async def test_a_device_without_can_approve_gets_403(companion):
    headers = await paired(companion)
    companion.devices.db.execute("UPDATE devices SET can_approve=0")
    job, _ = waiting(companion.manager)
    response = await companion.client.post(f"/api/approvals/{job.id}", json={"yes": True, "pin": "1234"},
                                           headers=headers)
    assert response.status == 403


async def test_five_wrong_pins_lock_the_phone(companion):
    headers = await paired(companion)
    job, _ = waiting(companion.manager)
    for _ in range(5):
        response = await companion.client.post(f"/api/approvals/{job.id}", json={"yes": False, "pin": "9999"},
                                               headers=headers)
        assert response.status == 403
    assert (await companion.client.get("/api/state", headers=headers)).status == 401


async def test_the_engine_answers_a_phone_approval_as_phone(companion):
    from types import SimpleNamespace

    from voice.engine import VoiceEngine
    calls = []

    async def answer_by_id(approval_id, yes, via):
        calls.append((approval_id, yes, via))

    engine = SimpleNamespace(brain=SimpleNamespace(router=SimpleNamespace(answer_by_id=answer_by_id)))
    engine._answer_approval = lambda *a: VoiceEngine._answer_approval(engine, *a)
    await VoiceEngine._approval_from_phone(engine, {"id": "a1", "yes": True})
    assert calls == [("a1", True, "phone")]


def test_never_binds_to_every_address_or_a_public_one():
    assert bindable("100.101.102.103") and bindable("127.0.0.1")
    assert not bindable("0.0.0.0") and not bindable("8.8.8.8") and not bindable("192.168.1.5")


def test_risky_approvals_stay_at_the_pc():
    assert phone_may_answer({"source": "job", "tool": "google__gmail_send", "summary": "Send it"})
    assert not phone_may_answer({"source": "voice", "tool": "x", "summary": "Send it"})
    assert not phone_may_answer({"source": "job", "tool": "hidden_browser__press_final",
                                 "summary": "Press Buy now"})


async def test_private_mode_hides_jobs_files_and_approvals(companion, tmp_path):
    headers = await paired(companion)
    waiting(companion.manager)
    companion.manager.private = True
    state = await (await companion.client.get("/api/state", headers=headers)).json()
    assert state["private"] and state["approvals"] == [] and state["files"] == [] and state["jobs"] == []
    await asyncio.sleep(0)


async def test_stopping_is_quick_and_only_unpairing_forgets_the_phone(companion):
    import time

    device = {"id": 7}
    queue = companion.listen(device)
    started = time.monotonic()
    await companion.stop()
    assert queue.get_nowait() == {"type": "closing"} and time.monotonic() - started < 10
    queue = companion.listen(device)
    other = companion.listen({"id": 8})
    for _ in range(100):
        queue.put_nowait({"type": "job"})
    companion.end_streams("bye", 7)
    events = [queue.get_nowait() for _ in range(queue.qsize())]
    assert events[-1] == {"type": "bye"} and other.empty()
