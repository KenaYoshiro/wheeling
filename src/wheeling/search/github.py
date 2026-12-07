from __future__ import annotations

import logging
import os
import time
from datetime import datetime

import httpx

from wheeling.models import Candidate, Component, Source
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

    def _headers(self) -> dict[str, str]:
        return _headers(self.token)

    async def search(self, component: Component, stack: str, limit: int = 5) -> list[Candidate]:
        q = f"{query_terms(component)} archived:false fork:false"
        if lang := STACK_LANGUAGE.get(stack.lower()):
            q += f" language:{lang}"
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


class RepoLicenseLookup:
    """Which licence GitHub detects in a repository's LICENSE file (GET /repos/{owner}/{repo}/license).

    Uses GitHub's core API (60 requests/hour without a token, 5,000 with one), separate from the
    search limit. Like the search providers it never raises: failures go to ``issues``.
    """

    def __init__(self, client: httpx.AsyncClient, token: str | None = None):
        self.client = client
        self.token = token or os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
        self.issues: list[str] = []
        self._limited_until = 0.0

    async def license(self, owner: str, name: str) -> tuple[bool, str | None]:
        """(checked, spdx_id). spdx_id is None when the repository has no licence file, and
        "NOASSERTION" when it has one GitHub can't identify. checked is False if the lookup failed."""
        if time.time() < self._limited_until:
            return False, None
        try:
            r = await self.client.get(f"{API}/repos/{owner}/{name}/license", headers=_headers(self.token))
        except httpx.HTTPError as e:
            return self._failed(owner, name, type(e).__name__)
        if r.status_code == 404:
            return True, None
        if _is_rate_limited(r):
            wait = _wait_seconds(r)
            self._limited_until = time.time() + (wait if wait is not None else 60)
            hint = "" if self.token else " Set GITHUB_TOKEN to raise the limit."
            self.issues.append("GitHub's API limit was reached, so some picks' repository licences weren't "
                               f"compared with their registry licence.{hint}")
            return False, None
        if r.status_code != 200:
            return self._failed(owner, name, f"HTTP {r.status_code}")
        try:
            return True, (r.json().get("license") or {}).get("spdx_id") or "NOASSERTION"
        except (ValueError, AttributeError):
            return self._failed(owner, name, "invalid JSON")

    def _failed(self, owner: str, name: str, reason: str) -> tuple[bool, None]:
        log.warning("GitHub licence lookup failed for %s/%s: %s", owner, name, reason)
        self.issues.append(f"Couldn't read the repository licence of {owner}/{name} ({reason}), so it wasn't "
                           "compared with the registry licence.")
        return False, None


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
