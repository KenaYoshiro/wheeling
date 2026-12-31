"""Package-registry providers.

npm has a real search API; PyPI does not (its XML-RPC search was retired).
For both, package names suggested during decomposition are *verified*: each
name is looked up in the registry and only real packages survive. This keeps the LLM
from inventing dependencies ("slopsquatting" risk).
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime

import httpx

from wheeling.licenses.repo import github_repo
from wheeling.models import Candidate, Component, Source
from wheeling.search.base import is_about, query_terms

log = logging.getLogger(__name__)


def _dt(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None


class PyPISearch:
    name = "pypi"

    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.issues: list[str] = []

    async def search(self, component: Component, stack: str, limit: int = 5) -> list[Candidate]:
        if stack.lower() != "python" or not component.suggested_packages:
            return []
        names = component.suggested_packages[:limit]
        results = await asyncio.gather(*(self._lookup(n, i) for i, n in enumerate(names)))
        return [c for c in results if c]

    async def _lookup(self, name: str, rank: int) -> Candidate | None:
        try:
            r = await self.client.get(f"https://pypi.org/pypi/{name}/json")
            if r.status_code == 404:
                log.info("Suggested PyPI package %r does not exist; dropped", name)
                return None
            r.raise_for_status()
            data = r.json()
            info = data["info"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            log.warning("PyPI lookup failed for %s: %s", name, e)
            self.issues.append(f"PyPI lookup failed for '{name}' ({type(e).__name__}), so it couldn't be checked.")
            return None
        urls = data.get("urls") or []
        released = _dt(urls[0]["upload_time_iso_8601"]) if urls else None
        lic = pypi_license(info)
        urls = _project_urls(info)
        repository = _repository(urls)
        url = _page_url(urls, repository) or f"https://pypi.org/project/{name}/"
        return Candidate(
            source=Source.PYPI, name=info["name"], url=url, description=info.get("summary") or "",
            license_raw=lic, repository=repository, monthly_downloads=await self._downloads(name),
            last_activity=released, is_package=True, latest_version=info.get("version"), search_rank=rank,
        )

    async def _downloads(self, name: str) -> int | None:
        try:
            r = await self.client.get(f"https://pypistats.org/api/packages/{name.lower()}/recent")
            return r.json()["data"]["last_month"] if r.status_code == 200 else None
        except (httpx.HTTPError, KeyError, ValueError):
            return None


def _project_urls(info: dict) -> dict[str, str]:
    """PyPI project URLs with lower-cased labels ("Source", "source", "Source Code"…), plus home_page."""
    urls = {str(k).strip().lower(): v for k, v in (info.get("project_urls") or {}).items() if isinstance(v, str)}
    if isinstance(info.get("home_page"), str) and info["home_page"]:
        urls.setdefault("homepage", info["home_page"])
    return urls


def _repository(urls: dict[str, str]) -> str | None:
    """The GitHub repository among a package's links: a source-like label first, else any GitHub link
    (issues, changelog) cut back to the repository root."""
    for label in ("source", "source code", "repository", "code", "github", "homepage"):
        if github_repo(urls.get(label)):
            return urls[label]
    for link in urls.values():
        if repo := github_repo(link):
            return f"https://github.com/{repo[0]}/{repo[1]}"
    return None


def _page_url(urls: dict[str, str], repository: str | None) -> str | None:
    """The link to show for a package: its source, else its homepage, else the repository found elsewhere."""
    return next((urls[k] for k in ("source", "source code", "repository", "code", "homepage") if k in urls),
                None) or repository


def pypi_license(info: dict) -> str | None:
    """The licence a PyPI release declares: its SPDX expression, else the licence field or classifier."""
    return info.get("license_expression") or _license_from_info(info)


def pypi_repository(info: dict) -> str | None:
    """The GitHub repository a PyPI release links to, under any label."""
    return _repository(_project_urls(info))


def npm_repository(meta: dict) -> str | None:
    """The repository URL in an npm manifest, as a browsable https URL."""
    repo = meta.get("repository")
    url = repo.get("url") if isinstance(repo, dict) else repo
    if not isinstance(url, str) or not url:
        return None
    return _browsable(url)


def _browsable(url: str) -> str:
    """'git+https://github.com/o/r.git' (or git://, ssh://git@) as a link that opens in a browser."""
    url = url.removeprefix("git+").removesuffix(".git")
    return re.sub(r"^(git|ssh)://(git@)?", "https://", url)


def npm_license(meta: dict) -> str | None:
    """The licence an npm manifest declares (also the legacy {"type": "MIT"} form)."""
    lic = meta.get("license")
    if isinstance(lic, dict):
        lic = lic.get("type")
    return lic if isinstance(lic, str) else None


_GNU = {"gpl": "GNU General Public License v", "lgpl": "GNU Lesser General Public License v",
        "agpl": "GNU Affero General Public License v"}


def _license_from_info(info: dict) -> str | None:
    lic = (info.get("license") or "").strip()
    if family := _GNU.get(lic.lower()):              # just "GPL": a classifier may say which version
        exact = [c for c in info.get("classifiers") or [] if c.startswith(f"License :: OSI Approved :: {family}")]
        if len(exact) == 1:
            return exact[0]
    if lic and len(lic) < 100 and lic.upper() != "UNKNOWN":
        return lic
    for cls in info.get("classifiers") or []:
        if cls.startswith("License :: OSI Approved :: "):
            return cls
    return lic or None  # may be full licence text; the normaliser handles it


def _about(pkg: dict) -> str:
    """What an npm search hit says about itself."""
    keywords = pkg.get("keywords") if isinstance(pkg.get("keywords"), list) else []
    return " ".join([pkg["name"], pkg.get("description") or "", *map(str, keywords)])


class NpmSearch:
    name = "npm"

    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.issues: list[str] = []

    async def search(self, component: Component, stack: str, limit: int = 5) -> list[Candidate]:
        if stack.lower() not in ("typescript", "javascript", "node"):
            return []
        try:
            r = await self.client.get("https://registry.npmjs.org/-/v1/search",
                                      params={"text": query_terms(component), "size": limit})
            r.raise_for_status()
            pkgs = [o["package"] for o in r.json().get("objects", [])
                    if isinstance(o.get("package"), dict) and o["package"].get("name")]
            pkgs = [p for p in pkgs if p["name"] in component.suggested_packages or is_about(component, _about(p))]
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            log.warning("npm search failed for %s: %s", component.id, e)
            self.issues.append(f"npm search failed for '{component.id}' ({type(e).__name__}), "
                               "so it has no npm results.")
            return []
        # Suggested names go first (verified against the registry), then search hits.
        found = {p["name"] for p in pkgs}
        suggested = await asyncio.gather(*(self._lookup(n) for n in component.suggested_packages[:limit]
                                           if n not in found))
        pkgs = [p for p in suggested if p] + pkgs
        downloads = await asyncio.gather(*(self._downloads(p["name"]) for p in pkgs))
        out = []
        for rank, (pkg, dl) in enumerate(zip(pkgs, downloads, strict=True)):
            links = pkg.get("links") or {}
            repository = _browsable(links["repository"]) if links.get("repository") else None
            out.append(Candidate(
                source=Source.NPM, name=pkg["name"],
                url=repository or links.get("npm") or f"https://www.npmjs.com/package/{pkg['name']}",
                description=pkg.get("description") or "", license_raw=pkg.get("license"),
                repository=repository,
                monthly_downloads=dl, last_activity=_dt(pkg.get("date")),
                is_package=True, latest_version=pkg.get("version"), search_rank=rank,
            ))
        return out

    async def _lookup(self, name: str) -> dict | None:
        """Fetch one package's latest metadata in the same shape as a search hit."""
        try:
            r = await self.client.get(f"https://registry.npmjs.org/{name}/latest")
            if r.status_code == 404:
                log.info("Suggested npm package %r does not exist; dropped", name)
                return None
            r.raise_for_status()
            meta = r.json()
            t = await self.client.get(f"https://registry.npmjs.org/{name}",
                                      headers={"Accept": "application/vnd.npm.install-v1+json"})
            modified = t.json().get("modified") if t.status_code == 200 else None
            name = meta["name"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            log.warning("npm lookup failed for %s: %s", name, e)
            self.issues.append(f"npm lookup failed for '{name}' ({type(e).__name__}), so it couldn't be checked.")
            return None
        repo_url = npm_repository(meta)
        return {"name": name, "description": meta.get("description"), "license": npm_license(meta),
                "version": meta.get("version"), "date": modified,
                "links": {"repository": repo_url, "npm": f"https://www.npmjs.com/package/{name}"}}

    async def _downloads(self, name: str) -> int | None:
        try:
            r = await self.client.get(f"https://api.npmjs.org/downloads/point/last-month/{name}")
            return r.json().get("downloads") if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None
