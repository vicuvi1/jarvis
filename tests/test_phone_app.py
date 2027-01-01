"""The phone app beyond chat: control and its PIN, notifications, files sent from the phone, the setup
steps and the QR code. The page itself is in tests/test_phone_page.py."""
import asyncio
import hashlib
import json
import sys
import time
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from brain.tool_bridge import make_handler
from core.alerts import Alert
from core.phone_pin import pin_missing
from core.plugin import ToolResult
from plugins.companion import connect, push, qr
from plugins.companion.plugin import NEEDS_PIN, TAPS
from tests.test_brain import FakeParams
from tests.test_companion import companion, paired, waiting  # noqa: F401
from tests.test_first_plugins import FakeSpeakers, jarvis, say  # noqa: F401
from tests.test_morning import morning  # noqa: F401
from ui.phone_control import ACTIONS, PhoneControl

# The example in RFC 8291, appendix A
THEIR_KEY = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
THEIR_AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
SUBSCRIPTION = {"endpoint": "https://fcm.googleapis.com/fcm/send/abc", "keys": {"p256dh": THEIR_KEY, "auth": THEIR_AUTH}}


@pytest.fixture
def app(companion):  # noqa: F811
    """The real control layer on the real plugins, with a stand-in for the window's app."""
    manager = companion.manager
    modes_set = []

    async def on_mode(event):
        modes_set.append(event["name"])

    app = SimpleNamespace(manager=manager, settings=companion.ctx.settings.app_settings, plugin=lambda name: manager.plugins[name].plugin,
                          on_mode=on_mode, modes_set=modes_set, weather=lambda: None, google=lambda: None, timers=list)
    manager.bus.subscribe("phone_control", PhoneControl(app).answer)
    return app


async def tap(companion, headers, action, pin="", **args):  # noqa: F811
    response = await companion.client.post(f"/api/control/{action}", json={"args": args, "pin": pin}, headers=headers)
    return response.status, await response.json()


def logged(app) -> list:
    return app.manager.db.execute("SELECT tool, args, status FROM tool_calls WHERE plugin='companion'").fetchall()


# Control


def test_every_button_is_either_a_tap_or_behind_the_pin():
    assert TAPS | NEEDS_PIN == ACTIONS and not TAPS & NEEDS_PIN


async def test_a_tap_changes_the_volume_and_is_logged_without_details(companion, app):  # noqa: F811
    headers = await paired(companion)
    status, answer = await tap(companion, headers, "volume", level=35)
    assert (status, answer["said"]) == (200, "Volume 35 percent.")
    assert FakeSpeakers.level == pytest.approx(0.35)
    status, answer = await tap(companion, headers, "look")
    assert status == 200 and answer["data"]["volume"] == 35 and answer["data"]["house"]["ready"] is False
    assert logged(app) == [("volume", "{}", "ok")]


async def test_nothing_outside_the_list_and_no_strange_values(companion, app):  # noqa: F811
    headers = await paired(companion)
    assert (await tap(companion, headers, "answer"))[0] == 404
    assert (await tap(companion, headers, "take_screen"))[0] == 404
    assert (await tap(companion, headers, "volume", level="loud"))[0] == 422
    assert (await tap(companion, headers, "volume", wrong=1))[0] == 422
    assert (await tap(companion, headers, "player", do="setup"))[0] == 422
    assert (await tap(companion, headers, "mode", name="root"))[0] == 422 and app.modes_set == []
    assert (await companion.client.post("/api/control/lock", json={})).status == 401


