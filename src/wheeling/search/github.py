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
        h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        return h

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
