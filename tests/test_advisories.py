"""Known vulnerabilities from OSV.dev (task 2.5). No network: respx and a recorded response."""

import json

import httpx
import pytest

from wheeling.advisories import OSVClient, cvss3_score, cvss_rating, merge
from wheeling.models import Advisory, Candidate, Component, Decomposition, Source
from wheeling.models import ReuseMode as M
from wheeling.pipeline import build_plan
from wheeling.report import to_markdown
from wheeling.reuse import evaluate_candidate

OSV = "https://api.osv.dev/v1/query"


# --------------------------------------------------------------------------- #
# CVSS
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("vector,score", [
    ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H", 9.8),
    ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:C/C:H/I:H/A:H", 10.0),
    ("CVSS:3.1/AV:N/AC:L/PR:N/UI:R/S:C/C:L/I:L/A:N", 6.1),   # typical XSS
    ("CVSS:3.0/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:H/A:N", 7.5),
    ("CVSS:3.1/AV:L/AC:H/PR:H/UI:R/S:U/C:L/I:N/A:N", 1.8),
    ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:N", 0.0),
])
def test_cvss3_score(vector, score):
    assert cvss3_score(vector) == score


@pytest.mark.parametrize("vector", ["CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:H/VI:H/VA:H/SC:N/SI:N/SA:N",
                                    "CVSS:3.1/AV:X/AC:L", "nonsense", ""])
def test_cvss3_score_rejects_other_vectors(vector):
    assert cvss3_score(vector) is None


def test_cvss_rating():
    assert [cvss_rating(s) for s in (9.0, 7.0, 4.0, 0.1, 0.0)] == ["critical", "high", "medium", "low", "unknown"]


# --------------------------------------------------------------------------- #
# Merging OSV records
# --------------------------------------------------------------------------- #
@pytest.fixture
def pyjwt_150(recorded):
    return recorded("osv_pyjwt_1.5.0.json")


def test_merge_recorded_pyjwt(pyjwt_150):
    advisories = merge(pyjwt_150["vulns"], "pyjwt", "PyPI")
    assert len(pyjwt_150["vulns"]) == 22 and len(advisories) == 13  # GHSA + PYSEC duplicates merged
    top = advisories[0]
    assert top.id == "GHSA-ffc3-869f-jxw9" and top.severity == "critical" and top.cvss == 9.1
    assert {"CVE-2026-102268", "PYSEC-2026-4145"} <= set(top.aliases)
    assert top.url == "https://osv.dev/vulnerability/GHSA-ffc3-869f-jxw9"
    assert [a.severity for a in advisories] == sorted(
        (a.severity for a in advisories), key=["critical", "high", "medium", "low", "unknown"].index)
    by_id = {a.id: a for a in advisories}
    assert by_id["GHSA-ffqj-6fqr-9h24"].fixed_in == ["2.4.0"]      # the commit-hash range is skipped
    assert by_id["PYSEC-2025-183"].fixed_in == [">2.10.1"]          # last_affected
    assert by_id["GHSA-r9jw-mwhq-wp62"].aliases == ["CVE-2017-11424", "PYSEC-2017-24"]


def rec(id_, aliases=(), ghsa=None, vector=None, fixed=None, **kw):
    r = {"id": id_, "aliases": list(aliases), "summary": f"summary of {id_}",
         "affected": [{"package": {"name": "pkg", "ecosystem": "PyPI"},
                       "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"},
                                                                    *([{"fixed": fixed}] if fixed else [])]}]}]}
    if ghsa:
        r["database_specific"] = {"severity": ghsa}
    if vector:
        r["severity"] = [{"type": "CVSS_V3", "score": vector}]
    return r | kw