async def test_the_pin_opens_the_screen_for_five_minutes_on_that_phone_only(companion, app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(PhoneControl, "take_screen", staticmethod(lambda: b"jpeg"))
    headers, other = await paired(companion, "2468"), await paired(companion, "1357")

    async def see(who, pin=""):
        return await companion.client.post("/api/control/screen", json={"pin": pin}, headers=who)

    asked = await see(headers)
    assert asked.status == 403 and (await asked.json())["need_pin"]
    assert (await see(headers, "0000")).status == 403
    right = await see(headers, "2468")
    assert right.status == 200 and await right.read() == b"jpeg" and right.headers["Cache-Control"] == "no-store"
    assert (await see(headers)).status == 200 and (await see(other)).status == 403
    companion.unlocked = {device: 0 for device in companion.unlocked}
    assert (await see(headers)).status == 403


async def test_an_open_pin_never_answers_an_approval(companion, app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(PhoneControl, "take_screen", staticmethod(lambda: b"jpeg"))
    headers = await paired(companion, "2468")
    await companion.client.post("/api/control/screen", json={"pin": "2468"}, headers=headers)
    action, ran = waiting(companion.manager)
    answer = await companion.client.post(f"/api/approvals/{action.id}", json={"yes": True}, headers=headers)
    assert answer.status == 403 and not ran


async def test_five_wrong_pins_on_a_button_disconnect_the_phone(companion, app):  # noqa: F811
    headers = await paired(companion, "2468")
    for _ in range(5):
        assert (await tap(companion, headers, "sleep", pin="1111"))[0] == 403
    assert (await companion.client.get("/api/state", headers=headers)).status == 401


async def test_private_chat_closes_control_and_files(companion, app):  # noqa: F811
    headers = await paired(companion)
    companion.manager.private = True
    before = FakeSpeakers.level
    assert (await tap(companion, headers, "volume", level=1))[0] == 403 and FakeSpeakers.level == before
    sent = await companion.client.post("/api/files", data=b"x", headers=headers | {"X-File-Name": "a.txt"})
    assert sent.status == 422
    assert await companion.notify("secret", always=True) == 0


# Growth: read-only, and one pause behind the PIN


async def test_growth_on_the_phone_is_a_report_to_read(companion, app):  # noqa: F811
    assert (await companion.client.get("/api/growth")).status == 401
    assert (await companion.client.get("/api/growth", headers={"Authorization": "Bearer not-a-real-token"})).status == 401
    assert (await companion.client.post("/api/growth", json={"mode": "auto"}, headers=await paired(companion))).status == 405
    headers = await paired(companion)
    answer = await companion.client.get("/api/growth", headers=headers)
    report = await answer.json()
    assert answer.status == 200 and answer.headers["Cache-Control"] == "no-store"
    assert report["mode"] == "Observe" and report["words"].startswith("While you were away") and report["waiting"] == 0
    assert set(report) == {"mode", "stopped", "words", "since", "until", "coverage", "waiting", "last_review", "next_due",
                           "paused_until", "synced"}, "nothing else leaves the PC"
    companion.manager.private = True
    assert await (await companion.client.get("/api/growth", headers=headers)).json() == {"private": True}
    companion.manager.private = False
    app.plugin("growth").watcher.page("toggle", False)
    assert await (await companion.client.get("/api/growth", headers=headers)).json() == {"off": True}
    app.plugin("growth").unsubscribe()
    assert await (await companion.client.get("/api/growth", headers=headers)).json() == {"off": True}, "nobody there to answer"


async def test_pausing_growth_from_the_phone_needs_the_pin_and_is_all_it_can_do(companion, app):  # noqa: F811
    headers = await paired(companion, "2468")

    async def paused():
        return (await (await companion.client.get("/api/growth", headers=headers)).json())["paused_until"]

    status, answer = await tap(companion, headers, "growth_pause")
    assert status == 403 and answer["need_pin"] and await paused() is None
    assert (await tap(companion, headers, "growth_pause", pin="0000"))[0] == 403 and await paused() is None
    status, answer = await tap(companion, headers, "growth_pause", pin="2468")
    assert (status, answer["said"]) == (200, "Growth is paused until tomorrow.") and await paused() > time.time()
    assert logged(app) == [("growth_pause", "{}", "ok")]
    for other in ("growth_resume", "growth_mode", "growth_approve", "growth"):
        assert (await tap(companion, headers, other, pin="2468"))[0] == 404
    companion.manager.private = True
    assert (await tap(companion, headers, "growth_pause", pin="2468"))[0] == 403
    companion.manager.private = False
    app.plugin("growth").watcher.page("toggle", False)
    status, answer = await tap(companion, headers, "growth_pause", pin="2468")
    assert (status, answer["error"]) == (422, "Growth is off.")


async def test_without_the_window_the_phone_hears_that_nothing_happened(companion):  # noqa: F811
    status, answer = await tap(companion, await paired(companion), "lock")
    assert status == 422 and answer["error"]


async def test_lights_are_a_tap_and_other_switches_need_the_pin(companion, app, monkeypatch):  # noqa: F811
    lights = app.plugin("lights")
    calls = []

    async def call(method, path, body=None):
        calls.append((method, path, body))
        return [{"entity_id": "light.desk", "state": "on", "attributes": {"friendly_name": "Desk", "brightness": 128}},
                {"entity_id": "switch.kettle", "state": "off", "attributes": {"friendly_name": "Kettle"}},
                {"entity_id": "switch.front_door", "state": "off", "attributes": {"friendly_name": "Front door"}}]

    monkeypatch.setattr(lights, "call", call)
    monkeypatch.setattr(lights, "not_ready", lambda: None)
    headers = await paired(companion, "2468")
    _, answer = await tap(companion, headers, "look")
    assert [(one["name"], one.get("brightness")) for one in answer["data"]["house"]["things"]] == [("Desk", 50), ("Kettle", None)]
    assert (await tap(companion, headers, "light", id="light.desk", on=True, brightness=20))[0] == 200
    assert calls[-1] == ("POST", "/services/light/turn_on", {"entity_id": ["light.desk"], "brightness_pct": 20})
    assert (await tap(companion, headers, "light", id="switch.kettle", on=True))[0] == 422
    assert (await tap(companion, headers, "switch", id="switch.kettle", on=True))[0] == 403
    done = len(calls)
    assert (await tap(companion, headers, "switch", pin="2468", id="switch.front_door", on=True))[0] == 422
    assert not [one for one in calls[done:] if one[0] == "POST"]
    assert (await tap(companion, headers, "switch", id="switch.kettle", on=True))[0] == 200
    assert calls[-1][0] == "POST"


async def test_text_and_links_for_the_pc(companion, app, monkeypatch):  # noqa: F811
    copied, tools = [], []
    monkeypatch.setattr("ui.phone_control.set_clipboard_text", lambda text: copied.append(text) or True)

    async def run_safe_tool(name, args):
        tools.append((name, args))
        return ToolResult("Opened.")

    monkeypatch.setattr(app.manager, "run_safe_tool", run_safe_tool)
    headers = await paired(companion)
    assert (await tap(companion, headers, "clipboard", text="12 Garden Street"))[0] == 200
    assert (await tap(companion, headers, "clipboard", text="  "))[0] == 422
    assert (await tap(companion, headers, "open", url="https://example.org"))[0] == 200
    assert copied == ["12 Garden Street"] and tools == [("system__open_website", {"url": "https://example.org"})]
    assert "Garden" not in str(logged(app))


# Files from the phone


async def test_a_file_from_the_phone_lands_in_the_folder_and_never_replaces_one(companion, tmp_path):  # noqa: F811
    headers = await paired(companion)

    async def send(name, data=b"hello"):
        return await companion.client.post("/api/files", data=data, headers=headers | {"X-File-Name": name})

    for name in ("notes.txt", "notes.txt", "..%2F..%2Fnotes.txt", "C%3A%5CWindows%5Cnotes.txt"):
        assert (await send(name)).status == 200, name
    assert (await send("empty.txt", b"")).status == 400
    for name in ("run.exe", "run.bat", "run.txt.lnk", "page.html", "noending", ""):
        assert (await send(name)).status == 422, name
    folder = tmp_path / "Jarvis"
    assert sorted(file.name for file in folder.iterdir()) == [
        "From phone notes (2).txt", "From phone notes (3).txt", "From phone notes (4).txt", "From phone notes.txt"]
    assert not [file for file in tmp_path.rglob("*notes*.txt") if file.parent != folder]


# What the review before the release found


async def test_a_long_voice_note_arrives_whole(companion, monkeypatch):  # noqa: F811
    """It comes in many pieces; the first one alone used to be taken for all of it."""
    heard = []

    async def hear(audio):
        heard.append(audio)
        return "words"

    monkeypatch.setattr(companion, "hear", hear)
    headers, note = await paired(companion), bytes(range(256)) * 4000

    async def pieces():
        for start in range(0, len(note), 50_000):
            yield note[start:start + 50_000]
            await asyncio.sleep(0.001)

    assert (await companion.client.post("/api/voice", data=pieces(), headers=headers)).status == 200
    assert heard == [note]
    assert (await companion.client.post("/api/voice", data=b"x" * 5_000_001, headers=headers)).status == 400


async def test_a_job_with_many_steps_tells_the_phone_only_what_changed(companion):  # noqa: F811
    queue = companion.listen({"id": 1})
    for step in range(50):
        await companion.on_work({"kind": "background", "id": "task-1", "goal": "Plan", "status": "working" if step < 49 else "done"})
    assert [queue.get_nowait()["status"] for _ in range(queue.qsize())] == ["working", "done"]


async def test_the_phone_knows_that_approvals_are_off_and_notifications_on(companion):  # noqa: F811
    headers = await with_push(companion)
    companion.ctx.settings.set("phone_approvals", False)
    state = await (await companion.client.get("/api/state", headers=headers)).json()
    assert state["can_approve"] is False and state["push"] is True and state["language"] == "en"


async def ask_from_phone(companion, sentence, headers):  # noqa: F811
    """The question as the engine gives it to the router: with the phone's request."""
    response = await companion.client.post("/api/ask", json={"text": sentence}, headers=headers)
    companion.manager.current_request = {"request_id": (await response.json())["request_id"], "channel": "phone"}


async def test_the_chat_is_no_way_around_the_pin(companion, app, jarvis, morning, monkeypatch):  # noqa: F811
    monkeypatch.setattr(PhoneControl, "take_screen", staticmethod(lambda: b"jpeg"))
    _, module, *_, slept, _, _ = morning
    module.SLEEP_AFTER_SECS = 0
    protocols = companion.manager.plugins["protocols"].plugin
    protocols.save("exam week", [{"do": "say", "text": "Good luck."}])
    looked, said = [], []

    async def look(args):
        looked.append(args)
        return ToolResult("A picture follows.")

    tool = SimpleNamespace(risk="safe", handler=look, target=None, check=None)
    monkeypatch.setattr(companion.manager, "run_tool", lambda name, args: look(args))
    see = make_handler("screen__look", tool, companion.manager, jarvis.gate, said.append,
                       locked=lambda: pin_missing(companion.manager.bus, companion.manager.current_request))

    async def see_screen():
        params = FakeParams({})
        await see(params)
        return params.results[0][0]

    async def everything():
        return [await say(jarvis, "Good night"), await say(jarvis, "exam week"), await see_screen()]

    headers = await paired(companion, "2468")
    await ask_from_phone(companion, "Good night", headers)
    night, study, screen = await everything()
    assert "The PC stays on" in night and "need your PIN" in study and "needs the PIN" in screen
    await asyncio.sleep(0.05)
    assert not slept and not looked

    await companion.client.post("/api/control/screen", json={"pin": "2468"}, headers=headers)
    night, study, screen = await everything()
    await asyncio.sleep(0.05)
    assert study == "Exam week: done." and slept == [True] and len(looked) == 1

    companion.unlocked.clear()
    companion.manager.current_request = {"request_id": "at-the-pc", "channel": "voice"}
    await see_screen()
    assert len(looked) == 2, "nothing changes at the PC"


async def test_a_timer_shows_on_a_phone_that_has_the_app_open(companion, monkeypatch):  # noqa: F811
    module = sys.modules[type(companion).__module__]
    monkeypatch.setattr(module, "seconds_since_input", lambda: 10_000)
    queue = companion.listen({"id": 1})
    await companion.on_announce(Alert("The pasta timer is done.", "timer"))
    assert queue.get_nowait() == {"type": "alert", "text": "The pasta timer is done."}
    await companion.on_announce(Alert("Waiting for your yes", "approval"))
    companion.manager.private = True
    await companion.on_announce(Alert("Private", "timer"))
    monkeypatch.setattr(module, "seconds_since_input", lambda: 1)
    companion.manager.private = False
    await companion.on_announce(Alert("The user is at the PC", "timer"))
    assert queue.empty()


async def test_a_bad_pin_leaves_the_code_good(companion):  # noqa: F811
    code = companion.devices.new_code()
    bad = await companion.client.post("/api/pair", json={"code": code, "pin": "12"})
    assert bad.status == 400 and "4 to 6" in (await bad.json())["error"]
    assert (await companion.client.post("/api/pair", json={"code": code, "pin": "1234"})).status == 200


def test_the_certificate_from_last_time_is_used_while_tailscale_gives_none(monkeypatch, tmp_path):
    monkeypatch.setattr(connect, "tailscale", lambda *args, **options: None)
    assert connect.fetch_certificate("localhost", tmp_path) is None
    certificate, key = own_certificate(tmp_path)
    certificate.replace(tmp_path / "phone.crt")
    key.replace(tmp_path / "phone.key")
    assert connect.fetch_certificate("localhost", tmp_path) == (tmp_path / "phone.crt", tmp_path / "phone.key")
    assert connect.fetch_certificate("another-pc", tmp_path) is None


# Notifications


def test_a_notification_is_encrypted_as_the_standard_says():
    ours = push.read_key("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw")
    body = push.encrypt(b"When I grow up, I want to be a watermelon", THEIR_KEY, THEIR_AUTH,
                        salt=push.to_bytes("DGv6ra1nlYgDCS1FRnbzlw"), ours=ours)
    assert push.to_text(body) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_"
        "yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


def test_the_signature_names_only_the_push_service_and_nobody():
    key = push.read_key(push.new_key())
    header = push.signature("https://fcm.googleapis.com/fcm/send/abc", key, now=1000)
    token, public = header.removeprefix("vapid t=").split(", k=")
    head, claims, signed = token.split(".")
    assert json.loads(push.to_bytes(claims)) == {"aud": "https://fcm.googleapis.com", "exp": 1000 + 12 * 3600,
                                                 "sub": "mailto:jarvis@example.com"}
    raw = push.to_bytes(signed)
    der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), push.to_bytes(public)).verify(
        der, f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))


