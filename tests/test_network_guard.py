"""The test suite itself: no test reaches the internet (tests/conftest.py no_internet)."""
import asyncio
import socket

import pytest


def test_a_plain_socket_cannot_leave_this_pc():
    with socket.socket() as sock, pytest.raises(RuntimeError, match="tried to reach"):
        sock.connect(("93.184.216.34", 80))


async def test_asyncio_cannot_leave_this_pc():
    with pytest.raises(RuntimeError, match="tried to reach"):
        await asyncio.open_connection("93.184.216.34", 80)


async def test_this_pc_is_still_reachable():
    server = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    _reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.close()
    server.close()
