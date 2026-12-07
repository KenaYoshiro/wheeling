"""HTTP cache: hits, misses, expiry, what is (not) stored."""

import gzip
import json
import sqlite3

import httpx
import pytest

from wheeling.cache import CachingTransport, HttpCache, cache_disabled, default_cache_path
from wheeling.pipeline import make_client


class CountingTransport(httpx.AsyncBaseTransport):
    def __init__(self, response_factory):
        self.calls = 0
        self.factory = response_factory

    async def handle_async_request(self, request):
        self.calls += 1
        return self.factory(request)


@pytest.fixture
def cache(tmp_path):
    c = HttpCache(tmp_path / "http.sqlite")
    yield c
    c.close()


def client_with(cache, factory):
    inner = CountingTransport(factory)
    return httpx.AsyncClient(transport=CachingTransport(cache, inner)), inner


async def test_second_request_served_from_cache(cache):
    client, inner = client_with(cache, lambda r: httpx.Response(200, json={"n": 1}))
    async with client:
        first = await client.get("https://pypi.org/pypi/rq/json")
        second = await client.get("https://pypi.org/pypi/rq/json")
    assert inner.calls == 1
    assert first.json() == second.json() == {"n": 1}
    assert first.extensions["wheeling_cache"] == "miss" and second.extensions["wheeling_cache"] == "hit"


async def test_query_params_and_accept_header_are_part_of_the_key(cache):
    client, inner = client_with(cache, lambda r: httpx.Response(200, text=str(r.url)))
    async with client:
        await client.get("https://x.test/search", params={"q": "a"})
        await client.get("https://x.test/search", params={"q": "b"})
        await client.get("https://x.test/search", params={"q": "a"}, headers={"Accept": "application/x"})
        await client.get("https://x.test/search", params={"q": "a"})
    assert inner.calls == 3


async def test_404_is_cached(cache):
    client, inner = client_with(cache, lambda r: httpx.Response(404))
    async with client:
        await client.get("https://pypi.org/pypi/invented/json")
        r = await client.get("https://pypi.org/pypi/invented/json")
    assert inner.calls == 1 and r.status_code == 404


@pytest.mark.parametrize("status", [403, 429, 500, 502])
async def test_errors_are_never_cached(cache, status):
    client, inner = client_with(cache, lambda r: httpx.Response(status))
    async with client:
        await client.get("https://api.github.com/search/repositories")
        await client.get("https://api.github.com/search/repositories")
    assert inner.calls == 2


async def test_non_get_requests_bypass_cache(cache):
    client, inner = client_with(cache, lambda r: httpx.Response(200))
    async with client:
        await client.post("https://x.test/a")
        await client.post("https://x.test/a")
    assert inner.calls == 2


async def test_expired_entries_are_refetched(tmp_path):
    cache = HttpCache(tmp_path / "c.sqlite", ttl=0)
    client, inner = client_with(cache, lambda r: httpx.Response(200))
    async with client:
        await client.get("https://x.test/a")
        await client.get("https://x.test/a")
    assert inner.calls == 2


async def test_gzip_body_stored_decoded(cache):
    payload = json.dumps({"ok": True}).encode()

    def gz(request):
        return httpx.Response(200, headers={"Content-Encoding": "gzip"}, content=gzip.compress(payload))

    client, _ = client_with(cache, gz)
    async with client:
        first = await client.get("https://x.test/gz")
        second = await client.get("https://x.test/gz")
    assert first.json() == second.json() == {"ok": True}
    assert "content-encoding" not in second.headers


async def test_authorization_header_is_not_stored(cache):
    client, _ = client_with(cache, lambda r: httpx.Response(200, headers={"X-Echo": "1"}))
    async with client:
        await client.get("https://api.github.com/x", headers={"Authorization": "Bearer secret-token"})
    db = sqlite3.connect(cache.path)
    dump = "\n".join(str(row) for row in db.execute("SELECT * FROM responses"))
    db.close()
    assert "secret-token" not in dump


async def test_clear(cache):
    client, inner = client_with(cache, lambda r: httpx.Response(200))
    async with client:
        await client.get("https://x.test/a")
        assert cache.clear() == 1
        await client.get("https://x.test/a")
    assert inner.calls == 2


def test_cache_path_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("WHEELING_CACHE_DIR", str(tmp_path / "here"))
    assert default_cache_path() == tmp_path / "here" / "http.sqlite"
    monkeypatch.delenv("WHEELING_CACHE_DIR")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    assert default_cache_path() == tmp_path / "xdg" / "wheeling" / "http.sqlite"


async def test_make_client_respects_switches(monkeypatch):
    monkeypatch.setenv("WHEELING_NO_CACHE", "1")
    assert cache_disabled()
    async with make_client() as c:
        assert not isinstance(c._transport, CachingTransport)

    monkeypatch.setenv("WHEELING_NO_CACHE", "0")
    async with make_client(use_cache=False) as c:
        assert not isinstance(c._transport, CachingTransport)
    async with make_client() as c:
        assert isinstance(c._transport, CachingTransport)
