"""GitLab and Codeberg repository search (task 3.4).

Both are searched like GitHub: repositories to vendor or learn from, never packages. Forks,
mirrors and archived repositories are left out. Their results join GitHub's in the plan, and the
pipeline drops a repository found twice: on two forges, or as the source of a package in the results.

- **GitLab** (gitlab.com/api/v4/projects): the search matches one phrase, so the component's
  keywords are tried one at a time until one finds something. The licence comes from one request
  per hit (``?license=true``); when GitLab can't identify the file ("other"), the file is read.
  Set GITLAB_TOKEN to raise the anonymous limit (500 requests a minute).
- **Codeberg** (Forgejo, codeberg.org/api/v1/repos/search): matches names and descriptions. Its
  API reports no licence, so each hit's root is listed and its LICENSE file read. It has no
  language filter: hits whose main language doesn't match the stack are dropped. Codeberg turns
  searches away when busy (429); that is reported once per run, like a rate limit.

Never raises: failures go to ``issues``.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from datetime import datetime
from urllib.parse import quote

import httpx

from wheeling.licenses.detect import LICENSE_FILE, identify
from wheeling.models import Candidate, Component, Source
from wheeling.search.base import STACK_LANGUAGE

log = logging.getLogger(__name__)
GITLAB_API = "https://gitlab.com/api/v4"
CODEBERG_API = "https://codeberg.org/api/v1"
MAX_QUERIES = 2       # keyword phrases tried per component
CONCURRENCY = 3       # licence lookups at a time, per forge
LIMIT_WAIT = 60       # seconds to leave a forge alone after a rate limit
_MIRROR = re.compile(r"\bmirror(?:ed)?\b", re.I)


class _RateLimited(Exception):
    pass


def phrases(component: Component) -> list[str]:
    return [k for k in component.keywords if k.strip()][:MAX_QUERIES] or [component.name]


def _dt(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


class _ForgeSearch:
    name = ""
    label = ""
    refused = ""   # the warning when the forge turns searches away (once per run)

    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.issues: list[str] = []
        self._limited_until = 0.0
        self._sem = asyncio.Semaphore(CONCURRENCY)

    def _headers(self) -> dict[str, str]:
        return {}

    async def search(self, component: Component, stack: str, limit: int = 5) -> list[Candidate]:
        if time.time() < self._limited_until:
            return self._rate_limited(component)
        hits: list[dict] = []
        try:
            for phrase in phrases(component):
                hits = await self._find(phrase, stack, limit)
                if hits:
                    break
        except _RateLimited:
            self._limited_until = time.time() + LIMIT_WAIT
            return self._rate_limited(component)
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as e:
            log.warning("%s search failed for %s: %s", self.label, component.id, e)
            self.issues.append(f"{self.label} search failed for '{component.id}' ({type(e).__name__}), "
                               f"so it has no {self.label} results.")
            return []
        found = await asyncio.gather(*(self._candidate(h, rank) for rank, h in enumerate(hits[:limit])))
        return [c for c in found if c is not None]

    async def _json(self, url: str, params: dict | None = None):
        """The response's JSON; None for 404. Raises on anything else that isn't a 200."""
        r = await self.client.get(url, params=params, headers=self._headers())
        if r.status_code == 429:
            raise _RateLimited
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()

    async def _text(self, url: str) -> str | None:
        """A file's text, None if it can't be read. Never raises."""
        async with self._sem:
            try:
                r = await self.client.get(url, headers=self._headers(), follow_redirects=True)
            except httpx.HTTPError:
                return None
        return r.text if r.status_code == 200 else None

    def _rate_limited(self, component: Component) -> list[Candidate]:
        if self.refused not in self.issues:
            self.issues.append(self.refused)
        return []

    async def _find(self, phrase: str, stack: str, limit: int) -> list[dict]:
        raise NotImplementedError

    async def _candidate(self, hit: dict, rank: int) -> Candidate | None:
        raise NotImplementedError


class GitLabSearch(_ForgeSearch):
    name = "gitlab"
    label = "GitLab"
    refused = ("GitLab search was rate-limited, so some components have no GitLab results. Set GITLAB_TOKEN "
               "to raise the limit.")

    def __init__(self, client: httpx.AsyncClient, token: str | None = None):
        super().__init__(client)
        self.token = token or os.getenv("GITLAB_TOKEN")

    def _headers(self) -> dict[str, str]:
        return {"PRIVATE-TOKEN": self.token} if self.token else {}

    async def _find(self, phrase: str, stack: str, limit: int) -> list[dict]:
        params = {"search": phrase, "order_by": "star_count", "sort": "desc", "per_page": limit,
                  "archived": "false"}
        if lang := STACK_LANGUAGE.get(stack.lower()):
            params["with_programming_language"] = lang
        data = await self._json(f"{GITLAB_API}/projects", params)
        if not isinstance(data, list):
            return []
        return [p for p in data if isinstance(p, dict) and p.get("path_with_namespace") and p.get("web_url")
                and not p.get("forked_from_project") and not _MIRROR.search(p.get("description") or "")]

    async def _candidate(self, hit: dict, rank: int) -> Candidate | None:
        try:
            return Candidate(
                source=Source.GITLAB, name=hit["path_with_namespace"], url=hit["web_url"],
                description=hit.get("description") or "", license_raw=await self._licence(hit),
                stars=hit.get("star_count"), last_activity=_dt(hit.get("last_activity_at")),
                is_package=False, search_rank=rank)
        except (KeyError, TypeError, ValueError) as e:
            log.info("Skipping malformed GitLab result: %s", e)
            return None

    async def _licence(self, hit: dict) -> str | None:
        """GitLab's key for the licence file (mit, apache-2.0, …); the file read when it says "other"."""
        async with self._sem:
            try:
                project = await self._json(f"{GITLAB_API}/projects/{quote(hit['path_with_namespace'], safe='')}",
                                           {"license": "true"})
            except (httpx.HTTPError, ValueError, _RateLimited):
                return None
        if not isinstance(project, dict):
            return None
        key = (project.get("license") or {}).get("key")
        if key and key != "other":
            return key
        url = project.get("license_url")
        if key == "other" and isinstance(url, str) and "/-/blob/" in url:
            return identify(await self._text(url.replace("/-/blob/", "/-/raw/", 1)))
        return None


