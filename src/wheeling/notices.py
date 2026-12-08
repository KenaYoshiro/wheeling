"""THIRD_PARTY_NOTICES from a build plan (task 2.7).

Most open-source licences ask you to pass on the licence text and copyright notice of what you
ship, and Apache-2.0 also asks you to pass on the project's NOTICE file. For every pick in a plan
(and every dependency wheeling found for it), this module fetches:

1. the licence and NOTICE files at the root of its repository. On GitHub one core-API request
   lists the root, and the files themselves come from raw.githubusercontent.com, which has no API
   limit. On GitLab and Codeberg, or when GitHub's API limit is reached, the common file names are
   tried directly instead;
2. failing that, the standard SPDX text of its licence, with a note that the copyright holder is
   missing.

Nothing here raises on network errors: what couldn't be found is listed under "Needs attention".
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from datetime import date

import httpx

from wheeling import __version__
from wheeling.licenses import evaluate
from wheeling.licenses.detect import LICENSE_FILE, NOTICE_FILE
from wheeling.licenses.repo import Repo, forge_repo
from wheeling.models import BuildPlan, Source
from wheeling.search.crates import crate_url
from wheeling.search.github import RepoFiles
from wheeling.search.golang import repo_url
from wheeling.search.registries import npm_repository, pypi_repository

RAW = "https://raw.githubusercontent.com"
SPDX_TEXT = f"{RAW}/spdx/license-list-data/main/text/{{id}}.txt"
GUESSES = ["LICENSE", "LICENSE.txt", "LICENSE.md", "LICENCE", "COPYING", "NOTICE", "NOTICE.txt", "NOTICE.md"]
MAX_FILES = 4             # licence files per package (e.g. LICENSE-MIT + LICENSE-APACHE)
MAX_COPYRIGHT = 5
CONCURRENCY = 8
_COPYRIGHT = re.compile(r"^(?:copyright\b|\(c\)|©)", re.I)
_MARKED = re.compile(r"^(?:copyright\s*(?:\(c\)|©)|©)", re.I)       # "Copyright (c) …", "© …"
_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
_TEMPLATE = re.compile(r"[\[{<]\s*(?:yyyy|year|name|owner|copyright holder|fullname)", re.I)


@dataclass
class Package:
    source: Source
    name: str
    version: str | None
    license: str | None
    repository: str | None
    used_by: list[str] = field(default_factory=list)
    licence_files: list[tuple[str, str]] = field(default_factory=list)   # (file name, text)
    notice_files: list[tuple[str, str]] = field(default_factory=list)
    standard_texts: list[tuple[str, str]] = field(default_factory=list)  # (SPDX id, text)
    copyright: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return " ".join(filter(None, [self.name, self.version]))


@dataclass
class Notices:
    plan: BuildPlan
    packages: list[Package]
    issues: list[str] = field(default_factory=list)


def packages_in(plan: BuildPlan, include_dependencies: bool = True) -> list[Package]:
    """Every pick, then every dependency of a pick, each once."""
    seen: dict[tuple[Source, str], Package] = {}
    order: list[Package] = []

    def add(p: Package, used_by: str) -> None:
        key = (p.source, p.name.lower())
        if key not in seen:
            seen[key] = p
            order.append(p)
        if used_by not in seen[key].used_by:
            seen[key].used_by.append(used_by)

    picks = [cp for cp in plan.components if cp.pick]
    for cp in picks:
        c = cp.pick.candidate
        add(Package(c.source, c.name, c.latest_version, cp.pick.license.expression,
                    c.repository or (c.url if forge_repo(c.url) else None)), cp.component.name)
    if include_dependencies:
        for cp in picks:
            c = cp.pick.candidate
            for d in cp.pick.dependencies.dependencies if cp.pick.dependencies else []:
                add(Package(c.source, d.name, d.version, d.license, d.repository),
                    f"{cp.component.name} (via {c.name})")
    return order


class NoticeCollector:
    def __init__(self, client: httpx.AsyncClient, token: str | None = None):
        self.client = client
        self.files = RepoFiles(client, token)
        self._sem = asyncio.Semaphore(CONCURRENCY)
        self._spdx: dict[str, str | None] = {}

    async def collect(self, plan: BuildPlan, include_dependencies: bool = True) -> Notices:
        packages = packages_in(plan, include_dependencies)
        await asyncio.gather(*(self._fill(p, plan.target_license) for p in packages))
        return Notices(plan, packages, list(dict.fromkeys(self.files.issues)))

    async def _text(self, url: str) -> str | None:
        async with self._sem:
            try:
                r = await self.client.get(url, follow_redirects=True)   # Codeberg redirects HEAD to the branch
            except httpx.HTTPError:
                return None
        return r.text if r.status_code == 200 else None

    async def _fill(self, p: Package, target: str) -> None:
        if p.repository is None:
            p.repository = await self._registry_repository(p)
        if repo := forge_repo(p.repository):
            await self._from_repository(p, repo)
        if not p.licence_files:
            for lic in _licence_ids(p.license, target):
                if lic not in self._spdx:
                    self._spdx[lic] = await self._text(SPDX_TEXT.format(id=lic))
                if text := self._spdx[lic]:
                    p.standard_texts.append((lic, text))
        texts = [t for _, t in p.licence_files + p.notice_files]
        p.copyright = copyright_lines(texts)

    async def _from_repository(self, p: Package, repo: Repo) -> None:
        # GitHub's listing names the files; elsewhere (or past GitHub's API limit) the usual names are tried
        root = await self.files.root(repo.owner, repo.name) if repo.host == "github.com" else None
        if root is None:
            names = GUESSES
            urls = {n: repo.raw(n) for n in names}
        else:
            urls = {f["name"]: f["download_url"] for f in root
                    if f.get("type") == "file" and f.get("download_url") and isinstance(f.get("name"), str)}
            names = sorted(urls)
        wanted = [n for n in names if LICENSE_FILE.match(n)][:MAX_FILES] + [n for n in names if NOTICE_FILE.match(n)]
        texts = await asyncio.gather(*(self._text(urls[n]) for n in wanted))
        found = [(n, t) for n, t in zip(wanted, texts, strict=True) if t and t.strip()]
        if root is None:   # LICENSE and LICENSE.txt can't both exist in practice, but keep the first
            found = _first_of_each(found)
        p.licence_files = [(n, t) for n, t in found if LICENSE_FILE.match(n)]
        p.notice_files = [(n, t) for n, t in found if NOTICE_FILE.match(n)]

    async def _registry_repository(self, p: Package) -> str | None:
        """For plans written before dependencies carried their repository."""
        if p.source == Source.GO:
            return repo_url(p.name)      # a github.com module path names its repository
        if p.source == Source.PYPI:
            url = f"https://pypi.org/pypi/{p.name}/json"
        elif p.source == Source.NPM:
            url = f"https://registry.npmjs.org/{p.name}/latest"
        elif p.source == Source.CRATES:
            url = crate_url(p.name)
        else:
            return None
        async with self._sem:
            try:
                r = await self.client.get(url)
                data = r.json() if r.status_code == 200 else None
            except (httpx.HTTPError, ValueError):
                return None
        if not isinstance(data, dict):
            return None
        if p.source == Source.CRATES:
            return (data.get("crate") or {}).get("repository")
        return pypi_repository(data.get("info") or {}) if p.source == Source.PYPI else npm_repository(data)


def _first_of_each(found: list[tuple[str, str]]) -> list[tuple[str, str]]:
    out, kinds = [], set()
    for n, t in found:
        kind = "notice" if NOTICE_FILE.match(n) else "licence"
        if kind not in kinds:
            kinds.add(kind)
            out.append((n, t))
    return out


def _licence_ids(expression: str | None, target: str) -> list[str]:
    """SPDX ids whose standard text applies: the alternative wheeling chose, with any exception."""
    if not expression:
        return []
    chosen = evaluate(expression, target).chosen or expression
    ids = []
    for part in re.split(r"\s+AND\s+", chosen.replace("(", " ").replace(")", " ")):
        for lic in re.split(r"\s+WITH\s+", part.strip()):
            if lic and not lic.startswith("LicenseRef-") and " OR " not in lic and lic not in ids:
                ids.append(lic)
    return ids


def copyright_lines(texts: list[str]) -> list[str]:
    """Copyright statements in licence and NOTICE files: a line that starts with "Copyright", "(c)"
    or "©" and has a year or an explicit (c)/© mark. Licence clauses ("copyright notice that…"),
    template lines ("[yyyy] [name of copyright owner]") and the FSF's own notice are skipped."""
    out: list[str] = []
    for text in texts:
        for line in text.splitlines():
            line = line.strip()
            if (_COPYRIGHT.match(line) and (_YEAR.search(line) or _MARKED.match(line))
                    and not _TEMPLATE.search(line) and "Free Software Foundation" not in line
                    and line not in out):
                out.append(line)
    return out[:MAX_COPYRIGHT]


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #
def _fence(text: str) -> str:
    ticks = "`" * max(3, max((len(m) for m in re.findall(r"`+", text)), default=0) + 1)
    return f"{ticks}text\n{text.strip()}\n{ticks}"


