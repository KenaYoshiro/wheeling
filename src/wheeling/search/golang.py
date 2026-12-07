"""Go modules (task 3.2).

Go has no registry search API, so candidates come from GitHub's search with ``language:Go`` (the
same request the GitHub provider makes, shared with it). Each repository whose ``go.mod`` names a
module that proxy.golang.org serves becomes a Go module candidate, which you'd add with
``go get`` (depend) rather than copy (vendor). The licence comes from deps.dev, else from the
GitHub repository. Go has no download counts: stars stand in for adoption.

Suggested modules are verified against proxy.golang.org. Full module paths
(``github.com/spf13/cobra``) are looked up directly; a bare name (``cobra``) only counts if a
search hit has that repository name.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime
from urllib.parse import quote

import httpx

from wheeling.licenses.repo import github_repo
from wheeling.models import Candidate, Component, Source
from wheeling.search.github import GitHubSearch

log = logging.getLogger(__name__)
PROXY = "https://proxy.golang.org"
DEPS_DEV = "https://api.deps.dev"
RAW = "https://raw.githubusercontent.com"
_MODULE_LINE = re.compile(r"^\s*module\s+\"?([^\s\"]+)\"?", re.M)


def escape(path: str) -> str:
    """proxy.golang.org's case encoding: each capital letter becomes ! and its lower case."""
    return re.sub(r"[A-Z]", lambda m: "!" + m.group().lower(), path)


def is_module_path(name: str) -> bool:
    """A full module path starts with a domain (github.com/…, go.uber.org/…, gopkg.in/…)."""
    return "." in name.split("/", 1)[0] and "/" in name


def module_of(go_mod: str) -> str | None:
    m = _MODULE_LINE.search(go_mod)
    return m.group(1) if m else None


def requirements(go_mod: str) -> list[tuple[str, str, bool]]:
    """(module, version, direct) for each ``require`` in a go.mod; ``// indirect`` ones are not direct.
    Since Go 1.17 go.mod lists every module the build needs, indirect ones included."""
    out, block = [], False
    for raw in go_mod.splitlines():
        line, _, comment = raw.partition("//")
        line = line.strip()
        if block:
            if line == ")":
                block = False
                continue
            parts = line.split()
        elif line.startswith("require"):
            rest = line[len("require"):].strip()
            if rest == "(":
                block = True
                continue
            parts = rest.split()
        else:
            continue
        if len(parts) >= 2:
            out.append((parts[0].strip('"'), parts[1], "indirect" not in comment))
    return out


def _dt(s: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None
    except ValueError:
        return None


def repo_url(module: str) -> str | None:
    """The GitHub repository of a github.com module path (major-version suffixes dropped)."""
    gh = github_repo(f"https://{module}") if module.startswith("github.com/") else None
    return f"https://github.com/{gh[0]}/{gh[1]}" if gh else None


class GoProxy:
    """proxy.golang.org and deps.dev lookups for one module. Returns None on any failure."""

    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    async def latest(self, module: str) -> tuple[str, datetime | None, str | None] | None:
        """(version, time, GitHub repository) of the module's latest release; None if the proxy doesn't
        serve it. The repository comes from the proxy's record of where it fetched the release."""
        r = await self.client.get(f"{PROXY}/{escape(module)}/@latest")
        if r.status_code in (404, 410):
            return None
        r.raise_for_status()
        data = r.json()
        origin = (data.get("Origin") or {}).get("URL")
        return data["Version"], _dt(data.get("Time")), origin if github_repo(origin) else None

    async def go_mod(self, module: str, version: str) -> str | None:
        r = await self.client.get(f"{PROXY}/{escape(module)}/@v/{escape(version)}.mod")
        return r.text if r.status_code == 200 else None

    async def licence(self, module: str, version: str) -> str | None:
        """The licence deps.dev found in the module's source, as one expression."""
        try:
            r = await self.client.get(f"{DEPS_DEV}/v3/systems/go/packages/{quote(module, safe='')}"
                                      f"/versions/{quote(version, safe='')}")
            lics = (r.json().get("licenses") or []) if r.status_code == 200 else []
        except (httpx.HTTPError, ValueError, AttributeError):
            return None
        lics = [x for x in lics if x != "non-standard"]
        return " AND ".join(f"({x})" if " " in x else x for x in lics) or None


    async def project(self, repository: str | None) -> dict:
        """deps.dev's copy of a GitHub project's facts (stars, open issues, licence, description)."""
        gh = github_repo(repository)
        if gh is None:
            return {}
        try:
            r = await self.client.get(f"{DEPS_DEV}/v3/projects/{quote(f'github.com/{gh[0]}/{gh[1]}', safe='')}")
            data = r.json() if r.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}


