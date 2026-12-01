"""One way to call a provider over HTTP with a ceiling on how much we will read back.

A customer's own endpoint is not trusted to be well behaved: a broken or hostile one could stream an endless body. We read at
most `MAX_RESPONSE_BYTES` and then give up. Redirects are never followed (the caller sets that on the client)."""

from __future__ import annotations

import json
from dataclasses import dataclass

import httpx

from .types import ProviderError

MAX_RESPONSE_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class Limited:
    status_code: int
    body: bytes

    def json(self):
        return json.loads(self.body)


async def _read(r: httpx.Response, limit: int) -> Limited:
    declared = r.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise ProviderError("the response was too large")
    chunks: list[bytes] = []
    size = 0
    async for part in r.aiter_bytes():
        size += len(part)
        if size > limit:
            raise ProviderError("the response was too large")
        chunks.append(part)
    return Limited(r.status_code, b"".join(chunks))


async def post_limited(
    client: httpx.AsyncClient,
    url: str,
    *,
    headers: dict,
    body: dict,
    limit: int = MAX_RESPONSE_BYTES,
) -> Limited:
    async with client.stream("POST", url, headers=headers, json=body) as r:
        return await _read(r, limit)


async def get_limited(
    client: httpx.AsyncClient, url: str, *, headers: dict, limit: int = MAX_RESPONSE_BYTES
) -> Limited:
    async with client.stream("GET", url, headers=headers) as r:
        return await _read(r, limit)