def test_only_the_browsers_own_push_services_are_used():
    assert push.good_subscription(SUBSCRIPTION)
    assert push.good_subscription(SUBSCRIPTION | {"endpoint": "https://web.push.apple.com/Qabc"})
    for endpoint in ("http://fcm.googleapis.com/x", "https://192.168.1.1/x", "https://fcm.googleapis.com.evil.example/x",
                     "https://evilpush.apple.com.example/x", "https://fcm.googleapis.com:8443/x", "https://a@fcm.googleapis.com/x", ""):
        assert push.good_subscription(SUBSCRIPTION | {"endpoint": endpoint}) is None, endpoint
    for keys in ({}, {"p256dh": "AAAA", "auth": THEIR_AUTH}, {"p256dh": THEIR_KEY, "auth": "AAAA"}):
        assert push.good_subscription(SUBSCRIPTION | {"keys": keys}) is None
    assert push.good_subscription({}) is None


@pytest.fixture
def sent(monkeypatch):
    """What would have gone to the push service."""
    notes, answer = [], SimpleNamespace(result="sent")

    async def send(client, subscription, note, key, keep_secs):
        notes.append(note)
        return answer.result

    monkeypatch.setattr(push, "send", send)
    return SimpleNamespace(notes=notes, answer=answer)


