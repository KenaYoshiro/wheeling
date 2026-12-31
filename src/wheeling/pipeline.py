"""Glue: decomposition -> search -> evaluate -> pick -> cross-licence check -> BuildPlan."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Sequence
from dataclasses import dataclass

import httpx

from wheeling import __version__
from wheeling.advisories import OSVClient
from wheeling.cache import CachingTransport, HttpCache, cache_disabled
from wheeling.dependencies import DependencyLookup
from wheeling.licenses import check_combination
from wheeling.licenses.repo import RepoLicense, cross_check, forge_repo, github_repo
from wheeling.models import (
    FORGES,
    BuildPlan,
    Candidate,
    CompatibilityIssue,
    Component,
    ComponentPlan,
    Decomposition,
    Evaluation,
    ReuseMode,
)
from wheeling.policy import DEFAULT, Policy
from wheeling.reuse import AS_REPORTED, MODE_BONUS, evaluate_candidate, relevance
from wheeling.search import SearchProvider, default_providers
from wheeling.search.base import STACK_REGISTRY, fits, normalise_stack
from wheeling.search.github import RepoLookup

USABLE = (ReuseMode.DEPEND, ReuseMode.VENDOR)
MAX_CHECKS = 3  # would-be picks verified per component: enough to settle a pick, gentle on GitHub's API limit
USER_AGENT = f"wheeling/{__version__} (+https://github.com/KenaYoshiro/wheeling)"


def make_client(use_cache: bool = True) -> httpx.AsyncClient:
    """HTTP client shared by all providers, with the on-disk cache unless turned off."""
    transport = CachingTransport(HttpCache()) if use_cache and not cache_disabled() else None
    return httpx.AsyncClient(timeout=20, headers={"User-Agent": USER_AGENT}, follow_redirects=True,
                             transport=transport)


def _dedupe(cands: list[Candidate]) -> list[Candidate]:
    """Each candidate once. A repository that a package in the results comes from is dropped: you'd
    install the package rather than copy its source. So is the same owner/name found on a second
    forge (usually a mirror): the first provider's copy stays, and GitHub is searched first."""
    published = {r.path.lower() for c in cands
                 if c.is_package and c.source not in FORGES and (r := forge_repo(c.repository))}
    seen, repos, out = set(), set(), []
    for c in cands:
        if c.source in FORGES and (r := forge_repo(c.url)):
            if r.path.lower() in published or r.path.lower() in repos:
                continue
            repos.add(r.path.lower())
        key = (c.source, c.name.lower())
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out


def _ranked(evals: list[Evaluation], component: Component) -> list[Evaluation]:
    """Best first. Packages suggested for the component rank before search hits, in the order given, and ones you
    can't use don't count: ``chart.js`` isn't a worse match because the two names before it are commercial."""
    def norm(name: str) -> str:
        return re.sub(r"[-_.]+", "-", name).lower()      # PyPI's rule for the same name

    def key(e: Evaluation) -> tuple[str, str]:
        return e.candidate.source, e.candidate.name

    names = [norm(n) for n in component.suggested_packages]
    usable = [e for e in evals if e.candidate.source not in FORGES and e.reuse_mode in USABLE
              and norm(e.candidate.name) in names]
    usable.sort(key=lambda e: names.index(norm(e.candidate.name)))
    first = {key(e): i for i, e in enumerate(usable)}

    def rescore(e: Evaluation) -> Evaluation:
        old = e.candidate.search_rank
        new = first.get(key(e), old + bool(first))
        return e.model_copy(update={"score": round(e.score + relevance(new) - relevance(old), 3)})

    return sorted(map(rescore, evals), key=lambda e: e.score, reverse=True)


@dataclass
class Verifiers:
    """Checks run on would-be picks only, because each costs requests: None = turned off."""

    repo: RepoLookup | None = None
    osv: OSVClient | None = None
    deps: DependencyLookup | None = None

    def __bool__(self) -> bool:
        return any((self.repo, self.osv, self.deps))


async def _value(x):
    return x


