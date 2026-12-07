from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime

import httpx

from wheeling.models import Candidate, Component, RepoInfo, Source
from wheeling.search.base import STACK_LANGUAGE, query_terms

log = logging.getLogger(__name__)
API = "https://api.github.com"


class GitHubSearch:
    """Repository search via the GitHub REST API.

    Unauthenticated: ~10 search requests/minute. Set GITHUB_TOKEN (or GH_TOKEN)
    for ~30/minute. Archived repos and forks are excluded in the query.
    """

    name = "github"

    def __init__(self, client: httpx.AsyncClient, token: str | None = None):
        self.client = client
        self.token = token or os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
        self.issues: list[str] = []
        self._limited_until = 0.0  # after a rate-limit response, skip GitHub until this time
        self._searches: dict[tuple, asyncio.Task[list[Candidate]]] = {}

    def _headers(self) -> dict[str, str]:
        return _headers(self.token)

    async def search(self, component: Component, stack: str, limit: int = 5) -> list[Candidate]:
        """Remembered for the run, so other providers that build on GitHub's results (Go) share the
        request."""
        q = f"{query_terms(component)} archived:false fork:false"
        if lang := STACK_LANGUAGE.get(stack.lower()):
            q += f" language:{lang}"
        key = (component.id, q, limit)
        if key not in self._searches:
            self._searches[key] = asyncio.ensure_future(self._search(component, q, limit))
        return list(await self._searches[key])

    async def _search(self, component: Component, q: str, limit: int) -> list[Candidate]:
        if time.time() < self._limited_until:
            self._rate_limited(component)
            return []
        try:
            r = await self.client.get(f"{API}/search/repositories", headers=self._headers(),
                                      params={"q": q, "per_page": limit})
        except httpx.HTTPError as e:
            return self._failed(component, type(e).__name__)
        if _is_rate_limited(r):
            wait = _wait_seconds(r)
            self._limited_until = time.time() + (wait if wait is not None else 60)
            log.warning("GitHub rate limit hit while searching for %s; %s%s", component.id, _retry_hint(wait),
                        self._token_hint())
            self._rate_limited(component)
            return []
        if r.status_code == 422:
            log.warning("GitHub rejected the search query for %s (%r): %s", component.id, q, _message(r))
            return self._failed(component, "query rejected", logged=True)
        if r.status_code != 200:
            return self._failed(component, f"HTTP {r.status_code} {_message(r)}".strip())
        try:
            items = r.json().get("items", [])
        except (ValueError, AttributeError):
            return self._failed(component, "invalid JSON")

        out = []
        for rank, item in enumerate(items):
            try:
                lic = (item.get("license") or {}).get("spdx_id")
                out.append(Candidate(
                    source=Source.GITHUB,
                    name=item["full_name"],
                    url=item["html_url"],
                    description=item.get("description") or "",
                    license_raw=None if lic in (None, "NOASSERTION") else lic,
                    stars=item.get("stargazers_count"),
                    open_issues=item.get("open_issues_count"),
                    last_activity=_dt(item.get("pushed_at")),
                    archived=item.get("archived", False),
                    is_package=False,
                    search_rank=rank,
                ))
            except (KeyError, TypeError, ValueError) as e:
                log.info("Skipping malformed GitHub result for %s: %s", component.id, e)
        return out

    def _token_hint(self) -> str:
        return "" if self.token else " Set GITHUB_TOKEN to raise the limit."

    def _rate_limited(self, component: Component) -> None:
        self.issues.append(f"GitHub search was rate-limited for '{component.id}', so it has no GitHub "
                           f"results.{self._token_hint()}")

    def _failed(self, component: Component, reason: str, logged: bool = False) -> list[Candidate]:
        if not logged:
            log.warning("GitHub search failed for %s: %s", component.id, reason)
        self.issues.append(f"GitHub search failed for '{component.id}' ({reason}), so it has no GitHub results.")
        return []