async def with_push(companion) -> dict:  # noqa: F811
    headers = await paired(companion)
    assert (await companion.client.post("/api/push", json=SUBSCRIPTION, headers=headers)).status == 200
    return headers


async def test_the_phone_hears_what_the_user_chose_and_only_while_away(companion, sent, monkeypatch):  # noqa: F811
    module = "jarvis_plugin_companion"
    away = SimpleNamespace(secs=5)
    monkeypatch.setattr(f"{module}.seconds_since_input", lambda: away.secs)
    await with_push(companion)
    await companion.on_announce(Alert("Pasta is done", "timer"))
    assert sent.notes == []
    away.secs = 600
    await companion.on_announce(Alert("Pasta is done", "timer"))
    await companion.on_announce(Alert("Something small", "other"))
    assert sent.notes == [{"title": "Jarvis", "body": "Pasta is done", "tab": "home"}]
    queue = companion.listen({"id": companion.phones()[0]["id"]})
    await companion.on_announce(Alert("Tea is done", "timer"))
    companion.stop_listening(queue)
    assert len(sent.notes) == 1, "the open page shows it already"


async def test_an_answer_reaches_a_closed_phone(companion, sent):  # noqa: F811
    headers = await with_push(companion)
    answer = await companion.client.post("/api/ask", json={"text": "How far is it?"}, headers=headers)
    request_id = (await answer.json())["request_id"]
    await companion.manager.bus.publish("reply", {"text": "Four hours.\n---\n| a | b |", "request_id": request_id})
    await asyncio.sleep(0.05)
    assert [(note["body"], note["tab"]) for note in sent.notes] == [("Four hours.", "chat")]


