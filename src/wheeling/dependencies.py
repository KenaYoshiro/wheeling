"""A pick's dependency tree and the licences in it (task 2.6, ADR 001).

Installing a package installs its dependencies too, so their licences apply to your project as
well. The tree comes from deps.dev, which resolves it the way pip and npm would:

1. ``:dependencies`` for the pick's version. Recent releases often have no tree yet; then the
   newest earlier release that has one is used, and the result is marked *approximate*.
2. Licences of every node in one ``v3alpha/versionbatch`` request. deps.dev ignores PyPI licence
   classifiers and says ``non-standard``; for those (and for empty answers) the registry is asked.
3. If deps.dev has no tree at all, the registry's declared dependencies are read instead: direct
   dependencies only, at their latest version.

Rust crates always take step 3: deps.dev's cargo trees include dev-dependencies and optional ones
(and often fail to resolve), so crates.io's own list of normal, non-optional dependencies is used.

Go modules have no deps.dev tree at all. Their go.mod (from proxy.golang.org) is read instead:
since Go 1.17 it lists every module the build needs, indirect ones included. Licences then come
from the same deps.dev batch request.

Repositories picked to vendor (``check_repo``) are read from their manifest
(pyproject.toml or requirements.txt; package.json; Cargo.toml; go.mod; pom.xml). If the manifest
names a published package that links back to the same repository, that package's tree is
checked as above; otherwise the manifest's direct dependencies are.

v3alpha may change without notice; this module is the only place that uses it, and recorded
responses in the tests catch a change. Failures become plan warnings, never crashes.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import tomllib
import xml.etree.ElementTree as ET
from urllib.parse import quote

import httpx

from wheeling.licenses import parse
from wheeling.licenses.repo import Repo, github_repo
from wheeling.models import Dependency, DependencyCheck, Source
from wheeling.search import depsdev
from wheeling.search.crates import crate_license, crate_url, crate_version
from wheeling.search.golang import GoProxy, module_of, repo_url, requirements
from wheeling.search.maven import MavenCentral, join_licences, read_pom
from wheeling.search.maven import is_prerelease as maven_prerelease
from wheeling.search.registries import npm_license, npm_repository, pypi_license, pypi_repository

log = logging.getLogger(__name__)
API = "https://api.deps.dev"
SYSTEM = {Source.PYPI: "pypi", Source.NPM: "npm", Source.CRATES: "cargo", Source.GO: "go", Source.MAVEN: "maven"}
SOURCE = {v: k for k, v in SYSTEM.items()}
# STACK_REGISTRY value -> deps.dev system
REGISTRY_SYSTEM = {"pypi": "pypi", "npm": "npm", "crates": "cargo", "go": "go", "maven": "maven"}
MAX_PROBES = 7             # galloping probes back through earlier releases (up to ~64 releases)
BATCH = 5000               # versionbatch limit
REGISTRY_CONCURRENCY = 8
_PRERELEASE = re.compile(r"-|(a|b|c|rc|dev|alpha|beta|pre|preview)[.\d]*$", re.I)
_GO_DIRECTIVE = re.compile(r"^go\s+(\d+)\.(\d+)", re.M)
_REQ_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
MANIFESTS = {"pypi": ["pyproject.toml", "requirements.txt"], "npm": ["package.json"], "cargo": ["Cargo.toml"],
             "go": ["go.mod"], "maven": ["pom.xml"]}


def _q(s: str) -> str:
    return quote(s, safe="")


def is_prerelease(version: str) -> bool:
    return bool(_PRERELEASE.search(version.partition("+")[0]))   # "+build" metadata isn't a pre-release


def _expression(raw: str | None) -> str | None:
    return parse(raw).expression if raw else None


def _requirement_names(lines: list[str]) -> list[str]:
    """Package names from PEP 508 requirements, skipping optional extras, options and comments."""
    out = []
    for req in lines:
        req = req.split("#", 1)[0].strip()
        if not req or req.startswith(("-", "git+", "http")) or "extra" in req.partition(";")[2]:
            continue
        if m := _REQ_NAME.match(req):
            out.append(m.group(1))
    return out


def _read_manifest(manifest: str, text: str) -> tuple[str | None, list[str]]:
    """(published package name, direct dependency names) from a manifest file."""
    if manifest == "package.json":
        data = json.loads(text)
        return data.get("name"), list((data.get("dependencies") or {}).keys())
    if manifest == "requirements.txt":
        return None, _requirement_names(text.splitlines())
    data = tomllib.loads(text)
    if manifest == "Cargo.toml":
        return (data.get("package") or {}).get("name"), _cargo_names(data)
    project = data.get("project") or {}
    poetry = (data.get("tool") or {}).get("poetry") or {}
    names = _requirement_names(project.get("dependencies") or [])
    names += [n for n in (poetry.get("dependencies") or {}) if n.lower() != "python"]
    return project.get("name") or poetry.get("name"), names


def _complete_go_mod(go_mod: str) -> bool:
    """Go 1.17 and later list every module the build needs in go.mod, indirect ones included."""
    m = _GO_DIRECTIVE.search(go_mod)
    return bool(m) and (int(m.group(1)), int(m.group(2))) >= (1, 17)


def _go_deps(go_mod: str) -> list[Dependency]:
    return [Dependency(name=n, version=v, direct=direct) for n, v, direct in requirements(go_mod)]


def _cargo_names(data: dict) -> list[str]:
    """Normal, non-optional dependencies of a Cargo.toml (a workspace root: its shared ones), by
    crate name (``package = "..."`` renames a dependency)."""
    tables = [data.get("dependencies") or {}, (data.get("workspace") or {}).get("dependencies") or {}]
    out = []
    for table in tables:
        for key, spec in table.items():
            spec = spec if isinstance(spec, dict) else {}
            if not spec.get("optional"):
                out.append(spec.get("package") or key)
    return out


_source_repo = depsdev.source_repo


class DependencyLookup:
    """Never raises: a failed lookup returns None and adds a note to ``issues``."""

    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.issues: list[str] = []
        self._sem = asyncio.Semaphore(REGISTRY_CONCURRENCY)
        self._go = GoProxy(client)
        self._maven = MavenCentral(client)

    async def check(self, source: Source, name: str, version: str | None) -> DependencyCheck | None:
        """The dependencies of ``name`` at ``version`` with their licences. None if not checked."""
        system = SYSTEM.get(source)
        if system is None or not version:
            return None
        try:
            if system == "go":
                return await self._go_check(name, version)
            graph = None if system == "cargo" else await self._graph(system, name, version)
            if graph is not None:
                used, deps = graph
                await self._licences(system, deps)
                check = DependencyCheck(version=used, source="deps.dev", approximate=used != version,
                                        dependencies=deps)
            else:
                check = DependencyCheck(version=version, source="registry",
                                        dependencies=await self._declared(source, name, version))
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as e:
            log.warning("Dependency lookup failed for %s %s: %s", name, version, e)
            self.issues.append(f"Couldn't check the dependencies of {name} {version} ({type(e).__name__}), "
                               "so their licences are unknown.")
            return None
        return check

    async def _go_check(self, module: str, version: str) -> DependencyCheck:
        go_mod = await self._go.go_mod(module, version)
        if go_mod is None:
            raise ValueError(f"proxy.golang.org has no go.mod for {module} {version}")
        deps = _go_deps(go_mod)
        await self._licences("go", deps)
        return DependencyCheck(version=version, source="go.mod", approximate=not _complete_go_mod(go_mod),
                               dependencies=deps)

    async def check_repo(self, owner: str, name: str, system: str | None,
                         host: str = "github.com") -> DependencyCheck | None:
        """The dependencies of a repository (GitHub, GitLab or Codeberg) picked to vendor, read from
        the manifest of the stack's ecosystem."""
        repo = Repo(host, owner, name)
        system = REGISTRY_SYSTEM.get(system or "")
        if system not in MANIFESTS:
            return None
        try:
            for manifest in MANIFESTS[system]:
                text = await self._raw(repo.raw(manifest))
                if text is None:
                    continue
                if system == "go":
                    return await self._go_repo(owner, name, text)
                if system == "maven":
                    return await self._maven_repo(owner, name, text)
                package, names = _read_manifest(manifest, text)
                if package and (published := await self._published(system, package, owner, name)):
                    return await self.check(SOURCE[system], package, published)
                deps = [Dependency(name=n, direct=True) for n in dict.fromkeys(names)]
                await asyncio.gather(*(self._from_registry(system, d, latest=True) for d in deps))
                return DependencyCheck(version="HEAD", source="repository", manifest=manifest, dependencies=deps)
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError, tomllib.TOMLDecodeError,
                ET.ParseError) as e:
            log.warning("Couldn't read the manifest of %s/%s: %s", owner, name, e)
            self.issues.append(f"Couldn't read the dependencies of {owner}/{name} from its manifest "
                               f"({type(e).__name__}), so their licences are unknown.")
            return None
        return None   # no manifest: nothing to say

    async def _go_repo(self, owner: str, name: str, go_mod: str) -> DependencyCheck | None:
        """A Go repository: its published module's release if the proxy serves it, else HEAD's go.mod."""
        module = module_of(go_mod)
        gh = github_repo(repo_url(module)) if module else None
        if module and gh and (gh[0].lower(), gh[1].lower()) == (owner.lower(), name.lower()):
            latest = await self._go.latest(module)
            if latest:
                return await self.check(Source.GO, module, latest[0])
        deps = _go_deps(go_mod)
        await self._licences("go", deps)
        return DependencyCheck(version="HEAD", source="repository", manifest="go.mod",
                               approximate=not _complete_go_mod(go_mod), dependencies=deps)

    async def _maven_repo(self, owner: str, name: str, text: str) -> DependencyCheck | None:
        """A Maven project: its published artifact's release if it links back here, else pom.xml's
        direct dependencies. (Gradle builds aren't read.)"""
        pom = read_pom(text)
        if pom.group and pom.artifact and (latest := await self._maven.latest(f"{pom.group}:{pom.artifact}")):
            _, repo = await self._maven.version(f"{pom.group}:{pom.artifact}", latest[0])
            gh = github_repo(repo)
            if gh and (gh[0].lower(), gh[1].lower()) == (owner.lower(), name.lower()):
                return await self.check(Source.MAVEN, f"{pom.group}:{pom.artifact}", latest[0])
        deps = [Dependency(name=n, version=v, direct=True) for n, v in dict(pom.dependencies).items()]
        await asyncio.gather(*(self._from_registry("maven", d, latest=d.version is None) for d in deps))
        return DependencyCheck(version="HEAD", source="repository", manifest="pom.xml", dependencies=deps)

    async def _raw(self, url: str) -> str | None:
        async with self._sem:
            try:
                r = await self.client.get(url, follow_redirects=True)   # Codeberg redirects HEAD to the branch
            except httpx.HTTPError:
                return None
        return r.text if r.status_code == 200 else None

    async def _published(self, system: str, package: str, owner: str, name: str) -> str | None:
        """The latest version of ``package`` if the registry links it to this repository."""
        if system == "pypi":
            data = await self._registry_json(f"https://pypi.org/pypi/{_q(package)}/json")
            info = (data or {}).get("info") or {}
            repo, version = pypi_repository(info), info.get("version")
        elif system == "cargo":
            crate = ((await self._registry_json(crate_url(package))) or {}).get("crate") or {}
            repo, version = crate.get("repository"), crate_version(crate)
        else:
            data = await self._registry_json(f"https://registry.npmjs.org/{package}/latest")
            repo, version = npm_repository(data or {}), (data or {}).get("version")
        gh = github_repo(repo)
        same = gh is not None and (gh[0].lower(), gh[1].lower()) == (owner.lower(), name.lower())
        return version if same and version else None

    # ------------------------------------------------------------------ deps.dev
    async def _graph(self, system: str, name: str, version: str) -> tuple[str, list[Dependency]] | None:
        base = f"{API}/v3/systems/{system}/packages/{_q(name)}"
        nodes = await self._nodes(f"{base}/versions/{_q(version)}:dependencies")
        if nodes is not None:
            return version, nodes
        r = await self.client.get(base)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        published = {v["versionKey"]["version"]: v.get("publishedAt") or "" for v in r.json().get("versions", [])}
        mine = published.get(version) or "9999"
        earlier = sorted((v for v, t in published.items()
                          if t and t < mine and v != version
                          and not (maven_prerelease(v) if system == "maven" else is_prerelease(v))),
                         key=published.__getitem__, reverse=True)
        return await self._newest_resolved(base, earlier)

    async def _newest_resolved(self, base: str, earlier: list[str]) -> tuple[str, list[Dependency]] | None:
        """The newest of ``earlier`` (newest first) that has a tree. deps.dev resolves releases a few
        weeks after they ship, so the ones that have a tree are the older ones: probe 1, 2, 4, 8…
        releases back, then narrow down between the last miss and the first hit."""
        async def probe(i: int) -> list[Dependency] | None:
            return await self._nodes(f"{base}/versions/{_q(earlier[i])}:dependencies")

        miss, hit, step = -1, None, 1
        for _ in range(MAX_PROBES):
            i = min(miss + step, len(earlier) - 1)
            if i <= miss:
                return None
            if (nodes := await probe(i)) is not None:
                hit = (i, nodes)
                break
            miss, step = i, step * 2
        if hit is None:
            return None
        while hit[0] - miss > 1:
            mid = (miss + hit[0]) // 2
            if (nodes := await probe(mid)) is not None:
                hit = (mid, nodes)
            else:
                miss = mid
        return earlier[hit[0]], hit[1]

    async def _nodes(self, url: str) -> list[Dependency] | None:
        r = await self.client.get(url)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        data = r.json()
        if data.get("error") and not data.get("nodes"):
            return None      # deps.dev couldn't resolve this version
        out: dict[tuple[str, str], Dependency] = {}
        for n in data.get("nodes") or []:
            if n.get("relation") == "SELF":
                continue
            key = n["versionKey"]
            dep = Dependency(name=key["name"], version=key["version"], direct=n.get("relation") == "DIRECT")
            prev = out.get((dep.name, dep.version or ""))
            if prev is None or (dep.direct and not prev.direct):
                out[(dep.name, dep.version or "")] = dep
        return list(out.values())

    async def _licences(self, system: str, deps: list[Dependency]) -> None:
        found: dict[tuple[str, str], list[str]] = {}
        repos: dict[tuple[str, str], str] = {}
        for i in range(0, len(deps), BATCH):
            body: dict = {"requests": [{"versionKey": {"system": system.upper(), "name": d.name,
                                                       "version": d.version}} for d in deps[i:i + BATCH]]}
            while True:
                r = await self.client.post(f"{API}/v3alpha/versionbatch", json=body)
                r.raise_for_status()
                data = r.json()
                for resp in data.get("responses") or []:
                    v = resp.get("version") or {}
                    key = (v.get("versionKey") or resp.get("request", {}).get("versionKey") or {})
                    k = (key.get("name", ""), key.get("version", ""))
                    found[k] = v.get("licenses") or []
                    if repo := _source_repo(v):
                        repos[k] = repo
                if not (token := data.get("nextPageToken")):
                    break
                body["pageToken"] = token

        fallback = []
        for d in deps:
            d.repository = repos.get((d.name, d.version or ""))
            lics = found.get((d.name, d.version or ""), [])
            if lics and "non-standard" not in lics:
                joined = (join_licences(lics) if system == "maven"      # POM licences are a choice
                          else " AND ".join(f"({x})" if " " in x else x for x in lics))
                d.license = _expression(joined)
                d.license_source = "deps.dev"
            else:
                fallback.append(d)
        await asyncio.gather(*(self._from_registry(system, d) for d in fallback))

    # ------------------------------------------------------------------ registries
    async def _registry_json(self, url: str) -> dict | None:
        async with self._sem:
            try:
                r = await self.client.get(url)
            except httpx.HTTPError:
                return None
        if r.status_code != 200:
            return None
        try:
            return r.json()
        except ValueError:
            return None

    async def _from_registry(self, system: str, d: Dependency, latest: bool = False) -> None:
        """Fill in a dependency's licence (and, with ``latest``, its version) from its registry."""
        if system == "go":
            return   # Go modules always come with a version, and their licences only from deps.dev
        if system == "maven":
            async with self._sem:
                try:
                    if latest:
                        found = await self._maven.latest(d.name)
                        if found is None:
                            return
                        d.version = found[0]
                    raw, repo = await self._maven.version(d.name, d.version or "")
                except (httpx.HTTPError, ValueError, KeyError, TypeError, ET.ParseError):
                    return
            d.license, d.license_source = _expression(raw), "registry"
            d.repository = d.repository or repo
            return
        if system == "pypi":
            ver = "" if latest else f"/{_q(d.version or '')}"
            data = await self._registry_json(f"https://pypi.org/pypi/{_q(d.name)}{ver}/json")
            info = (data or {}).get("info") or {}
            raw, version, repo = pypi_license(info), info.get("version"), pypi_repository(info)
        elif system == "cargo":
            if latest:
                data = await self._registry_json(crate_url(d.name))
                crate = (data or {}).get("crate") or {}
                version, repo = crate_version(crate), crate.get("repository")
                raw = crate_license(data or {}, version)
            else:
                data = await self._registry_json(f"{crate_url(d.name)}/{_q(d.version or '')}")
                v = (data or {}).get("version") or {}
                raw, version, repo = v.get("license"), v.get("num"), v.get("repository")
        else:
            data = await self._registry_json(f"https://registry.npmjs.org/{d.name}/{'latest' if latest else d.version}")
            raw, version, repo = npm_license(data or {}), (data or {}).get("version"), npm_repository(data or {})
        if data is None:
            return
        d.license, d.license_source = _expression(raw), "registry"
        d.repository = d.repository or repo
        if latest and version:
            d.version = version

    async def _declared(self, source: Source, name: str, version: str) -> list[Dependency]:
        """Direct dependencies as the registry declares them (deps.dev has no tree)."""
        if source == Source.PYPI:
            data = await self._registry_json(f"https://pypi.org/pypi/{_q(name)}/{_q(version)}/json")
            if data is None:
                raise ValueError(f"PyPI has no metadata for {name} {version}")
            names = [m.group(1) for req in (data.get("info") or {}).get("requires_dist") or []
                     if "extra" not in req.partition(";")[2] and (m := _REQ_NAME.match(req))]
        elif source == Source.MAVEN:
            pom = await self._maven.pom(name, version)
            if pom is None:
                raise ValueError(f"Maven Central has no POM for {name} {version}")
            deps = [Dependency(name=n, version=v, direct=True) for n, v in dict(pom.dependencies).items()]
            await asyncio.gather(*(self._from_registry("maven", d, latest=d.version is None) for d in deps))
            return deps
        elif source == Source.CRATES:
            data = await self._registry_json(f"{crate_url(name)}/{_q(version)}/dependencies")
            if data is None:
                raise ValueError(f"crates.io has no metadata for {name} {version}")
            names = [x["crate_id"] for x in data.get("dependencies") or []
                     if x.get("kind") == "normal" and not x.get("optional")]
        else:
            data = await self._registry_json(f"https://registry.npmjs.org/{name}/{version}")
            if data is None:
                raise ValueError(f"npm has no metadata for {name} {version}")
            names = list((data.get("dependencies") or {}).keys())
        deps = [Dependency(name=n, direct=True) for n in dict.fromkeys(names)]
        await asyncio.gather(*(self._from_registry(SYSTEM[source], d, latest=True) for d in deps))
        return deps
