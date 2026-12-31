"""End-to-end pipeline test with fake providers (no network)."""

from datetime import timedelta

import httpx

from wheeling.models import Candidate, Component, Decomposition, Dependency, DependencyCheck, Source, utcnow
from wheeling.models import ReuseMode as M
from wheeling.pipeline import Verifiers, build_plan, plan_component
from wheeling.report import to_markdown
from wheeling.reuse import evaluate_candidate

RECENT = utcnow() - timedelta(days=20)
OLD = utcnow() - timedelta(days=1500)


class FakeProvider:
    name = "fake"

    def __init__(self, data: dict[str, list[Candidate]]):
        self.data = data

    async def search(self, component, stack, limit=5):
        return self.data.get(component.id, [])[:limit]


def cand(name, lic, source=Source.PYPI, rank=0, **kw):
    defaults = dict(stars=None, monthly_downloads=5_000_000, last_activity=RECENT,
                    is_package=source != Source.GITHUB)
    defaults.update(kw)
    return Candidate(source=source, name=name, url=f"https://example.com/{name}", license_raw=lic,
                     search_rank=rank, **defaults)


DATA = {
    "auth": [cand("gpl-auth", "GPL-3.0-only", rank=0), cand("pyjwt", "MIT", rank=1)],
    "pdf": [cand("someone/pdfgen", None, source=Source.GITHUB, stars=900)],  # no licence
    "queue": [cand("oldqueue", "MIT", last_activity=OLD), cand("rq", "BSD-2-Clause", rank=1)],
}
DECOMP = Decomposition(idea="Invoicing SaaS", stack="python", components=[
    Component(id="auth", name="Auth", description="JWT auth", keywords=["jwt"]),
    Component(id="pdf", name="PDF invoices", description="Render PDFs", keywords=["pdf"]),
    Component(id="queue", name="Job queue", description="Background jobs", keywords=["queue"]),
])


async def test_plan_respects_licences_and_health():
    plan = await build_plan(DECOMP, "MIT", providers=[FakeProvider(DATA)])
    by_id = {p.component.id: p for p in plan.components}

    # GPL ranked first but is blocked for an MIT project; MIT alternative is picked.
    assert by_id["auth"].pick.candidate.name == "pyjwt"
    assert by_id["auth"].pick.reuse_mode == M.DEPEND
    gpl = next(a for a in by_id["auth"].alternatives if a.candidate.name == "gpl-auth")
    assert gpl.reuse_mode == M.REFERENCE

    # Unlicensed repo can only be referenced -> component must be written.
    assert by_id["pdf"].status == "write"

    # Stale project downgraded; maintained one picked.
    assert by_id["queue"].pick.candidate.name == "rq"

    assert plan.compatibility == []
    md = to_markdown(plan)
    assert "2** of 3 components" in md and "pyjwt" in md


async def test_gpl_project_can_use_gpl():
    plan = await build_plan(DECOMP, "GPL-3.0-or-later", providers=[FakeProvider(DATA)])
    auth = next(p for p in plan.components if p.component.id == "auth")
    assert auth.pick.reuse_mode == M.DEPEND


class FlakyProvider(FakeProvider):
    """Finds candidates but reports one failed search per run, like a rate-limited GitHub."""

    def __init__(self, data):
        super().__init__(data)
        self.issues: list[str] = []

    async def search(self, component, stack, limit=5):
        if component.id == "pdf":
            self.issues.append("GitHub search was rate-limited for 'pdf', so it has no GitHub results.")
            self.issues.append("GitHub search was rate-limited for 'pdf', so it has no GitHub results.")
        return await super().search(component, stack, limit)


async def test_search_issues_become_plan_warnings():
    provider = FlakyProvider(DATA)
    plan = await build_plan(DECOMP, "MIT", providers=[provider, FakeProvider({})])
    assert plan.warnings == ["GitHub search was rate-limited for 'pdf', so it has no GitHub results."]  # deduped
    md = to_markdown(plan)
    assert "Search incomplete" in md and "rate-limited for 'pdf'" in md

    # A reused provider only contributes issues from the new run.
    provider.issues.append("old issue from somewhere else")
    again = await build_plan(DECOMP, "MIT", providers=[provider])
    assert again.warnings == plan.warnings


async def test_clean_run_has_no_warnings():
    plan = await build_plan(DECOMP, "MIT", providers=[FakeProvider(DATA)])
    assert plan.warnings == [] and "Search incomplete" not in to_markdown(plan)


async def test_verify_candidate_runs_every_pick_check(monkeypatch):
    """Integration verifies an alternative with the same checks as a pick before trying it."""
    from wheeling import pipeline
    seen = {}

    async def fake_verify(e, stack, target, policy, checks):
        seen.update(stack=stack, target=target, repo=checks.repo, osv=checks.osv, deps=checks.deps)
        return e

    monkeypatch.setattr(pipeline, "_verify", fake_verify)
    e = evaluate_candidate(Candidate(source=Source.PYPI, name="x", url="https://pypi.org/project/x/",
                                     license_raw="MIT", is_package=True), "python", "MIT")
    async with httpx.AsyncClient() as client:
        assert await pipeline.verify_candidate(e, "python", "MIT", client) is e
    assert seen["stack"] == "python" and all(seen[k] is not None for k in ("repo", "osv", "deps"))


