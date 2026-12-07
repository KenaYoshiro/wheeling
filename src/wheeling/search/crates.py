"""crates.io, the Rust registry (task 3.1).

crates.io has a search API, and every published version declares its licence as an SPDX
expression. Search hits don't carry the licence, so each hit's newest stable version is looked up
too. crates.io asks API clients for a descriptive User-Agent (it refuses requests without one) and
to go easy on it, so requests are made at most ``CONCURRENCY`` at a time.

Names suggested during decomposition are verified against the registry like PyPI and npm ones.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from urllib.parse import quote

import httpx

from wheeling.models import Candidate, Component, Source
from wheeling.search.base import query_terms

log = logging.getLogger(__name__)
API = "https://crates.io/api/v1"
CONCURRENCY = 2


def _dt(s: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None
    except ValueError:
        return None


def crate_url(name: str) -> str:
    return f"{API}/crates/{quote(name, safe='')}"


def crate_version(crate: dict) -> str | None:
    """The version a user would get: the newest stable release, else the newest of any kind."""
    return crate.get("max_stable_version") or crate.get("default_version") or crate.get("max_version")


def crate_license(data: dict, version: str | None) -> str | None:
    """The licence of ``version`` in a ``/crates/{name}`` response (its ``versions`` list)."""
    for v in data.get("versions") or []:
        if v.get("num") == version:
            return v.get("license")
    return None


def _same(a: str, b: str) -> bool:
    """crates.io treats - and _ as the same character in names."""
    return a.replace("-", "_").lower() == b.replace("-", "_").lower()


class CratesSearch:
    name = "crates"

    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.issues: list[str] = []
        self._sem = asyncio.Semaphore(CONCURRENCY)

    async def search(self, component: Component, stack: str, limit: int = 5) -> list[Candidate]:
        if stack.lower() != "rust":
            return []
        try:
            r = await self._get(f"{API}/crates", params={"q": query_terms(component), "per_page": limit})
            r.raise_for_status()
            hits = [c for c in r.json().get("crates", []) if isinstance(c, dict) and c.get("name")]
        except (httpx.HTTPError, ValueError, AttributeError) as e:
            log.warning("crates.io search failed for %s: %s", component.id, e)
            self.issues.append(f"crates.io search failed for '{component.id}' ({type(e).__name__}), "
                               "so it has no crates.io results.")
            hits = []
        # Suggested names go first, in their order (verified against the registry unless the search
        # found them too), then the other search hits.
        names = list(dict.fromkeys(component.suggested_packages[:limit]))
        found = {n: next((h for h in hits if _same(n, h["name"])), None) for n in names}
        looked_up = await asyncio.gather(*(self._lookup(n) for n in names if found[n] is None))
        fetched = iter(looked_up)
        first = [found[n] or next(fetched) for n in names]
        first = [c for c in first if c]
        hits = first + [h for h in hits if all(h is not c for c in first)]
        licences = await asyncio.gather(*(self._licence(c) for c in hits))
        return [self._candidate(c, lic, rank) for rank, (c, lic) in enumerate(zip(hits, licences, strict=True))]

    async def _get(self, url: str, **kw) -> httpx.Response:
        async with self._sem:
            return await self.client.get(url, **kw)

    async def _lookup(self, name: str) -> dict | None:
        """A suggested crate, in the shape of a search hit, with its versions attached."""
        try:
            r = await self._get(crate_url(name))
            if r.status_code == 404:
                log.info("Suggested crate %r does not exist; dropped", name)
                return None
            r.raise_for_status()
            data = r.json()
            crate = dict(data["crate"])
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            log.warning("crates.io lookup failed for %s: %s", name, e)
            self.issues.append(f"crates.io lookup failed for '{name}' ({type(e).__name__}), "
                               "so it couldn't be checked.")
            return None
        crate["_license"] = crate_license(data, crate_version(crate))
        return crate

    async def _licence(self, crate: dict) -> str | None:
        if "_license" in crate:
            return crate["_license"]
        version = crate_version(crate)
        if not version:
            return None
        try:
            r = await self._get(f"{crate_url(crate['name'])}/{quote(version, safe='')}")
            return (r.json().get("version") or {}).get("license") if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError, AttributeError):
            return None   # unknown licence: the plan says so

    @staticmethod
    def _candidate(crate: dict, licence: str | None, rank: int) -> Candidate:
        name = crate["name"]
        recent = crate.get("recent_downloads")     # the last 90 days
        repository = crate.get("repository") or None
        return Candidate(
            source=Source.CRATES, name=name, url=repository or f"https://crates.io/crates/{name}",
            description=(crate.get("description") or "").strip(), license_raw=licence, repository=repository,
            monthly_downloads=recent // 3 if isinstance(recent, int) else None,
            last_activity=_dt(crate.get("updated_at")), is_package=True,
            latest_version=crate_version(crate), search_rank=rank,
        )
