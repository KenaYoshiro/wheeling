"""Glue: decomposition -> search -> evaluate -> pick -> cross-licence check -> BuildPlan."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence

import httpx

from wheeling import __version__
from wheeling.cache import CachingTransport, HttpCache, cache_disabled
from wheeling.licenses import check_combination
from wheeling.models import BuildPlan, Candidate, Component, ComponentPlan, Decomposition, ReuseMode
from wheeling.reuse import evaluate_candidate
from wheeling.search import SearchProvider, default_providers
from wheeling.trust import TrustPolicy

USABLE = (ReuseMode.DEPEND, ReuseMode.VENDOR)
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


async def plan_component(component: Component, stack: str, target_license: str,
                         providers: Sequence[SearchProvider], limit: int = 5,
                         policy: TrustPolicy | None = None) -> ComponentPlan:
    batches = await asyncio.gather(*(p.search(component, stack, limit) for p in providers))
    candidates = _dedupe([c for batch in batches for c in batch])
    evals = sorted((evaluate_candidate(c, stack, target_license, policy) for c in candidates),
                   key=lambda e: e.score, reverse=True)
    pick = next((e for e in evals if e.reuse_mode in USABLE), None)
    alternatives = [e for e in evals if e is not pick][:limit]
    return ComponentPlan(component=component, pick=pick, alternatives=alternatives,
                         status="reuse" if pick else "write")


async def build_plan(decomposition: Decomposition, target_license: str = "MIT",
                     providers: Sequence[SearchProvider] | None = None, limit: int = 5,
                     policy: TrustPolicy | None = None, use_cache: bool = True) -> BuildPlan:
    """Run the full v0.1 pipeline for an already-decomposed idea."""
    async with make_client(use_cache) as client:
        provs = list(providers) if providers is not None else default_providers(client)
        issues_before = [len(getattr(p, "issues", [])) for p in provs]
        # Run components concurrently but gently (GitHub search rate limits are tight).
        sem = asyncio.Semaphore(3)

        async def run(c: Component) -> ComponentPlan:
            async with sem:
                return await plan_component(c, decomposition.stack, target_license, provs, limit, policy)

        plans = await asyncio.gather(*(run(c) for c in decomposition.components))
        warnings = [w for p, n in zip(provs, issues_before, strict=True) for w in getattr(p, "issues", [])[n:]]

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