async def test_a_phone_that_stopped_wanting_them_is_forgotten(companion, sent):  # noqa: F811
    headers = await with_push(companion)
    assert await companion.notify("one", always=True) == 1
    sent.answer.result = "gone"
    assert await companion.notify("two", always=True) == 0
    assert await companion.notify("three", always=True) == 0 and len(sent.notes) == 2
    refused = await companion.client.post("/api/push", json=SUBSCRIPTION | {"endpoint": "https://192.168.1.1/"}, headers=headers)
    assert refused.status == 400


# Setting up


async def test_the_steps_follow_what_is_missing(companion, monkeypatch):  # noqa: F811
    found = SimpleNamespace(program=None, address=None)
    asked = []
    monkeypatch.setattr(connect, "find_tailscale", lambda: found.program)
    monkeypatch.setattr(connect, "tailscale_address", lambda: found.address)
    monkeypatch.setattr(connect, "tailscale_name", lambda: "pc.example.ts.net")
    monkeypatch.setattr(connect, "fetch_certificate", lambda name, folder: asked.append(name))

    async def step(action="check"):
        return (await companion.panel(action))["step"]

    assert await step() == "install" and companion.problem() is None
    found.program = "tailscale"
    assert await step() == "sign_in"
    found.address = "192.168.1.5"
    assert await step() == "sign_in", "only a Tailscale address will do"
    found.address = "100.101.102.103"
    assert await step() == "https" and asked == ["pc.example.ts.net"]
    await companion.look_after()
    assert len(asked) == 1, "a refused certificate isn't asked for every minute"
    assert await step() == "https" and len(asked) == 2
    companion.ctx.settings.set("cert_file", "C:/nowhere.crt")
    assert await step() == "files"