def test_merge_rules():
    advisories = merge([
        rec("PYSEC-1", aliases=["CVE-1"], vector="CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:H/A:N"),  # high
        rec("GHSA-1", aliases=["CVE-1"], ghsa="CRITICAL", fixed="2.0"),
        rec("GHSA-2", withdrawn="2026-01-01T00:00:00Z"),
        rec("OSV-3"),
        rec("GHSA-4", fixed="1.0", affected=[{"package": {"name": "other", "ecosystem": "PyPI"},
                                              "ranges": [{"type": "ECOSYSTEM", "events": [{"fixed": "9"}]}]}]),
    ], "pkg", "PyPI")
    assert [a.id for a in advisories] == ["GHSA-1", "GHSA-4", "OSV-3"]
    first = advisories[0]
    assert first.severity == "critical" and first.cvss == 7.5 and first.fixed_in == ["2.0"]  # the worse rating wins
    assert first.aliases == ["CVE-1", "PYSEC-1"]
    assert advisories[1].fixed_in == []          # fix listed only for another package
    assert advisories[2].severity == "unknown"


# --------------------------------------------------------------------------- #
# Client
# --------------------------------------------------------------------------- #
async def query(source=Source.PYPI, name="pyjwt", version="1.5.0"):
    async with httpx.AsyncClient() as client:
        osv = OSVClient(client)
        return await osv.advisories(source, name, version), osv.issues


async def test_client_queries_the_version(respx_mock, pyjwt_150):
    route = respx_mock.post(OSV).respond(200, json=pyjwt_150)
    advisories, issues = await query()
    assert json.loads(route.calls.last.request.content) == {
        "package": {"name": "pyjwt", "ecosystem": "PyPI"}, "version": "1.5.0"}
    assert len(advisories) == 13 and issues == []


async def test_client_no_vulnerabilities(respx_mock):
    respx_mock.post(OSV).respond(200, json={})
    assert await query(version="2.14.0") == ([], [])


async def test_client_follows_pages(respx_mock):
    route = respx_mock.post(OSV)
    route.side_effect = [httpx.Response(200, json={"vulns": [rec("GHSA-1")], "next_page_token": "p2"}),
                         httpx.Response(200, json={"vulns": [rec("GHSA-2")]})]
    advisories, _ = await query()
    assert [a.id for a in advisories] == ["GHSA-1", "GHSA-2"]
    assert json.loads(route.calls.last.request.content)["page_token"] == "p2"


async def test_client_npm_ecosystem(respx_mock):
    route = respx_mock.post(OSV).respond(200, json={})
    await query(Source.NPM, "lodash", "4.17.20")
    assert json.loads(route.calls.last.request.content)["package"]["ecosystem"] == "npm"


@pytest.mark.parametrize("source,version", [(Source.GITHUB, "1.0"), (Source.PYPI, None)])
async def test_client_skips_what_it_cannot_check(respx_mock, source, version):
    route = respx_mock.post(OSV)
    assert await query(source, version=version) == (None, [])
    assert not route.called


@pytest.mark.parametrize("response", [httpx.Response(503), httpx.Response(200, text="not json"),
                                      httpx.ConnectTimeout("slow")])
async def test_client_failure_is_an_issue(respx_mock, response):
    route = respx_mock.post(OSV)
    if isinstance(response, Exception):
        route.side_effect = response
    else:
        route.return_value = response
    advisories, issues = await query()
    assert advisories is None and "pyjwt 1.5.0" in issues[0]


# --------------------------------------------------------------------------- #
# Effect on reuse and on the plan
# --------------------------------------------------------------------------- #
def pkg(name, version="1.0", rank=0, lic="MIT"):
    return Candidate(source=Source.PYPI, name=name, url=f"https://example.com/{name}", license_raw=lic,
                     monthly_downloads=5_000_000, is_package=True, latest_version=version, search_rank=rank)


def adv(severity, fixed=("2.0",)):
    return Advisory(id=f"GHSA-{severity}", severity=severity, fixed_in=list(fixed), url="https://osv.dev/x")


