"""Maven Central, for Java and Kotlin projects (task 3.3).

Artifacts are found with Maven Central's search API (central.sonatype.com, else search.maven.org,
whose servers sometimes hang). It matches words in group and artifact ids and knows nothing about
popularity, and its index lags behind Maven Central, so it is only used to find
``groupId:artifactId`` coordinates, and a hit is kept only if its source repository has at least
``MIN_STARS`` stars. Each
artifact's latest release, licence and source repository come from deps.dev, which reads Maven
Central itself (and resolves licences that a POM inherits from its parent). If deps.dev doesn't
know an artifact, Maven Central's own files are read: ``maven-metadata.xml`` for the latest
release and the POM for the licence.

A POM that lists several licences lets you choose any of them (Maven's POM reference says so), so
they are joined with OR.

Maven Central publishes no download counts: stars of the source repository stand in for adoption.
Several search hits are looked at for each one kept, and the best-starred ones are kept.
Suggested coordinates (``com.fasterxml.jackson.core:jackson-databind``) are verified and go first.
"""

from __future__ import annotations

import asyncio
import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx

from wheeling.licenses.repo import github_repo
from wheeling.models import Candidate, Component, Source
from wheeling.search import depsdev

log = logging.getLogger(__name__)
SEARCHES = ("https://central.sonatype.com/solrsearch/select", "https://search.maven.org/solrsearch/select")
MAX_PARENTS = 3
MIN_STARS = 20             # TrustPolicy.min_stars: below it a hit is noise, not a candidate
CENTRAL = "https://repo1.maven.org/maven2"
HITS_PER_PICK = 3          # search hits looked at for each candidate kept
MAX_HITS = 15
SEARCH_TIMEOUT = 8         # seconds
_PRERELEASE = re.compile(r"[.-](alpha|a|beta|b|rc|cr|m|milestone|snapshot|preview|pre|ea|dev)[.-]?\d*([.-]|$)", re.I)
_COORD = re.compile(r"^[\w.-]+:[\w.-]+$")
_PROPERTY = re.compile(r"\$\{")


def is_prerelease(version: str) -> bool:
    """Maven qualifiers that mark a pre-release (2.1.0-M1, 6.0.0.Beta1, 1.0-SNAPSHOT); 33.0.0-jre and
    5.6.15.Final are releases."""
    return bool(_PRERELEASE.search(version))


def version_key(version: str) -> tuple[int, ...]:
    """The numeric part of a version, for ordering: 5.5.1 > 4.12.1 (whichever was published last)."""
    m = re.match(r"\d+(?:\.\d+)*", version)
    return tuple(int(x) for x in m.group().split(".")) if m else ()


def scm_repository(url: str | None) -> str | None:
    """A POM's <scm> URL (scm:git:https://…, git@github.com:o/r.git) as https://github.com/o/r."""
    if not url:
        return None
    url = re.sub(r"^scm:git:|^scm:", "", url.strip())
    url = re.sub(r"^git@github\.com:", "https://github.com/", url)
    gh = github_repo(url.replace("git://", "https://"))
    return f"https://github.com/{gh[0]}/{gh[1].removesuffix('.git')}" if gh else None


def join_licences(names: list[str]) -> str | None:
    """Several licences in a POM: any one may be chosen."""
    names = [n for n in names if n and n != "non-standard"]
    if len(names) == 1:
        return names[0]
    return " OR ".join(f"({x})" if " " in x else x for x in names) or None


def is_coordinates(name: str) -> bool:
    return bool(_COORD.match(name))


def split(name: str) -> tuple[str, str]:
    group, _, artifact = name.partition(":")
    return group, artifact


def artifact_dir(name: str) -> str:
    group, artifact = split(name)
    return f"{CENTRAL}/{group.replace('.', '/')}/{artifact}"


def page_url(name: str) -> str:
    group, artifact = split(name)
    return f"https://central.sonatype.com/artifact/{group}/{artifact}"


# ------------------------------------------------------------------ POM reading
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(el: ET.Element | None, name: str) -> ET.Element | None:
    if el is None:
        return None
    return next((c for c in el if _local(c.tag) == name), None)


def _children(el: ET.Element | None, name: str) -> list[ET.Element]:
    c = _child(el, name)
    return list(c) if c is not None else []


def _text(el: ET.Element | None, name: str) -> str | None:
    c = _child(el, name)
    return c.text.strip() if c is not None and c.text and c.text.strip() else None