def to_markdown(n: Notices, today: date | None = None) -> str:
    plan, pkgs = n.plan, n.packages
    L = ["# Third-party notices", "",
         "This project uses the open-source packages below. Their licences ask that their licence "
         "text, copyright notices and NOTICE files go with the project; they are reproduced here.", "",
         f"_Generated by wheeling {__version__} on {(today or date.today()).isoformat()} from a build plan "
         f"for: {plan.idea}. A package's own distribution may carry more notices; check before you ship. "
         "Not legal advice._", ""]
    if not pkgs:
        return "\n".join(L + ["The plan has no picks, so there is nothing to list.", ""])

    standard = [p for p in pkgs if not p.licence_files and p.standard_texts]
    missing = [p for p in pkgs if not p.licence_files and not p.standard_texts]
    if standard or missing or n.issues:
        L += ["## ⚠️ Needs attention", ""]
        L += [f"- **{p.label}**: no licence file found, so the standard {', '.join(i for i, _ in p.standard_texts)} "
              "text is used. Add the copyright holder from the package's own files." for p in standard]
        L += [f"- **{p.label}**: no licence text found ({p.license or 'no licence'}). Get it from the "
              "package before you ship." for p in missing]
        L += [f"- {i}" for i in n.issues]
        L.append("")

    L += ["## Summary", "", "| Package | Version | Licence | Used by |", "|---|---|---|---|"]
    for p in pkgs:
        L.append(f"| {p.name} | {p.version or '—'} | {p.license or 'none found'} | {'; '.join(p.used_by)} |")
    L.append("")

    for p in pkgs:
        L += [f"## {p.label}", "", f"- Licence: {p.license or 'none found'}"]
        if p.repository:
            L.append(f"- Source: {p.repository}")
        L += [f"- {c}" for c in p.copyright]
        L.append("")
        for name, text in p.licence_files:
            L += [f"### {name}", "", _fence(text), ""]
        for lic, text in p.standard_texts:
            L += [f"### {lic} (standard text)", "", _fence(text), ""]
        for name, text in p.notice_files:
            L += [f"### {name}", "", _fence(text), ""]
    return "\n".join(L)
