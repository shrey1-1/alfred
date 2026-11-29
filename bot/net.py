"""HTTP session for fetching user-supplied URLs (emoji, sticker and icon images).

Blocks requests to private, loopback, link-local and reserved addresses on every
hop, including redirects and hostnames that resolve to them, and caps response
bodies, so a URL can't reach squall, Postgres or the cloud metadata service.
"""

import ipaddress
import socket

import aiohttp
from aiohttp.abc import AbstractResolver

MAX_BODY = 25 * 1024 * 1024


class BlockedAddress(aiohttp.ClientError):
    pass


def _public(ip: str) -> bool:
    return ipaddress.ip_address(ip).is_global


class PublicResolver(AbstractResolver):
    def __init__(self):
        self._inner = aiohttp.ThreadedResolver()

    async def resolve(self, host: str, port: int = 0, family: int = socket.AF_INET):
        results = await self._inner.resolve(host, port, family)
        if not results or not all(_public(r["host"]) for r in results):
            raise BlockedAddress(f"{host} resolves to a non-public address")
        return results

    async def close(self) -> None:
        await self._inner.close()


async def _check_literal(session, ctx, params) -> None:
    host = params.url.host or ""
    if params.url.scheme not in ("http", "https"):
        raise BlockedAddress(f"scheme {params.url.scheme!r} not allowed")
    try:
        literal = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return  # a hostname: the resolver checks it
    if not literal.is_global:
        raise BlockedAddress(f"{host} is not a public address")


class CappedResponse(aiohttp.ClientResponse):
    async def read(self) -> bytes:
        if self._body is None:
            if self.content_length and self.content_length > MAX_BODY:
                raise BlockedAddress("response too large")
            chunks, size = [], 0
            async for chunk in self.content.iter_chunked(64 * 1024):
                size += len(chunk)
                if size > MAX_BODY:
                    raise BlockedAddress("response too large")
                chunks.append(chunk)
            self._body = b"".join(chunks)
        return self._body


def public_session() -> aiohttp.ClientSession:
    trace = aiohttp.TraceConfig()
    trace.on_request_start.append(_check_literal)  # runs for every redirect hop too
    return aiohttp.ClientSession(
        connector=aiohttp.TCPConnector(resolver=PublicResolver()),
        trace_configs=[trace],
        response_class=CappedResponse,
        # Count raw bytes: no transparent decompression that could expand past MAX_BODY.
        auto_decompress=False,
        headers={"Accept-Encoding": "identity"},
        timeout=aiohttp.ClientTimeout(total=20),
    )