class CodebergSearch(_ForgeSearch):
    name = "codeberg"
    label = "Codeberg"
    refused = "Codeberg turned searches away (it does when busy), so some components have no Codeberg results."

    async def _find(self, phrase: str, stack: str, limit: int) -> list[dict]:
        lang = STACK_LANGUAGE.get(stack.lower())
        params = {"q": phrase, "includeDesc": "true", "sort": "stars", "order": "desc", "mode": "source",
                  "archived": "false", "limit": min(50, limit * 4 if lang else limit)}
        data = await self._json(f"{CODEBERG_API}/repos/search", params)
        repos = (data or {}).get("data") if isinstance(data, dict) else None
        if not isinstance(repos, list):
            return []
        return [r for r in repos if isinstance(r, dict) and r.get("full_name") and r.get("html_url")
                and not (r.get("fork") or r.get("mirror") or r.get("archived") or r.get("empty"))
                and (lang is None or (r.get("language") or "").lower() == lang.lower())]

    async def _candidate(self, hit: dict, rank: int) -> Candidate | None:
        try:
            return Candidate(
                source=Source.CODEBERG, name=hit["full_name"], url=hit["html_url"],
                description=hit.get("description") or "", license_raw=await self._licence(hit["full_name"]),
                stars=hit.get("stars_count"), open_issues=hit.get("open_issues_count"),
                last_activity=_dt(hit.get("updated_at")), is_package=False, search_rank=rank)
        except (KeyError, TypeError, ValueError) as e:
            log.info("Skipping malformed Codeberg result: %s", e)
            return None

    async def _licence(self, full_name: str) -> str | None:
        """The licence of the first LICENSE/COPYING file at the root, recognised from its text."""
        async with self._sem:
            try:
                root = await self._json(f"{CODEBERG_API}/repos/{full_name}/contents")
            except (httpx.HTTPError, ValueError, _RateLimited):
                return None
        files = sorted((f["name"], f["download_url"]) for f in root or [] if isinstance(f, dict)
                       and f.get("type") == "file" and isinstance(f.get("name"), str) and f.get("download_url")
                       and LICENSE_FILE.match(f["name"])) if isinstance(root, list) else []
        for _, url in files[:2]:
            if spdx := identify(await self._text(url)):
                return spdx
        return None
