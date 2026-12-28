"""Regressions found while reviewing the 0.13.4 release."""
import asyncio
import sqlite3
from types import SimpleNamespace

import pytest

from core.approvals import Approvals, PendingAction, approved_request
from core.hub import JarvisHub
from core.knowledge import Document, populate_embeddings, upsert_documents
from plugins.updates.release import WITHHELD, Release, UpdateError, download, read_release
from voice.engine import is_noise_filler, is_self_echo, playback_guard


@pytest.mark.parametrize("version", sorted(WITHHELD))
async def test_withheld_build_not_offered_or_reused(version, tmp_path):
    assert read_release({"tag_name": "v" + ".".join(map(str, version))}) is None
    assert read_release({"tag_name": "v0.13.4"})
    with pytest.raises(UpdateError, match="withdrawn"):
        await download(Release(version), tmp_path)


async def test_remote_answers_recheck_policy_and_claim_only_once():
    queue, calls = Approvals(), []

    async def run():
        calls.append(approved_request.get())
        await asyncio.sleep(0)
        return "done"

    hub = SimpleNamespace(manager=SimpleNamespace(approvals=queue, bus=SimpleNamespace(
        publish=lambda *args: asyncio.sleep(0))))
    action = PendingAction("Send draft?", run, False, source="job", request_id="test")
    queue.add(action)
    answer = {"id": action.id, "yes": True}
    respond = JarvisHub._on_answer_approval
    await respond(hub, answer | {"yes": "false"})
    action.target = "delete"
    await respond(hub, answer)
    assert queue.get(action.id) and not calls
    action.target = ""
    await asyncio.gather(respond(hub, answer), respond(hub, answer | {"via": "telegram"}))
    assert calls == [{"request_id": "test", "channel": "phone"}]
    await respond(hub, answer)
    assert len(calls) == 1


def test_embedding_refresh_during_request_cannot_store_stale_content():
    db = sqlite3.connect(":memory:")
    upsert_documents(db, [Document("doc", "note", "Title", "before")])

    def edit(texts, key):
        upsert_documents(db, [Document("doc", "note", "Title", "after")])
        return [[1, 0]]

    assert populate_embeddings(db, "test", embed_fn=edit) == 0
    assert populate_embeddings(db, "test", embed_fn=lambda texts, key: [[0, 1]]) == 1
    assert populate_embeddings(db, "test", embed_fn=edit) == 0
    upsert_documents(db, [], replace_sources={"note"})
    assert not db.execute("SELECT * FROM knowledge_docs").fetchall()
    assert not db.execute("SELECT * FROM knowledge_fts").fetchall()
    db.close()


def test_short_answers_survive_and_output_controls_drain():
    for word in ("Da", "Nu", "Stop", "Yes", "No"):
        assert not is_noise_filler(word)
        assert not is_self_echo(word, word, .05, speaking=True)
    assert playback_guard("Mic / Headphones (Realtek)") < playback_guard("Mic / Speakers")
    assert playback_guard("Mic / Bluetooth Headphones") == .45
    assert playback_guard("") == .30


@pytest.mark.parametrize("status,info,allowed", [
    (302, {}, False), (200, {"remote_host": "cloud", "model_info": {"a": 1}}, False),
    (200, {}, False), (200, {"model_info": {"architecture": "llama"}}, True),
])
def test_local_question_refuses_redirects_and_remote_models(monkeypatch, status, info, allowed):
    import http.client
    import json

    from core.offline import private_answer

    sent = []

    class Server:
        def __init__(self, host, port, timeout):
            assert (host, port) == ("127.0.0.1", 11434)

        def request(self, method, path, payload, headers):
            sent.append((path, json.loads(payload)))

        def getresponse(self):
            body = info if len(sent) == 1 else {"response": "answer"}
            return SimpleNamespace(status=status, read=lambda limit: json.dumps(body).encode())

        def close(self):
            pass

    monkeypatch.setattr(http.client, "HTTPConnection", Server)
    assert private_answer("question", "test:cloud") != "answer" and not sent
    assert (private_answer("question", "llama3.2:3b") == "answer") is allowed
    assert sent[0] == ("/api/show", {"model": "llama3.2:3b"})
    assert len(sent) == 1 + int(allowed)