def test_critical_without_fix_is_do_not_use():
    e = evaluate_candidate(pkg("x"), "python", "MIT", advisories=[adv("critical", fixed=())])
    assert e.reuse_mode == M.DO_NOT_USE and "no fixed release" in e.reasons[0]


def test_serious_advisories_lower_the_score_but_keep_the_mode():
    clean = evaluate_candidate(pkg("x"), "python", "MIT", advisories=[])
    one = evaluate_candidate(pkg("x"), "python", "MIT", advisories=[adv("high")])
    many = evaluate_candidate(pkg("x"), "python", "MIT", advisories=[adv("critical")] + [adv("high")] * 5)
    assert one.reuse_mode == many.reuse_mode == M.DEPEND
    assert clean.score - one.score == pytest.approx(0.1)
    assert clean.score - many.score == pytest.approx(0.3)    # capped
    assert "1 high or critical vulnerability affects 1.0" in one.reasons[0]


def test_lower_severity_is_a_note():
    e = evaluate_candidate(pkg("x"), "python", "MIT", advisories=[adv("medium"), adv("low")])
    clean = evaluate_candidate(pkg("x"), "python", "MIT", advisories=[])
    assert e.score == clean.score and e.reasons == ["2 lower-severity advisories affect 1.0."]


class FakeProvider:
    name = "fake"

    def __init__(self, cands):
        self.cands = cands

    async def search(self, component, stack, limit=5):
        return self.cands


DECOMP = Decomposition(idea="x", stack="python", components=[
    Component(id="auth", name="Auth", description="JWT auth", keywords=["jwt"])])


async def test_deliberately_vulnerable_old_version_is_caught(respx_mock, pyjwt_150):
    """The release plan's check: an old PyJWT with known critical and high issues."""
    respx_mock.post(OSV).respond(200, json=pyjwt_150)
    plan = await build_plan(DECOMP, "MIT", providers=[FakeProvider([pkg("pyjwt", "1.5.0")])],
                            check_dependencies=False)

    pick = plan.components[0].pick
    assert pick.advisories and pick.advisories[0].severity == "critical"
    assert any("high or critical" in r for r in pick.reasons)
    md = to_markdown(plan)
    assert "## ⚠️ Security advisories" in md and "**pyjwt 1.5.0**" in md
    assert "[GHSA-ffc3-869f-jxw9](https://osv.dev/vulnerability/GHSA-ffc3-869f-jxw9) (critical, CVSS 9.1" in md
    assert "⚠️ 13 advisories (critical)" in md


async def test_unfixed_critical_moves_the_pick(respx_mock):
    def answer(request):
        name = json.loads(request.content)["package"]["name"]
        vulns = [rec("GHSA-bad", ghsa="CRITICAL", affected=[])] if name == "broken" else []
        return httpx.Response(200, json={"vulns": vulns})

    respx_mock.post(OSV).mock(side_effect=answer)
    plan = await build_plan(DECOMP, "MIT", providers=[FakeProvider([pkg("broken"), pkg("sound", rank=1)])],
                            check_dependencies=False)
    comp = plan.components[0]
    assert comp.pick.candidate.name == "sound" and comp.pick.advisories == []
    assert comp.alternatives[0].candidate.name == "broken" and comp.alternatives[0].reuse_mode == M.DO_NOT_USE


async def test_failed_check_is_a_plan_warning(respx_mock):
    respx_mock.post(OSV).respond(500)
    plan = await build_plan(DECOMP, "MIT", providers=[FakeProvider([pkg("x")])], check_dependencies=False)
    assert plan.components[0].pick.advisories is None
    assert any("known vulnerabilities" in w for w in plan.warnings)


async def test_advisory_check_can_be_turned_off(respx_mock):
    route = respx_mock.post(OSV)
    plan = await build_plan(DECOMP, "MIT", providers=[FakeProvider([pkg("x")])], check_advisories=False,
                            check_dependencies=False)
    assert plan.components[0].pick.advisories is None and not route.called