@dataclass
class Pom:
    group: str | None
    artifact: str | None
    licences: list[str]
    dependencies: list[tuple[str, str | None]]      # (groupId:artifactId, version or None)
    parent: tuple[str, str, str] | None              # (groupId, artifactId, version)
    scm: str | None = None                           # <scm><url>


def read_pom(text: str) -> Pom:
    """The parts of a POM wheeling uses. Dependencies are the ones a user of the artifact gets:
    not test, provided or system scope, not optional. Versions given as ${properties} are None."""
    root = ET.fromstring(text)
    parent = _child(root, "parent")
    parent_coords = None
    if parent is not None and all(_text(parent, k) for k in ("groupId", "artifactId", "version")):
        parent_coords = (_text(parent, "groupId"), _text(parent, "artifactId"), _text(parent, "version"))
    licences = [n for lic in _children(root, "licenses") if (n := _text(lic, "name") or _text(lic, "url"))]
    deps = []
    for d in _children(root, "dependencies"):
        g, a = _text(d, "groupId"), _text(d, "artifactId")
        if not g or not a or _text(d, "scope") in ("test", "provided", "system") or _text(d, "optional") == "true":
            continue
        v = _text(d, "version")
        deps.append((f"{g}:{a}", None if v is None or _PROPERTY.search(v) else v))
    return Pom(group=_text(root, "groupId") or _text(parent, "groupId"), artifact=_text(root, "artifactId"),
               licences=licences, dependencies=deps, parent=parent_coords, scm=_text(_child(root, "scm"), "url"))


class MavenCentral:
    """Facts about one artifact from deps.dev, else Maven Central. Methods return None when unknown;
    HTTP errors propagate only from ``latest`` (the lookup that decides whether it exists)."""

    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    async def latest(self, name: str) -> tuple[str, datetime | None] | None:
        """(latest release, when) or None if the artifact doesn't exist."""
        r = await self.client.get(f"{depsdev.API}/v3/systems/maven/packages/{depsdev.q(name)}")
        if r.status_code == 200:
            versions = r.json().get("versions") or []
            stable = [v for v in versions if not is_prerelease(v["versionKey"]["version"]) and v.get("publishedAt")]
            pick = (max(stable, key=lambda v: (version_key(v["versionKey"]["version"]), v["publishedAt"])) if stable
                    else next((v for v in versions if v.get("isDefault")), None))
            if pick:
                return pick["versionKey"]["version"], _iso(pick.get("publishedAt"))
        elif r.status_code != 404:
            r.raise_for_status()
        return await self._metadata(name)

    async def _metadata(self, name: str) -> tuple[str, datetime | None] | None:
        r = await self.client.get(f"{artifact_dir(name)}/maven-metadata.xml")
        if r.status_code == 404:
            return None
        r.raise_for_status()
        versioning = _child(ET.fromstring(r.text), "versioning")
        listed = [v.text.strip() for v in _children(versioning, "versions") if v.text and v.text.strip()]
        stable = [v for v in listed if not is_prerelease(v)]
        version = max(stable, key=version_key) if stable else None
        version = version or _text(versioning, "release") or _text(versioning, "latest")
        stamp = _text(versioning, "lastUpdated")
        when = datetime.strptime(stamp, "%Y%m%d%H%M%S").replace(tzinfo=UTC) if stamp and len(stamp) == 14 else None
        return (version, when) if version else None

    async def version(self, name: str, version: str) -> tuple[str | None, str | None]:
        """(licence, source repository) of a release, from deps.dev, else from its POM (deps.dev says
        "non-standard" for licences it can't name, and then the POM's own names are better)."""
        lics: list[str] = []
        repo = None
        try:
            r = await self.client.get(f"{depsdev.API}/v3/systems/maven/packages/{depsdev.q(name)}"
                                      f"/versions/{depsdev.q(version)}")
            if r.status_code == 200:
                data = r.json()
                lics, repo = data.get("licenses") or [], depsdev.source_repo(data)
        except (httpx.HTTPError, ValueError, AttributeError):
            pass
        lic = None if not lics or "non-standard" in lics else join_licences(lics)
        if lic is None or repo is None:
            pom = await self.effective_pom(name, version)
            lic = lic or (join_licences(pom.licences) if pom else None)
            repo = repo or (scm_repository(pom.scm) if pom else None)
        return lic, repo

    async def pom(self, name: str, version: str) -> Pom | None:
        group, artifact = split(name)
        try:
            r = await self.client.get(f"{artifact_dir(name)}/{version}/{artifact}-{version}.pom")
            return read_pom(r.text) if r.status_code == 200 else None
        except (httpx.HTTPError, ET.ParseError):
            return None

    async def effective_pom(self, name: str, version: str) -> Pom | None:
        """The POM, with licences and scm URL taken from its parents (up to ``MAX_PARENTS`` up) when it
        doesn't give them."""
        pom = await self.pom(name, version)
        ancestor = pom
        for _ in range(MAX_PARENTS):
            if not pom or (pom.licences and pom.scm) or not ancestor or not ancestor.parent:
                break
            g, a, v = ancestor.parent
            ancestor = await self.pom(f"{g}:{a}", v)
            if ancestor:
                pom.licences = pom.licences or ancestor.licences
                pom.scm = pom.scm or ancestor.scm
        return pom