def test_pulse_needs_real_measurements():
    from plugins.growth.learn import pulse_metrics

    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE turns (answered_by, rating, llm_ms, endpoint_ms, answer_output_ms, interrupt_ms)")
    db.execute("INSERT INTO turns VALUES ('noise', NULL, 44, NULL, NULL, NULL)")
    pulse = pulse_metrics(db)
    assert pulse["tasks_ok_pct"] is pulse["understood_pct"] is pulse["median_answer_ms"] is None
    db.executemany("INSERT INTO turns VALUES ('model', NULL, 45, 100, ?, ?)", [(i, i) for i in range(1, 21)])
    pulse = pulse_metrics(db)
    assert pulse["p95_voice_ms"] == 119 and pulse["p95_interrupt_ms"] == 19
    db.close()


async def test_node_checks_request_id_and_its_own_allowlist():
    from collections import deque

    from core.node_agent import _invoke

    seen = deque(maxlen=1024)
    ran = []

    def handler(action, args):
        ran.append(action)
        return {"ok": True}

    data = {"id": "abc", "action": "lock"}
    assert not (await _invoke(data, ("info",), seen, handler))["ok"]
    assert (await _invoke(data, ("lock",), seen, handler))["ok"]
    assert not (await _invoke(data, ("lock",), seen, handler))["ok"]
    assert ran == ["lock"]


def test_node_vault_does_not_share_tokens_between_hubs(tmp_path, monkeypatch):
    from core import node_agent, secrets

    vault = {}
    path = tmp_path / "token"
    monkeypatch.setattr(node_agent, "DEFAULT_TOKEN_FILE", path)
    monkeypatch.setattr(secrets, "Secrets", lambda owner: SimpleNamespace(
        set=lambda key, value: vault.update({(owner, key): value}),
        get=lambda key: vault.get((owner, key))))
    node_agent._save_token(path, "example", "https://first/")
    assert not path.exists()
    assert node_agent._load_token(path, "https://first") == "example"
    assert not node_agent._load_token(path, "https://second")


async def test_node_response_must_come_from_the_requested_device():
    from core.nodes import NodeHub

    hub = NodeHub()

    async def send(request):
        result = {"id": request["id"], "type": "result", "ok": True}
        hub.handle_message("other", result | {"result": "wrong"})
        hub.handle_message("owner", result | {"result": "right"})

    hub.register("owner", "PC", "pc", ["info"], send)
    assert (await hub.invoke("owner", "info", timeout=1))["result"] == "right"


async def test_node_hub_deduplicates_retried_invoke_req_id():
    from core.nodes import NodeHub

    hub = NodeHub()
    sent = []

    async def send(request):
        sent.append(request["id"])
        hub.handle_message("owner", {"id": request["id"], "type": "result", "ok": True, "result": "once"})

    hub.register("owner", "PC", "pc", ["info"], send)
    first = await hub.invoke("owner", "info", timeout=1, req_id="req-fixed-1")
    second = await hub.invoke("owner", "info", timeout=1, req_id="req-fixed-1")
    assert first == second == {"ok": True, "result": "once", "data": None}
    assert sent == ["req-fixed-1"]


def test_release_metadata_withdrawn_marker_skips_bad_build():
    from plugins.updates.release import read_release

    assert read_release({"tag_name": "v0.13.9", "body": "Notes\n<!-- withdrawn -->"}) is None
    assert read_release({"tag_name": "v0.13.9", "name": "v0.13.9 [withdrawn]", "body": "Notes"}) is None
    assert read_release({"tag_name": "v0.13.9", "name": "v0.13.9", "body": "Clean release"}) is not None


def test_playback_guard_wired_headphones_and_romanian_filler_safety():
    from voice.engine import (
        POST_SPEAK_BT_GUARD_SECS,
        POST_SPEAK_GUARD_SECS,
        is_noise_filler,
        playback_guard,
    )

    assert playback_guard("Mic / Headphones (High Definition Audio)") == 0.15
    assert playback_guard("Mic / Headphones (USB Audio Device)") == 0.15
    assert playback_guard("Mic / Galaxy Buds3 Pro") == POST_SPEAK_BT_GUARD_SECS
    assert playback_guard("Mic / Speakers (Realtek Audio)") == POST_SPEAK_GUARD_SECS
    assert is_noise_filler("Da") is False
    assert is_noise_filler("Nu") is False
    assert is_noise_filler("Uh") is True