async def _verify(e: Evaluation, stack: str, target_license: str, policy: Policy | None,
                  checks: Verifiers) -> Evaluation:
    """Re-evaluate a would-be pick with what its listing alone doesn't tell: the LICENSE file in its
    repository, known vulnerabilities in its latest version, and the licences of its dependencies."""
    c = e.candidate
    repo = github_repo(c.repository or c.url) if c.source not in FORGES else None
    repo_task = checks.repo.repo(repo[0], repo[1]) if checks.repo and repo else _value(None)
    osv_task = checks.osv.advisories(c.source, c.name, c.latest_version) if checks.osv else _value(None)
    if checks.deps is None:
        deps_task = _value(None)
    elif c.source in FORGES and (r := forge_repo(c.url)):
        deps_task = checks.deps.check_repo(r.owner, r.name, STACK_REGISTRY.get(stack.lower()), host=r.host)
    else:
        deps_task = checks.deps.check(c.source, c.name, c.latest_version)
    info, advisories, dependencies = await asyncio.gather(repo_task, osv_task, deps_task)

    license_raw: object = AS_REPORTED
    repo_license, note = None, None
    if info is not None and repo is not None:
        check = cross_check(c.license_raw, RepoLicense(f"{repo[0]}/{repo[1]}", info.license, repo[2]))
        license_raw, repo_license, note = check.effective, info.license or "none", check.message
    if info is None and advisories is None and dependencies is None:
        return e
    new = evaluate_candidate(c, stack, target_license, policy, license_raw=license_raw, advisories=advisories,
                             dependencies=dependencies, repo=info)
    new.repo_license = repo_license
    if note:
        new.license.warnings.insert(0, note)
    return new


def _check_fit(e: Evaluation, component: Component) -> Evaluation:
    """A repository whose own words don't say it's this component is something to read, not to copy from."""
    c = e.candidate
    if c.source not in FORGES or e.reuse_mode != ReuseMode.VENDOR or fits(component, f"{c.name} {c.description}"):
        return e
    return e.model_copy(update={
        "reuse_mode": ReuseMode.REFERENCE,
        "score": round(e.score - MODE_BONUS[ReuseMode.VENDOR] + MODE_BONUS[ReuseMode.REFERENCE], 3),
        "reasons": [*e.reasons, "Found by searching, and its description doesn't say it does this: reference only."]})


def _repo_of(c: Candidate) -> tuple[str, str, bool] | None:
    return github_repo(c.repository or c.url) if c.source not in FORGES else None


async def _check_quiet(evals: list[Evaluation], stack: str, target_license: str, policy: Policy | None,
                       lookup: RepoLookup) -> list[Evaluation]:
    """Packages held back only because they haven't released for a long time: look at their
    repository before ranking, so a finished library (or one still getting commits) isn't passed over."""
    def quiet(e: Evaluation) -> bool:
        return (e.trust.status == "stale" and _repo_of(e.candidate) is not None
                and bool(set(USABLE) & set(e.license.allowed_modes)))

    async def recheck(e: Evaluation) -> Evaluation:
        owner, name, _ = _repo_of(e.candidate)  # type: ignore[misc]
        info = await lookup.repo(owner, name)
        return e if info is None else evaluate_candidate(e.candidate, stack, target_license, policy, repo=info)

    return list(await asyncio.gather(*(recheck(e) if quiet(e) else _value(e) for e in evals)))


async def _verify_picks(evals: list[Evaluation], component: Component, stack: str, target_license: str,
                        policy: Policy | None, checks: Verifiers) -> list[Evaluation]:
    """Rank the candidates and verify the would-be pick; if that changes the ranking, verify the next one."""
    checked: set[tuple[str, str]] = set()

    def key(e: Evaluation) -> tuple[str, str]:
        return e.candidate.source, e.candidate.name

    def rescuable(e: Evaluation) -> bool:
        """No licence in the registry (or only "see LICENSE"), but otherwise fit: the repo may have one."""
        ids = {lic for part in (e.license.expression or "").split(" AND ") for lic in part.split(" OR ")}
        unmaintained = "archived" in e.trust.flags or any(f.startswith("stale") for f in e.trust.flags)
        return (checks.repo is not None and not unmaintained
                and ids <= {"", "LicenseRef-see-license", "LicenseRef-file"}
                and key(e) not in checked and e.candidate.source not in FORGES
                and github_repo(e.candidate.repository or e.candidate.url) is not None)

    for _ in range(MAX_CHECKS):
        best = next((key(e) for e in _ranked(evals, component) if e.reuse_mode in USABLE or rescuable(e)), None)
        if best is None or best in checked:
            break
        checked.add(best)
        evals = [await _verify(e, stack, target_license, policy, checks) if key(e) == best else e for e in evals]
    return _ranked(evals, component)


