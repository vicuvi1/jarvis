import asyncio
import sys
import urllib.error
import urllib.request

import pytest

from tests.test_first_plugins import confirm, jarvis, say  # noqa: F401


def request(url: str, text: str | None = None) -> tuple[int, str]:
    """GET, or POST when there is text. Returns the status and the body."""
    data = text.encode() if text is not None else None
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=5) as reply:
            return reply.status, reply.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()


@pytest.fixture
async def remote(jarvis, monkeypatch):  # noqa: F811
    """The remote plugin turned on at 127.0.0.1 on a free port, with a fake keyring and
    message box. `asked` collects what reaches Jarvis."""
    plugin = jarvis.manager.plugins["remote"].plugin
    module = sys.modules[type(plugin).__module__]
    assert plugin.server is None
    plugin.keys, plugin.shown, plugin.asked = {}, [], []
    monkeypatch.setattr(plugin.ctx.secrets, "get", plugin.keys.get)
    monkeypatch.setattr(plugin.ctx.secrets, "set", plugin.keys.__setitem__)
    monkeypatch.setattr(plugin.ctx.settings, "get", {"on": True, "port": 0}.get)
    monkeypatch.setattr(module, "lan_address", lambda: "127.0.0.1")
    monkeypatch.setattr(module, "show_link", plugin.shown.append)

    async def on_ask(text):
        plugin.asked.append(text)

    jarvis.manager.bus.subscribe("ask", on_ask)
    await plugin.on_settings_changed("on", True)
    yield plugin
    plugin.stop()


async def test_off_by_default_and_no_tools_for_claude(jarvis):  # noqa: F811
    info = jarvis.manager.plugins["remote"]
    assert info.manifest["settings"]["on"]["default"] is False
    assert info.plugin.server is None and info.tools == []
    assert await say(jarvis, "New phone remote link") == (
        "Make a new phone remote link? The old one stops working. Say yes or no.")
    assert (await confirm(jarvis)).startswith("The phone remote is off.")


async def test_the_link_is_shown_once_and_the_token_is_long(remote):
    assert len(remote.shown) == 1
    link = remote.shown[0]
    token = remote.keys["token"]
    assert link.startswith("http://127.0.0.1:") and link.endswith(f"/{token}")
    assert len(token) >= 43
    await remote.on_settings_changed("port", 0)
    assert len(remote.shown) == 1 and remote.keys["token"] == token


async def test_a_sentence_from_the_phone_is_asked_like_a_typed_one(remote):
    link = remote.shown[0]
    status, page = await asyncio.to_thread(request, link)
    assert status == 200 and "<textarea" in page
    status, body = await asyncio.to_thread(request, link, "  What's the weather?  ")
    assert (status, body) == (200, "Sent. Jarvis answers on the PC.")
    await asyncio.sleep(0.05)
    assert remote.asked == ["What's the weather?"]


async def test_every_request_needs_the_token(remote):
    base = remote.shown[0].rsplit("/", 1)[0]
    for path in ("/", "/wrong", f"/{remote.keys['token']}x", f"/{remote.keys['token'][:-1]}",
                 f"/{remote.keys['token']}?a=1"):
        assert (await asyncio.to_thread(request, base + path))[0] == 404
        assert (await asyncio.to_thread(request, base + path, "lock the pc"))[0] == 404
    await asyncio.sleep(0.05)
    assert remote.asked == []


async def test_a_yes_from_the_phone_is_refused(remote):
    link = remote.shown[0]
    for text in ("yes", "Yes.", "okay, do it", "sure"):
        status, body = await asyncio.to_thread(request, link, text)
        assert status == 403 and "at the PC" in body
    await asyncio.sleep(0.05)
    assert remote.asked == []


async def test_empty_and_long_texts_are_refused(remote):
    link = remote.shown[0]
    assert (await asyncio.to_thread(request, link, "   "))[0] == 400
    assert (await asyncio.to_thread(request, link, "x" * 501))[0] == 400
    assert (await asyncio.to_thread(request, link, "x" * 3000))[0] == 413
    await asyncio.sleep(0.05)
    assert remote.asked == []


async def test_requests_are_rate_limited_before_the_token_check(remote):
    module = sys.modules[type(remote).__module__]
    wrong = remote.shown[0] + "x"
    codes = [(await asyncio.to_thread(request, wrong))[0]
             for _ in range(module.MAX_REQUESTS_PER_MINUTE + 1)]
    assert codes == [404] * module.MAX_REQUESTS_PER_MINUTE + [429]
    assert (await asyncio.to_thread(request, remote.shown[0], "hello"))[0] == 429
    limit = module.RateLimit()
    assert all(limit.allows("a", now=100.0) for _ in range(module.MAX_REQUESTS_PER_MINUTE))
    assert not limit.allows("a", now=101.0) and limit.allows("b", now=101.0)
    assert limit.allows("a", now=161.0)


async def test_a_new_link_replaces_the_old_one_after_a_yes(remote, jarvis):  # noqa: F811
    old = remote.shown[0]
    assert (await say(jarvis, "Make a new remote link")).startswith("Make a new phone remote")
    assert len(remote.shown) == 1
    assert await confirm(jarvis) == "The link is on the PC screen. The old one no longer works."
    assert len(remote.shown) == 2 and remote.shown[1] != old
    assert (await asyncio.to_thread(request, old))[0] == 404
    assert (await asyncio.to_thread(request, remote.shown[1]))[0] == 200


async def test_it_only_listens_on_a_private_address_and_stops_when_off(remote, monkeypatch):
    module = sys.modules[type(remote).__module__]
    link = remote.shown[0]
    assert remote.server.server_address[0] == "127.0.0.1"
    monkeypatch.setattr(remote.ctx.settings, "get", {"on": False, "port": 0}.get)
    await remote.on_settings_changed("on", False)
    assert remote.server is None
    with pytest.raises(urllib.error.URLError):
        await asyncio.to_thread(request, link)

    class PublicProbe:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def connect(self, address):
            pass

        def getsockname(self):
            return ("8.8.4.4", 5000)

    monkeypatch.undo()
    monkeypatch.setattr(module.socket, "socket", lambda *args: PublicProbe())
    assert module.lan_address() is None