# --------------------------------------------------------------------------- #
# Repositories nobody uses, and malware lures (found in a live run)
# --------------------------------------------------------------------------- #
LURE = "Set or get a YAML front-matter key in markdown files.\n\nSetup & download: https://telegra.ph/axldxzx-08-10"


def repo(stars, description="", **kw):
    return cand("o/r", "MIT", source=Source.GITLAB, stars=stars, monthly_downloads=None, is_package=False,
                description=description, **kw)


def test_a_hardly_used_repository_is_reference_only():
    from wheeling.policy import policy_from_dict
    e = evaluate_candidate(repo(1), "python", "MIT")
    assert e.reuse_mode == M.REFERENCE and any("Only 1 star:" in r for r in e.reasons)
    assert evaluate_candidate(repo(20), "python", "MIT").reuse_mode == M.VENDOR
    lower = policy_from_dict({"health": {"min_stars": 1}})          # your minimum replaces the default
    assert evaluate_candidate(repo(1), "python", "MIT", lower).reuse_mode == M.VENDOR


def test_a_lure_is_never_used_even_under_a_loose_policy():
    from wheeling.policy import policy_from_dict
    for policy in (None, policy_from_dict({"health": {"min_stars": 0}})):
        e = evaluate_candidate(repo(0, LURE), "python", "MIT", policy)
        assert e.reuse_mode == M.DO_NOT_USE and any("malware lure" in r for r in e.reasons)
        assert not any("telegra.ph" in r for r in e.reasons)


def test_ordinary_download_links_are_not_lures():
    for c in [repo(5_000, LURE), repo(0, "Download: https://github.com/o/r/releases"), repo(0, "Downloads files fast"),
              repo(0, "Docs: https://example.com")]:
        assert evaluate_candidate(c, "python", "MIT").reuse_mode != M.DO_NOT_USE


async def test_a_lure_is_not_picked_nor_shown_in_the_report():
    plan = await build_plan(DECOMP, "MIT", providers=[FakeProvider({"auth": [repo(0, LURE)]})])
    assert plan.components[0].status == "write" and "telegra.ph" not in to_markdown(plan)
    assert "example.com/o/r" not in to_markdown(plan)


async def pick_for(suggested: list[str], *cands: Candidate, checks=None) -> str:
    c = Component(id="x", name="Charts", description="Bar charts", keywords=["charts"], suggested_packages=suggested)
    plan = await plan_component(c, "python", "MIT", [FakeProvider({"x": list(cands)})], limit=10, checks=checks)
    assert all(0 <= e.score <= 1 for e in [plan.pick, *plan.alternatives])
    return plan.pick.candidate.name


async def test_ruled_out_suggestions_do_not_push_the_next_one_down():
    repo = cand("some/charts", "MIT", source=Source.GITHUB, stars=20_000, monthly_downloads=None)
    paid = [cand("paid-a", "Proprietary"), cand("paid-b", "GPL-3.0-only", rank=1)]
    assert await pick_for(["paid-a", "paid-b", "chart.py"], *paid, cand("chart-py", "MIT", rank=2), repo) == "chart-py"


async def test_suggested_packages_rank_before_search_hits_in_the_order_given():
    hit, one, two = cand("hit", "MIT"), cand("one", "MIT", rank=3), cand("two", "MIT", rank=1)
    assert await pick_for(["one", "two"], hit, two, one) == "one"
    assert await pick_for([], hit, two, one) == "hit"


async def test_a_healthy_search_hit_still_beats_a_hardly_used_suggestion():
    weak = cand("weak", "MIT", monthly_downloads=20, last_activity=utcnow() - timedelta(days=600))
    repo = cand("some/charts", "MIT", source=Source.GITHUB, stars=50_000, monthly_downloads=None)
    assert await pick_for(["weak"], weak, repo) == "some/charts"


async def test_a_suggestion_ruled_out_when_verified_makes_room():
    class Deps:
        async def check(self, source, name, version):
            bad = name == "one"
            return DependencyCheck(version="1", source="deps.dev", dependencies=[
                Dependency(name="d", license="GPL-3.0-only" if bad else "MIT", direct=True)])

    found = await pick_for(["one", "two"], cand("one", "MIT"), cand("two", "MIT", rank=1), cand("hit", "MIT", rank=2),
                           checks=Verifiers(deps=Deps()))
    assert found == "two"


async def test_a_repository_that_does_something_else_is_only_for_reading():
    browser = cand("coleifer/sqlite-web", "MIT", source=Source.GITHUB, stars=4_000, description="SQLite browser")
    c = Component(id="x", name="SQLite persistence", description="d", keywords=["sqlite"])
    plan = await plan_component(c, "python", "MIT", [FakeProvider({"x": [browser]})])
    assert plan.status == "write" and plan.alternatives[0].reuse_mode == M.REFERENCE
    assert "description doesn't say" in plan.alternatives[0].reasons[-1]