def own_certificate(folder):
    """A certificate for "localhost", as `tailscale cert` would write it for the PC."""
    from datetime import UTC, datetime, timedelta

    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

    key, name = ec.generate_private_key(ec.SECP256R1()), x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
    today = datetime.now(UTC)
    made = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(today - timedelta(days=1)).not_valid_after(today + timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), False).sign(key, hashes.SHA256()))
    files = folder / "pc.crt", folder / "pc.key"
    files[0].write_bytes(made.public_bytes(Encoding.PEM))
    files[1].write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    return files


async def test_it_really_serves_over_https_once_tailscale_is_there(companion, monkeypatch, tmp_path):  # noqa: F811
    import socket
    import ssl

    import httpx

    files = own_certificate(tmp_path)
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    companion.ctx.settings.set("port", port)
    monkeypatch.setattr(connect, "find_tailscale", lambda: "tailscale")
    monkeypatch.setattr(connect, "tailscale_address", lambda: "127.0.0.1")
    monkeypatch.setattr(connect, "tailscale_name", lambda: "localhost")
    monkeypatch.setattr(connect, "fetch_certificate", lambda name, folder: files)
    companion.certificate_tried = time.time()  # a try a moment ago failed; then the user pressed Check again
    await companion.start(asked=True)
    assert (companion.step, companion.url) == ("ready", f"https://localhost:{port}")
    async with httpx.AsyncClient(verify=ssl.create_default_context(cafile=files[0])) as phone:
        page = await phone.get(companion.url)
        assert page.status_code == 200 and "Jarvis" in page.text
        assert (await phone.get(companion.url, headers={"Host": "evil.example"})).status_code == 421
    # Windows ends the listening when a phone hangs up at the wrong moment; nothing tells Jarvis
    for site in list(companion.runner.sites):
        site._server.close()
    assert not await companion.answers()
    await companion.look_after()
    async with httpx.AsyncClient(verify=ssl.create_default_context(cafile=files[0])) as phone:
        assert (await phone.get(companion.url)).status_code == 200
    await companion.stop()
    assert companion.runner is None


