"""End-to-end pipeline test with fake providers (no network)."""

from datetime import timedelta

import httpx

from wheeling.models import Candidate, Component, Decomposition, Source, utcnow
from wheeling.models import ReuseMode as M
from wheeling.pipeline import build_plan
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
