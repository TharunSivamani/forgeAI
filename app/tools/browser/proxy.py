"""
A loopback forward proxy that enforces the browser's destination rules.

Playwright request interception does not see redirect hops, so the check has to
happen where connections are opened. The proxy connects to the address it
checked, which also covers DNS answers that change between lookups.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

BLOCKED_HEADER = "x-forge-blocked"
_HOP_HEADERS = ("connection:", "proxy-connection:", "keep-alive:")


async def public_addresses(host: str, port: int) -> list[str]:
    """The addresses for a host, or ValueError if any of them is not public."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError(f"Cannot resolve host: {host}") from exc
    addresses = [info[4][0] for info in infos]
    for address in addresses:
        if not ipaddress.ip_address(address.split("%")[0]).is_global:
            raise ValueError(
                f"Blocked non-public address for host {host}. "
                "Set BROWSER_ALLOW_PRIVATE=true to allow it."
            )
    return addresses


async def _connect(addresses: list[str], port: int):
    error: OSError = OSError("no address")
    for address in addresses:
        try:
            return await asyncio.open_connection(address, port)
        except OSError as exc:
            error = exc
    raise error


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    while chunk := await reader.read(65536):
        writer.write(chunk)
        await writer.drain()


def _reply(writer: asyncio.StreamWriter, status: str, *headers: str) -> None:
    lines = [f"HTTP/1.1 {status}", *headers, "Content-Length: 0", "Connection: close"]
    writer.write(("\r\n".join(lines) + "\r\n\r\n").encode())


class GuardProxy:
    def __init__(self, resolve: Callable[[str, int], Awaitable[list[str]]] = public_addresses):
        self._resolve = resolve
        self._tasks: set[asyncio.Task] = set()
        self.blocked: list[str] = []
        self.url = ""

    async def __aenter__(self) -> GuardProxy:
        self._server = await asyncio.start_server(self._accept, "127.0.0.1", 0)
        self.url = f"http://127.0.0.1:{self._server.sockets[0].getsockname()[1]}"
        return self

    async def __aexit__(self, *_exc) -> None:
        self._server.close()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        self._tasks.add(task)
        try:
            await self._serve(reader, writer)
        except (OSError, ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass  # the browser sees a dropped connection
        finally:
            writer.close()
            self._tasks.discard(task)

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1")
        request_line, *headers = head[:-4].split("\r\n")
        method, target, version = request_line.split(" ", 2)
        tunnel = method == "CONNECT"
        url = urlsplit(f"//{target}" if tunnel else target)
        if not url.hostname or (not tunnel and url.scheme != "http"):
            _reply(writer, "400 Bad Request")
            return
        port = url.port or (443 if tunnel else 80)

        try:
            addresses = await self._resolve(url.hostname, port)
        except ValueError:
            self.blocked.append(url.hostname)
            _reply(writer, "403 Forbidden", f"{BLOCKED_HEADER}: 1")
            return
        try:
            upstream_reader, upstream_writer = await _connect(addresses, port)
        except OSError:
            _reply(writer, "502 Bad Gateway")
            return

        try:
            if tunnel:
                writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            else:
                path = (url.path or "/") + (f"?{url.query}" if url.query else "")
                kept = [h for h in headers if not h.lower().startswith(_HOP_HEADERS)]
                lines = [f"{method} {path} {version}", *kept, "Connection: close"]
                upstream_writer.write(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1"))
            pipes = [
                asyncio.create_task(_pipe(reader, upstream_writer)),
                asyncio.create_task(_pipe(upstream_reader, writer)),
            ]
            try:
                await asyncio.wait(pipes, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for pipe in pipes:
                    pipe.cancel()
                await asyncio.gather(*pipes, return_exceptions=True)
        finally:
            upstream_writer.close()