async def test_the_panel_pairs_with_a_qr_code_and_disconnects_one_phone(companion):  # noqa: F811
    assert "qr" not in await companion.panel("pair"), "nothing to scan while the server is off"
    companion.runner, companion.url = SimpleNamespace(cleanup=lambda: asyncio.sleep(0)), "https://pc.example.ts.net:8765"
    assert (await companion.panel("app"))["qr"] == qr.svg_path("https://tailscale.com/download")
    panel = await companion.panel("pair")
    assert panel["qr"] == qr.svg_path(f"https://pc.example.ts.net:8765/#code={panel['code']}")
    headers = {"Authorization": "Bearer " + companion.devices.pair(panel["code"], "1234", "Pixel")}
    other = await paired(companion)
    phones = (await companion.panel())["phones"]
    assert [one["name"] for one in phones] == ["Pixel", "Pixel"]
    await companion.panel("unpair", phones[0]["id"])
    statuses = [(await companion.client.get("/api/state", headers=one)).status for one in (headers, other)]
    assert sorted(statuses) == [200, 401]
    assert "No phone has notifications on" in (await companion.panel("test"))["said"]


async def test_a_phone_can_disconnect_itself(companion):  # noqa: F811
    headers = await paired(companion)
    assert (await companion.client.delete("/api/device", headers=headers)).status == 200
    assert (await companion.client.get("/api/state", headers=headers)).status == 401


def test_the_qr_code_stays_the_one_that_was_checked():
    """These were compared module by module with another encoder (qrcode-terminal) when they were made."""
    made = {}
    for text in ("https://pc.example.ts.net:8765/#code=123456", "https://a-longer-computer-name.tail1234ab.ts.net:8765/#code=000000"):
        matrix = qr.matrix(text)
        made[len(matrix)] = hashlib.sha256("".join("01"[bool(cell)] for row in matrix for cell in row).encode()).hexdigest()[:12]
    assert made == {29: "5c10724f26fa", 33: "f6240348d9f3"}
    with pytest.raises(ValueError):
        qr.matrix("x" * 200)
