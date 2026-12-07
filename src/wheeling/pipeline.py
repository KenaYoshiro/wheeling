"""Glue: decomposition -> search -> evaluate -> pick -> cross-licence check -> BuildPlan."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence

import httpx

from wheeling import __version__
from wheeling.cache import CachingTransport, HttpCache, cache_disabled
from wheeling.licenses import check_combination
from wheeling.licenses.repo import RepoLicense, cross_check, github_repo
from wheeling.models import BuildPlan, Candidate, Component, ComponentPlan, Decomposition, Evaluation, ReuseMode, Source
from wheeling.reuse import evaluate_candidate
from wheeling.search import SearchProvider, default_providers
from wheeling.search.github import RepoLicenseLookup
from wheeling.trust import TrustPolicy

USABLE = (ReuseMode.DEPEND, ReuseMode.VENDOR)
MAX_REPO_CHECKS = 3  # per component: enough to settle a pick, gentle on GitHub's API limit
USER_AGENT = f"wheeling/{__version__} (+https://github.com/KenaYoshiro/wheeling)"


def make_client(use_cache: bool = True) -> httpx.AsyncClient:
    """HTTP client shared by all providers, with the on-disk cache unless turned off."""
    transport = CachingTransport(HttpCache()) if use_cache and not cache_disabled() else None
    return httpx.AsyncClient(timeout=20, headers={"User-Agent": USER_AGENT}, follow_redirects=True,
                             transport=transport)


def _dedupe(cands: list[Candidate]) -> list[Candidate]:
    seen, out = set(), []
    for c in cands:
        key = (c.source, c.name.lower())
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out


def _by_score(evals: list[Evaluation]) -> list[Evaluation]:
    return sorted(evals, key=lambda e: e.score, reverse=True)


async def _check_repo(e: Evaluation, stack: str, target_license: str, policy: TrustPolicy | None,
                      lookup: RepoLicenseLookup) -> Evaluation:
    """Re-evaluate a package after comparing its registry licence with its repository's LICENSE file."""
    c = e.candidate
    repo = github_repo(c.repository or c.url) if c.source != Source.GITHUB else None
    if repo is None:
        return e
    owner, name, subfolder = repo
    checked, spdx_id = await lookup.license(owner, name)
    if not checked:
        return e
    check = cross_check(c.license_raw, RepoLicense(f"{owner}/{name}", spdx_id, subfolder))
    new = evaluate_candidate(c, stack, target_license, policy, license_raw=check.effective)
    new.repo_license = spdx_id or "none"
    if check.message:
        new.license.warnings.insert(0, check.message)
    return new


async def _verify_picks(evals: list[Evaluation], stack: str, target_license: str, policy: TrustPolicy | None,
                        lookup: RepoLicenseLookup) -> list[Evaluation]:
    """Check the repository licence of the would-be pick; if that changes the ranking, check the next."""
    checked: set[tuple[str, str]] = set()

    def key(e: Evaluation) -> tuple[str, str]:
        return e.candidate.source, e.candidate.name

    def rescuable(e: Evaluation) -> bool:
        """No licence in the registry (or only "see LICENSE"), but otherwise fit: the repo may have one."""
        ids = {lic for part in (e.license.expression or "").split(" AND ") for lic in part.split(" OR ")}
        unmaintained = "archived" in e.trust.flags or any(f.startswith("stale") for f in e.trust.flags)
        return (not unmaintained and ids <= {"", "LicenseRef-see-license", "LicenseRef-file"}
                and key(e) not in checked and e.candidate.source != Source.GITHUB
                and github_repo(e.candidate.repository or e.candidate.url) is not None)

    for _ in range(MAX_REPO_CHECKS):
        top = next((e for e in evals if e.reuse_mode in USABLE or rescuable(e)), None)
        if top is None or key(top) in checked:
            break
        checked.add(key(top))
        new = await _check_repo(top, stack, target_license, policy, lookup)
        evals = _by_score([new if e is top else e for e in evals])
    return evals


async def plan_component(component: Component, stack: str, target_license: str,
                         providers: Sequence[SearchProvider], limit: int = 5,
                         policy: TrustPolicy | None = None,
                         repo_lookup: RepoLicenseLookup | None = None) -> ComponentPlan:
    batches = await asyncio.gather(*(p.search(component, stack, limit) for p in providers))
    candidates = _dedupe([c for batch in batches for c in batch])
    evals = _by_score([evaluate_candidate(c, stack, target_license, policy) for c in candidates])
    if repo_lookup is not None:
        evals = await _verify_picks(evals, stack, target_license, policy, repo_lookup)
    pick = next((e for e in evals if e.reuse_mode in USABLE), None)
    alternatives = [e for e in evals if e is not pick][:limit]
    return ComponentPlan(component=component, pick=pick, alternatives=alternatives,
                         status="reuse" if pick else "write")


async def build_plan(decomposition: Decomposition, target_license: str = "MIT",
                     providers: Sequence[SearchProvider] | None = None, limit: int = 5,
                     policy: TrustPolicy | None = None, use_cache: bool = True,
                     check_repo_licences: bool = True) -> BuildPlan:
    """Run the full pipeline for an already-decomposed idea.

    With ``check_repo_licences`` each package pick's registry licence is compared with the LICENSE
    file GitHub detects in its repository (one GitHub API request per checked package).
    """
    async with make_client(use_cache) as client:
        provs = list(providers) if providers is not None else default_providers(client)
        lookup = RepoLicenseLookup(client) if check_repo_licences else None
        issues_before = [len(getattr(p, "issues", [])) for p in provs]
        # Run components concurrently but gently (GitHub search rate limits are tight).
        sem = asyncio.Semaphore(3)

        async def run(c: Component) -> ComponentPlan:
            async with sem:
                return await plan_component(c, decomposition.stack, target_license, provs, limit, policy, lookup)

        plans = await asyncio.gather(*(run(c) for c in decomposition.components))
        warnings = [w for p, n in zip(provs, issues_before, strict=True) for w in getattr(p, "issues", [])[n:]]
        warnings += lookup.issues if lookup else []

    picks = [(p.component.name, p.pick.license.expression) for p in plans if p.pick]
    obligations = []
    for p in plans:
        if p.pick:
            obligations += [f"{p.pick.candidate.name}: {o}" for o in p.pick.license.obligations]

    return BuildPlan(
        idea=decomposition.idea, stack=decomposition.stack, target_license=target_license,
        components=list(plans), compatibility=check_combination(picks, target_license),
        obligations=obligations, warnings=list(dict.fromkeys(warnings)),
    )
