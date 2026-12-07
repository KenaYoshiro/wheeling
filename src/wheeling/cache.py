"""On-disk HTTP cache for search and registry lookups.

Registry metadata and search results change slowly, while GitHub's search rate limit is tight
(about 10 requests a minute without a token). Caching successful GET responses for about a day
makes a second run of the same plan nearly free and keeps benchmark runs fast.

What is cached: GET responses with status 200 or 404. A 404 matters too: it is how wheeling
learns that a package name suggested by an LLM does not exist. Errors (403, 429, 5xx) are
never cached, so a rate-limited run doesn't poison later runs.

Not cached in the key or the store: the Authorization header. Every source we call returns the
same public data with or without a token.

Configure with environment variables:
    WHEELING_CACHE_DIR   where the SQLite file lives (default: $XDG_CACHE_HOME/wheeling or ~/.cache/wheeling)
    WHEELING_NO_CACHE=1  turn the cache off
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path

import httpx

DEFAULT_TTL = 24 * 60 * 60  # seconds
CACHEABLE_STATUS = {200, 404}
# Headers describing the wire encoding no longer apply once the body is stored decoded.
_DROP_HEADERS = {"content-encoding", "content-length", "transfer-encoding", "connection"}


def cache_disabled() -> bool:
    return os.getenv("WHEELING_NO_CACHE", "").lower() in {"1", "true", "yes"}


def default_cache_path() -> Path:
    if d := os.getenv("WHEELING_CACHE_DIR"):
        return Path(d) / "http.sqlite"
    base = Path(os.getenv("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "wheeling" / "http.sqlite"


class HttpCache:
    """A tiny key-value store of HTTP responses in SQLite."""

    def __init__(self, path: Path | None = None, ttl: float = DEFAULT_TTL):
        self.path = path or default_cache_path()
        self.ttl = ttl
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.path)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS responses ("
            " key TEXT PRIMARY KEY, stored_at REAL NOT NULL,"
            " status INTEGER NOT NULL, headers TEXT NOT NULL, body BLOB NOT NULL)"
        )
        self._db.commit()

    @staticmethod
    def key(request: httpx.Request) -> str:
        accept = request.headers.get("accept", "")
        return hashlib.sha256(f"{request.method} {request.url} {accept}".encode()).hexdigest()

    def get(self, request: httpx.Request) -> httpx.Response | None:
        row = self._db.execute(
            "SELECT stored_at, status, headers, body FROM responses WHERE key = ?", (self.key(request),)
        ).fetchone()
        if row is None or time.time() - row[0] > self.ttl:
            return None
        return httpx.Response(row[1], headers=json.loads(row[2]), content=row[3], request=request,
                              extensions={"wheeling_cache": "hit"})

    def put(self, request: httpx.Request, status: int, headers: httpx.Headers, body: bytes) -> None:
        kept = [(k, v) for k, v in headers.multi_items() if k.lower() not in _DROP_HEADERS]
        self._db.execute(
            "INSERT OR REPLACE INTO responses VALUES (?, ?, ?, ?, ?)",
            (self.key(request), time.time(), status, json.dumps(kept), body),
        )
        self._db.commit()

    def clear(self) -> int:
        n = self._db.execute("DELETE FROM responses").rowcount
        self._db.commit()
        return n

    def close(self) -> None:
        self._db.close()


class CachingTransport(httpx.AsyncBaseTransport):
    """Wraps another transport and serves cacheable GET requests from an HttpCache."""

    def __init__(self, cache: HttpCache, transport: httpx.AsyncBaseTransport | None = None):
        self.cache = cache
        self.transport = transport or httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.method != "GET":
            return await self.transport.handle_async_request(request)
        if (hit := self.cache.get(request)) is not None:
            return hit

        response = await self.transport.handle_async_request(request)
        if response.status_code not in CACHEABLE_STATUS:
            return response
        try:
            body = await response.aread()  # decoded body
        finally:
            await response.aclose()
        self.cache.put(request, response.status_code, response.headers, body)
        headers = [(k, v) for k, v in response.headers.multi_items() if k.lower() not in _DROP_HEADERS]
        return httpx.Response(response.status_code, headers=headers, content=body, request=request,
                              extensions={"wheeling_cache": "miss"})

    async def aclose(self) -> None:
        await self.transport.aclose()
        self.cache.close()
