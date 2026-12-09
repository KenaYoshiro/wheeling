"""Swap a component's pick for the next suitable candidate (task 4.7: ``find_alternative``).

For an agent (or a person) who finds that a pick doesn't fit (its API is wrong for the job, it
failed in the sandbox, it's too heavy), ``find_alternative`` sets it aside and picks the next
usable alternative from the plan, verified like a pick (repository licence, advisories, dependency
licences, policy). Candidates that already failed in the sandbox, or that the caller excludes, are
skipped. When the plan's alternatives run out, the component is searched again with a wider net.

The component's integration becomes "pending" (its earlier attempts are kept), so the next
``wheeling integrate`` checks the new pick and adds to the same history.
"""

from __future__ import annotations

from collections.abc import Sequence

import httpx

from wheeling.models import BuildPlan, ComponentPlan, Evaluation, Integration
from wheeling.pipeline import USABLE, Verifiers, licence_summary, plan_component, verify_candidate
from wheeling.policy import Policy
from wheeling.search import SearchProvider, default_providers
from wheeling.search.github import RepoLookup

SEARCH_LIMIT = 10


class NoSuchComponent(ValueError):
    pass


def _key(e: Evaluation) -> str:
    return e.candidate.name.lower()


def component(plan: BuildPlan, component_id: str) -> ComponentPlan:
    for cp in plan.components:
        if cp.component.id == component_id:
            return cp
    ids = ", ".join(cp.component.id for cp in plan.components)
    raise NoSuchComponent(f"No component '{component_id}' in the plan. Its components: {ids}.")


def _failed(cp: ComponentPlan) -> set[str]:
    attempts = cp.integration.attempts if cp.integration else []
    return {a.candidate.split(":", 1)[-1].lower() for a in attempts if not a.ok}


async def find_alternative(plan: BuildPlan, component_id: str, client: httpx.AsyncClient, *,
                           reason: str | None = None, exclude: Sequence[str] = (), policy: Policy | None = None,
                           providers: Sequence[SearchProvider] | None = None,
                           search: bool = True) -> Evaluation | None:
    """Replace the component's pick in ``plan`` (in place) with the next suitable candidate and return
    it; None when nothing suitable is left (the component is then "write")."""
    cp = component(plan, component_id)
    old = cp.pick
    skip = _failed(cp) | {x.lower() for x in exclude} | ({_key(old)} if old else set())
    seen: list[Evaluation] = ([old] if old else []) + list(cp.alternatives)

    async def first_usable(pool: list[Evaluation]) -> Evaluation | None:
        for e in pool:
            if _key(e) in skip or e.reuse_mode not in USABLE:
                continue
            if e.advisories is None and e.dependencies is None:
                e = await verify_candidate(e, plan.stack, plan.target_license, client, policy)
                if e.reuse_mode not in USABLE:
                    skip.add(_key(e))
                    continue
            return e
        return None

    chosen = await first_usable(list(cp.alternatives))
    if chosen is None and search:
        checks = Verifiers(repo=RepoLookup(client))
        found = await plan_component(cp.component, plan.stack, plan.target_license,
                                     providers if providers is not None else default_providers(client),
                                     SEARCH_LIMIT, policy, checks)
        fresh = [e for e in ([found.pick] if found.pick else []) + found.alternatives
                 if _key(e) not in {_key(s) for s in seen}]
        seen += fresh
        chosen = await first_usable(fresh)

    why = f" ({reason})" if reason else ""
    history = cp.integration.attempts if cp.integration else []
    if chosen is not None:
        cp.pick, cp.status = chosen, "reuse"
        note = f"{old.candidate.name} set aside{why}; {chosen.candidate.name} not checked in the sandbox yet." \
            if old else f"{chosen.candidate.name} not checked in the sandbox yet."
        cp.integration = Integration(status="pending", attempts=history, note=note)
    else:
        cp.pick, cp.status = None, "write"
        note = (f"{old.candidate.name} set aside{why}; " if old else "") + "no other suitable candidate was found."
        cp.integration = Integration(status="failed", attempts=history, note=f"{note} Write this part.")
    cp.alternatives = [e for e in seen if chosen is None or _key(e) != _key(chosen)]
    plan.compatibility, plan.obligations = licence_summary(plan.components, plan.target_license, policy)
    return chosen