class RepoLookup:
    """Facts about a repository from GET /repos/{owner}/{repo}: the licence GitHub detects in its
    LICENSE file, whether it's archived, its last push, stars and open issues.

    One request per repository, remembered for the run. Uses GitHub's core API (60 requests/hour
    without a token, 5,000 with one), separate from the search limit. Never raises: failures go to
    ``issues``.
    """

    def __init__(self, client: httpx.AsyncClient, token: str | None = None):
        self.client = client
        self.token = token or os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
        self.issues: list[str] = []
        self._limited_until = 0.0
        self._seen: dict[str, asyncio.Task[RepoInfo | None]] = {}

    async def repo(self, owner: str, name: str) -> RepoInfo | None:
        """The repository's facts, or None if it couldn't be read (missing, rate limit, error)."""
        key = f"{owner}/{name}".lower()
        if key not in self._seen:
            self._seen[key] = asyncio.ensure_future(self._fetch(owner, name))
        return await self._seen[key]

    async def license(self, owner: str, name: str) -> tuple[bool, str | None]:
        """(checked, spdx_id): spdx_id is None when the repository has no licence file, and
        "NOASSERTION" when it has one GitHub can't identify."""
        info = await self.repo(owner, name)
        return (False, None) if info is None else (True, info.license)

    async def _fetch(self, owner: str, name: str) -> RepoInfo | None:
        if time.time() < self._limited_until:
            return None
        try:
            r = await self.client.get(f"{API}/repos/{owner}/{name}", headers=_headers(self.token))
        except httpx.HTTPError as e:
            return self._failed(owner, name, type(e).__name__)
        if r.status_code == 404:
            log.info("GitHub repository %s/%s not found", owner, name)
            return None
        if _is_rate_limited(r):
            wait = _wait_seconds(r)
            self._limited_until = time.time() + (wait if wait is not None else 60)
            hint = "" if self.token else " Set GITHUB_TOKEN to raise the limit."
            self.issues.append("GitHub's API limit was reached, so some picks' repositories weren't checked "
                               f"(licence file, archived, recent activity).{hint}")
            return None
        if r.status_code != 200:
            return self._failed(owner, name, f"HTTP {r.status_code}")
        try:
            j = r.json()
            lic = j.get("license")
            return RepoInfo(full_name=j.get("full_name") or f"{owner}/{name}",
                            license=(lic.get("spdx_id") or "NOASSERTION") if isinstance(lic, dict) else None,
                            archived=bool(j.get("archived")), pushed_at=_dt(j.get("pushed_at")),
                            stars=j.get("stargazers_count"), open_issues=j.get("open_issues_count"))
        except (ValueError, AttributeError, TypeError):
            return self._failed(owner, name, "invalid JSON")

    def _failed(self, owner: str, name: str, reason: str) -> None:
        log.warning("GitHub repository lookup failed for %s/%s: %s", owner, name, reason)
        self.issues.append(f"Couldn't read the repository {owner}/{name} ({reason}), so its licence file and "
                           "activity weren't checked.")
        return None


class RepoFiles:
    """The files at a repository's root (GET /repos/{owner}/{repo}/contents), used to find its
    LICENSE and NOTICE files. One core-API request per repository; never raises."""

    def __init__(self, client: httpx.AsyncClient, token: str | None = None):
        self.client = client
        self.token = token or os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
        self.issues: list[str] = []
        self._limited_until = 0.0

    async def root(self, owner: str, name: str) -> list[dict] | None:
        """[{"name", "type", "download_url"}, …]; [] if the repository doesn't exist; None if the
        listing failed (rate limit, network)."""
        if time.time() < self._limited_until:
            return None
        try:
            r = await self.client.get(f"{API}/repos/{owner}/{name}/contents", headers=_headers(self.token))
        except httpx.HTTPError as e:
            log.warning("GitHub listing failed for %s/%s: %s", owner, name, e)
            return None
        if r.status_code == 404:
            return []
        if _is_rate_limited(r):
            wait = _wait_seconds(r)
            self._limited_until = time.time() + (wait if wait is not None else 60)
            hint = "" if self.token else " Set GITHUB_TOKEN to raise the limit."
            self.issues.append("GitHub's API limit was reached, so some licence files were looked for by "
                               f"common names only.{hint}")
            return None
        if r.status_code != 200:
            log.warning("GitHub listing failed for %s/%s: HTTP %s", owner, name, r.status_code)
            return None
        try:
            data = r.json()
        except ValueError:
            return None
        return [f for f in data if isinstance(f, dict)] if isinstance(data, list) else []


def _headers(token: str | None) -> dict[str, str]:
    h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def _is_rate_limited(r: httpx.Response) -> bool:
    if r.status_code == 429:
        return True
    if r.status_code != 403:
        return False
    return (r.headers.get("x-ratelimit-remaining") == "0" or "retry-after" in r.headers
            or "rate limit" in r.text.lower())


def _wait_seconds(r: httpx.Response) -> int | None:
    """Seconds until GitHub accepts requests again, from Retry-After or X-RateLimit-Reset."""
    try:
        if after := r.headers.get("retry-after"):
            return max(0, int(after))
        if reset := r.headers.get("x-ratelimit-reset"):
            return max(0, int(reset) - int(time.time()))
    except ValueError:
        pass
    return None


def _retry_hint(wait: int | None) -> str:
    return "try again in a minute." if wait is None else f"the limit resets in {wait} s."


def _message(r: httpx.Response) -> str:
    try:
        return str(r.json().get("message", ""))
    except (ValueError, AttributeError):
        return r.text[:200]


def _dt(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None
