"""A small proxy on this PC that all of the hidden browser's traffic goes through.

Playwright can check the requests a page makes, but not where a redirect or a WebSocket goes.
Here every connection passes: the proxy looks up the address itself and connects only to what
resolve() allowed, so a website can't lead the browser to the router or to this PC.
"""
import asyncio
from urllib.parse import urlsplit

HEAD_SECS = 30
CONNECT_SECS = 15
REFUSED = b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
NO_ANSWER = b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
TUNNEL_OPEN = b"HTTP/1.1 200 Connection established\r\n\r\n"


async def copy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()
    if writer.can_write_eof():
        writer.write_eof()


class FilterProxy:
    """resolve(url) gives the addresses a connection may go to, or [] when it isn't allowed."""

    def __init__(self, resolve):
        self.resolve = resolve
        self.server: asyncio.Server | None = None
        self.connections: set[asyncio.Task] = set()

    async def start(self) -> str:
        """Returns the proxy's address for the browser."""
        self.server = await asyncio.start_server(self.serve, "127.0.0.1", 0, limit=256 * 1024)
        return f"http://127.0.0.1:{self.server.sockets[0].getsockname()[1]}"

    def stop(self):
        if self.server:
            self.server.close()
        for task in list(self.connections):
            task.cancel()

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        task = asyncio.current_task()
        self.connections.add(task)
        out = None
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), HEAD_SECS)
            first, _, headers = head.partition(b"\r\n")
            method, target, version = first.decode("latin-1").split(" ")
            url = f"https://{target}" if method == "CONNECT" else target
            parts = urlsplit(url)
            addresses = await self.resolve(url)
            if not addresses:
                writer.write(REFUSED)
                return
            port = parts.port or (443 if parts.scheme == "https" else 80)
            from_server, out = await self.connect(addresses, port)
            if method == "CONNECT":
                writer.write(TUNNEL_OPEN)
            else:
                # One request per connection: the next one may be for another website.
                path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
                kept = [line for line in headers.split(b"\r\n") if line and not line.lower().startswith(
                    (b"connection:", b"proxy-"))]
                out.write(b"\r\n".join([f"{method} {path} {version}".encode("latin-1"), *kept,
                                        b"Connection: close", b"", b""]))
            await asyncio.gather(copy(reader, out), copy(from_server, writer))
        except (OSError, TimeoutError, ValueError, asyncio.IncompleteReadError,
                asyncio.LimitOverrunError):
            if out is None:
                writer.write(NO_ANSWER)
        except asyncio.CancelledError:
            pass  # the browser closed
        finally:
            self.connections.discard(task)
            for one in (out, writer):
                if one:
                    one.close()

    @staticmethod
    async def connect(addresses: list[str], port: int):
        problem = OSError("no address")
        for address in addresses:
            try:
                return await asyncio.wait_for(asyncio.open_connection(address, port), CONNECT_SECS)
            except (OSError, TimeoutError) as error:
                problem = error
        raise problem