class GoSearch:
    name = "go"

    def __init__(self, client: httpx.AsyncClient, github: GitHubSearch | None = None):
        self.client = client
        self.github = github or GitHubSearch(client)
        self.proxy = GoProxy(client)
        self.issues: list[str] = []

    async def search(self, component: Component, stack: str, limit: int = 5) -> list[Candidate]:
        if stack.lower() != "go":
            return []
        repos = await self.github.search(component, stack, limit)   # failures are the GitHub provider's to report
        by_name = {r.name.split("/")[-1].lower(): r for r in repos}
        suggested: list[tuple[str, Candidate | None]] = []
        for n in dict.fromkeys(component.suggested_packages[:limit]):
            if is_module_path(n):
                suggested.append((n, None))
            elif hit := by_name.get(n.lower()):
                suggested.append(("", hit))
            else:
                log.info("Suggested Go module %r isn't a module path or a search hit; dropped", n)
        first = [hit for _, hit in suggested if hit]
        jobs = [self._from_path(path) for path, hit in suggested if not hit]
        jobs += [self._from_repo(r) for r in first + [r for r in repos if r not in first]]
        found = await asyncio.gather(*jobs)
        out, seen = [], set()
        for c in found:
            if c and c.name not in seen:
                seen.add(c.name)
                out.append(c.model_copy(update={"search_rank": len(out)}))
        return out

    async def _from_path(self, module: str) -> Candidate | None:
        """A suggested module path, if the proxy serves it."""
        return await self._candidate(module, None)

    async def _from_repo(self, repo: Candidate) -> Candidate | None:
        """A GitHub search hit, if its go.mod names a published module."""
        try:
            r = await self.client.get(f"{RAW}/{repo.name}/HEAD/go.mod")
        except httpx.HTTPError:
            return None
        module = module_of(r.text) if r.status_code == 200 else None
        return await self._candidate(module, repo) if module else None

    async def _candidate(self, module: str, repo: Candidate | None) -> Candidate | None:
        try:
            latest = await self.proxy.latest(module)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            log.warning("Go proxy lookup failed for %s: %s", module, e)
            self.issues.append(f"proxy.golang.org lookup failed for '{module}' ({type(e).__name__}), "
                               "so it couldn't be checked.")
            return None
        if latest is None:
            log.info("Go module %r isn't on proxy.golang.org; dropped", module)
            return None
        version, released, origin = latest
        repository = repo.url if repo else origin or repo_url(module)
        licence, project = await asyncio.gather(self.proxy.licence(module, version),
                                                self.proxy.project(None if repo else repository))
        if repo:
            facts = {"license": repo.license_raw, "description": repo.description, "stars": repo.stars,
                     "open_issues": repo.open_issues}
        else:
            facts = {"license": project.get("license"), "description": project.get("description") or "",
                     "stars": project.get("starsCount"), "open_issues": project.get("openIssuesCount")}
        return Candidate(
            source=Source.GO, name=module, url=f"https://pkg.go.dev/{module}", description=facts["description"],
            license_raw=licence or facts["license"], repository=repository, stars=facts["stars"],
            open_issues=facts["open_issues"], last_activity=released, is_package=True, latest_version=version,
        )