def _iso(s: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None
    except ValueError:
        return None


class MavenSearch:
    name = "maven"

    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.central = MavenCentral(client)
        self.issues: list[str] = []
        self._one_search = asyncio.Semaphore(1)

    async def search(self, component: Component, stack: str, limit: int = 5) -> list[Candidate]:
        if stack.lower() not in ("java", "kotlin"):
            return []
        hits = await self._search(component, min(MAX_HITS, limit * HITS_PER_PICK))
        by_artifact = {split(h)[1].lower(): h for h in hits}
        suggested = []
        for n in dict.fromkeys(component.suggested_packages[:limit]):
            if is_coordinates(n):
                suggested.append(n)
            elif n.lower() in by_artifact:
                suggested.append(by_artifact[n.lower()])
            else:
                log.info("Suggested Maven artifact %r isn't groupId:artifactId or a search hit; dropped", n)
        suggested = list(dict.fromkeys(suggested))
        others = [h for h in hits if h not in suggested]
        found = await asyncio.gather(*(self._candidate(n) for n in suggested + others))
        first = [c for c in found[:len(suggested)] if c]
        rest = sorted((c for c in found[len(suggested):] if c and (c.stars or 0) >= MIN_STARS),
                      key=lambda c: -(c.stars or 0))[:limit]
        return [c.model_copy(update={"search_rank": i}) for i, c in enumerate(first + rest)]

    async def _search(self, component: Component, rows: int) -> list[str]:
        """Coordinates matching the component's keywords: every word of one keyword phrase, phrase by
        phrase, until there are ``rows``."""
        phrases = component.keywords[:3] or [component.name]
        found: list[str] = []
        async with self._one_search:
            for phrase in phrases:
                words = re.findall(r"[\w.-]+", phrase)
                if not words:
                    continue
                docs = await self._query(component, " AND ".join(words), rows)
                if docs is None:
                    return found
                found += [f"{d['g']}:{d['a']}" for d in docs if d.get("g") and d.get("a")]
                if len(set(found)) >= rows:
                    break
        return list(dict.fromkeys(found))[:rows]

    async def _query(self, component: Component, q: str, rows: int) -> list[dict] | None:
        """One search, on the first server that answers. None (and an issue) if none does."""
        error = None
        for url in SEARCHES:
            try:
                r = await self.client.get(url, params={"q": q, "rows": rows, "wt": "json"}, timeout=SEARCH_TIMEOUT)
                r.raise_for_status()
                return list(r.json()["response"]["docs"])
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
                error = e
        log.warning("Maven Central search failed for %s: %s", component.id, error)
        self.issues.append(f"Maven Central search failed for '{component.id}' ({type(error).__name__}), "
                           "so it has no Maven results.")
        return None

    async def _candidate(self, name: str) -> Candidate | None:
        try:
            latest = await self.central.latest(name)
        except (httpx.HTTPError, ValueError, KeyError, TypeError, ET.ParseError) as e:
            log.warning("Maven lookup failed for %s: %s", name, e)
            self.issues.append(f"Maven Central lookup failed for '{name}' ({type(e).__name__}), "
                               "so it couldn't be checked.")
            return None
        if latest is None:
            log.info("Maven artifact %r doesn't exist; dropped", name)
            return None
        version, released = latest
        licence, repository = await self.central.version(name, version)
        project = await depsdev.project(self.client, repository)
        return Candidate(
            source=Source.MAVEN, name=name, url=page_url(name), description=project.get("description") or "",
            license_raw=licence or project.get("license"), repository=repository,
            stars=project.get("starsCount"), open_issues=project.get("openIssuesCount"),
            last_activity=released, is_package=True, latest_version=version,
        )
