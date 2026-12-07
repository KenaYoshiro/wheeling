from __future__ import annotations

import logging
import os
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

    def _headers(self) -> dict[str, str]:
        h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        return h

    async def search(self, component: Component, stack: str, limit: int = 5) -> list[Candidate]:
        q = f"{query_terms(component)} archived:false fork:false"
        if lang := STACK_LANGUAGE.get(stack.lower()):
            q += f" language:{lang}"
        try:
            r = await self.client.get(f"{API}/search/repositories", headers=self._headers(),
                                      params={"q": q, "per_page": limit})
            if r.status_code == 403 and "rate limit" in r.text.lower():
                log.warning("GitHub rate limit hit; set GITHUB_TOKEN to raise it")
                return []
            r.raise_for_status()
        except httpx.HTTPError as e:
            log.warning("GitHub search failed for %s: %s", component.id, e)
            return []

        out = []
        for rank, item in enumerate(r.json().get("items", [])):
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
        return out


def _dt(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None