async def plan_component(component: Component, stack: str, target_license: str,
                         providers: Sequence[SearchProvider], limit: int = 5,
                         policy: Policy | None = None, checks: Verifiers | None = None) -> ComponentPlan:
    batches = await asyncio.gather(*(p.search(component, stack, limit) for p in providers))
    candidates = _dedupe([c for batch in batches for c in batch])
    evals = [_check_fit(evaluate_candidate(c, stack, target_license, policy), component) for c in candidates]
    if checks and checks.repo:
        evals = await _check_quiet(evals, stack, target_license, policy, checks.repo)
    evals = await _verify_picks(evals, component, stack, target_license, policy, checks or Verifiers())
    pick = next((e for e in evals if e.reuse_mode in USABLE), None)
    alternatives = [e for e in evals if e is not pick][:limit]
    return ComponentPlan(component=component, pick=pick, alternatives=alternatives,
                         status="reuse" if pick else "write")


async def build_plan(decomposition: Decomposition, target_license: str = "MIT",
                     providers: Sequence[SearchProvider] | None = None, limit: int = 5,
                     policy: Policy | None = None, use_cache: bool = True,
                     check_repo_licences: bool = True, check_advisories: bool = True,
                     check_dependencies: bool = True) -> BuildPlan:
    """Run the full pipeline for an already-decomposed idea.

    With ``check_repo_licences`` each package pick's registry licence is compared with the LICENSE
    file GitHub detects in its repository (one GitHub API request per checked package). With
    ``check_advisories`` each package pick's latest version is checked on OSV.dev for known
    vulnerabilities. With ``check_dependencies`` each package pick's dependency tree is read from
    deps.dev and every dependency's licence is checked too.
    """
    policy = policy or DEFAULT
    stack, stack_warning = normalise_stack(decomposition.stack)
    async with make_client(use_cache) as client:
        provs = list(providers) if providers is not None else default_providers(client)
        checks = Verifiers(repo=RepoLookup(client) if check_repo_licences else None,
                           osv=OSVClient(client) if check_advisories else None,
                           deps=DependencyLookup(client) if check_dependencies else None)
        issues_before = [len(getattr(p, "issues", [])) for p in provs]
        # Run components concurrently but gently (GitHub search rate limits are tight).
        sem = asyncio.Semaphore(3)

        async def run(c: Component) -> ComponentPlan:
            async with sem:
                return await plan_component(c, stack, target_license, provs, limit, policy, checks)

        plans = await asyncio.gather(*(run(c) for c in decomposition.components))
        warnings = [w for p, n in zip(provs, issues_before, strict=True) for w in getattr(p, "issues", [])[n:]]
        warnings = ([stack_warning] if stack_warning else []) + warnings
        warnings += [w for v in (checks.repo, checks.osv, checks.deps) if v for w in v.issues]

    compatibility, obligations = licence_summary(plans, target_license, policy)

    return BuildPlan(
        idea=decomposition.idea, stack=stack, target_license=target_license,
        components=list(plans), compatibility=compatibility, obligations=obligations,
        warnings=list(dict.fromkeys(warnings)),
        policy={"source": policy.source, "summary": policy.summary(), **policy.settings} if policy.source else None,
    )


def licence_summary(plans: Sequence[ComponentPlan], target_license: str,
                    policy: Policy | None = None) -> tuple[list[CompatibilityIssue], list[str]]:
    """The plan-wide licence check of the picks (and their dependencies), and their obligations.
    Recomputed when integration replaces a pick."""
    policy = policy or DEFAULT
    picks: list[tuple[str, str | None]] = []
    obligations: list[str] = []
    for p in plans:
        if p.pick:
            picks.append((p.component.name, p.pick.license.expression))
            deps = p.pick.dependencies.dependencies if p.pick.dependencies else []
            picks += [(f"{p.component.name} (via {d.name})", d.license) for d in deps if d.license]
            obligations += [f"{p.pick.candidate.name}: {o}" for o in p.pick.license.obligations]
    return check_combination(picks, target_license, policy.rules), obligations


async def verify_candidate(e: Evaluation, stack: str, target_license: str, client: httpx.AsyncClient,
                           policy: Policy | None = None) -> Evaluation:
    """The checks a pick gets (repository licence, advisories, dependency licences) for one more
    candidate: an alternative that integration is about to try in place of a failed pick."""
    checks = Verifiers(repo=RepoLookup(client), osv=OSVClient(client), deps=DependencyLookup(client))
    return await _verify(e, stack, target_license, policy, checks)
