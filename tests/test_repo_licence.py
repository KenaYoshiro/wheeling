"""Registry licence vs the repository's LICENSE file (task 2.4). No network: respx."""

import asyncio

import httpx
import pytest

from wheeling.licenses.repo import RepoLicense, cross_check, github_repo
from wheeling.models import Candidate, Component, Decomposition, Source
from wheeling.models import ReuseMode as M
from wheeling.pipeline import build_plan
from wheeling.report import to_markdown
from wheeling.search.github import RepoLookup


# --------------------------------------------------------------------------- #
# Pure rules
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("url,expected", [
    ("https://github.com/jpadilla/pyjwt", ("jpadilla", "pyjwt", False)),
    ("https://github.com/psf/requests.git", ("psf", "requests", False)),
    ("git@github.com:org/repo.git", ("org", "repo", False)),
    ("https://github.com/babel/babel/tree/main/packages/babel-core", ("babel", "babel", True)),
    ("https://github.com/org/repo#readme", ("org", "repo", False)),
    ("https://gitlab.com/org/repo", None),
    ("https://pypi.org/project/x/", None),
    (None, None),
])
def test_github_repo(url, expected):
    assert github_repo(url) == expected


def repo(spdx_id, subfolder=False):
    return RepoLicense("org/pkg", spdx_id, subfolder)


@pytest.mark.parametrize("registry,repo_id", [
    ("MIT", "MIT"),
    ("GPL-3.0-or-later", "GPL-3.0"),              # GitHub doesn't say -only / -or-later
    ("MIT OR Apache-2.0", "Apache-2.0"),          # GitHub reports one licence of a dual licence
    ("License :: OSI Approved :: MIT License", "MIT"),
    ("GPL-2.0-only WITH Classpath-exception-2.0", "GPL-2.0"),
])
def test_match_is_silent(registry, repo_id):
    check = cross_check(registry, repo(repo_id))
    assert check.status == "match" and check.message is None and check.effective == registry


def test_mismatch_applies_both():
    check = cross_check("MIT", repo("GPL-3.0"))
    assert check.status == "mismatch"
    assert check.effective == "(MIT) AND (GPL-3.0-only)"
    assert "registry says MIT" in check.message and "GPL-3.0-only" in check.message


def test_mismatch_in_a_monorepo_says_so():
    assert "subfolder" in cross_check("MIT", repo("Apache-2.0", subfolder=True)).message


@pytest.mark.parametrize("registry", [None, "", "UNKNOWN", "SEE LICENSE IN LICENSE", "LICENSE.txt"])
def test_repo_fills_in_a_missing_or_pointer_licence(registry):
    check = cross_check(registry, repo("BSD-3-Clause"))
    assert check.status == "filled" and check.effective == "BSD-3-Clause"
    assert "so wheeling uses that" in check.message


def test_no_licence_file_is_a_note_only():
    check = cross_check("MIT", repo(None))
    assert check.status == "no-file" and check.effective == "MIT" and "no licence file" in check.message
    assert cross_check(None, repo(None)).message is None  # nothing new to say


def test_unidentified_file_is_a_note_only():
    check = cross_check("MIT", repo("NOASSERTION"))
    assert check.status == "unidentified" and check.effective == "MIT" and "can't identify" in check.message


# --------------------------------------------------------------------------- #
# GitHub lookup
# --------------------------------------------------------------------------- #
@pytest.fixture
def lic_route(respx_mock):
    return respx_mock.get(host="api.github.com", path__regex=r"^/repos/[^/]+/[^/]+$")


async def lookup(owner="jpadilla", name="pyjwt", token=None):
    async with httpx.AsyncClient() as client:
        lk = RepoLookup(client, token=token)
        return await lk.license(owner, name), lk.issues


async def test_lookup_reads_the_repository(lic_route, recorded):
    lic_route.respond(200, json=recorded("github_repo_pyjwt.json"))
    async with httpx.AsyncClient() as client:
        info = await RepoLookup(client).repo("jpadilla", "pyjwt")
    assert info.license == "MIT" and not info.archived and info.stars == 5734 and info.open_issues == 92
    assert info.pushed_at.year == 2026
    assert await lookup() == ((True, "MIT"), [])


async def test_lookup_no_licence_file(lic_route):
    lic_route.respond(200, json={"full_name": "o/r", "license": None})
    assert await lookup() == ((True, None), [])


async def test_lookup_unidentified(lic_route):
    lic_route.respond(200, json={"license": {"key": "other", "spdx_id": "NOASSERTION"}})
    assert (await lookup())[0] == (True, "NOASSERTION")


async def test_missing_repository_is_not_checked(lic_route):
    lic_route.respond(404, json={"message": "Not Found"})
    assert await lookup() == ((False, None), [])


async def test_each_repository_is_fetched_once(lic_route, recorded):
    lic_route.respond(200, json=recorded("github_repo_pyjwt.json"))
    async with httpx.AsyncClient() as client:
        lk = RepoLookup(client)
        await asyncio.gather(lk.repo("jpadilla", "pyjwt"), lk.repo("JPadilla", "PyJWT"),
                             lk.license("jpadilla", "pyjwt"))
    assert lic_route.call_count == 1


async def test_lookup_rate_limit_is_reported_once_and_skips_later_calls(lic_route):
    lic_route.respond(403, headers={"x-ratelimit-remaining": "0"}, json={"message": "API rate limit exceeded"})
    async with httpx.AsyncClient() as client:
        lk = RepoLookup(client)
        assert await lk.license("a", "b") == (False, None)
        assert await lk.license("c", "d") == (False, None)
    assert lic_route.call_count == 1
    assert len(lk.issues) == 1 and "GITHUB_TOKEN" in lk.issues[0]


async def test_lookup_server_error(lic_route):
    lic_route.respond(500)
    (checked, _), issues = await lookup()
    assert not checked and "HTTP 500" in issues[0]


async def test_lookup_sends_token(lic_route, recorded):
    lic_route.respond(200, json=recorded("github_repo_pyjwt.json"))
    await lookup(token="t0ken")
    assert lic_route.calls.last.request.headers["Authorization"] == "Bearer t0ken"


# --------------------------------------------------------------------------- #
# In the plan
# --------------------------------------------------------------------------- #
class FakeProvider:
    name = "fake"

    def __init__(self, cands):
        self.cands = cands

    async def search(self, component, stack, limit=5):
        return self.cands


def pkg(name, lic, repo_url, rank):
    return Candidate(source=Source.PYPI, name=name, url=repo_url, license_raw=lic, monthly_downloads=5_000_000,
                     last_activity=None, is_package=True, search_rank=rank)


DECOMP = Decomposition(idea="x", stack="python", components=[
    Component(id="auth", name="Auth", description="JWT auth", keywords=["jwt"])])


async def test_mismatch_moves_the_pick_and_is_shown(respx_mock):
    respx_mock.get("https://api.github.com/repos/org/claims-mit").respond(
        200, json={"license": {"spdx_id": "GPL-3.0"}})
    respx_mock.get("https://api.github.com/repos/org/really-mit").respond(
        200, json={"license": {"spdx_id": "MIT"}})
    cands = [pkg("claims-mit", "MIT", "https://github.com/org/claims-mit", 0),
             pkg("really-mit", "MIT", "https://github.com/org/really-mit", 1)]
    plan = await build_plan(DECOMP, "MIT", providers=[FakeProvider(cands)])

    comp = plan.components[0]
    assert comp.pick.candidate.name == "really-mit" and comp.pick.repo_license == "MIT"
    bad = comp.alternatives[0]
    assert bad.candidate.name == "claims-mit" and bad.reuse_mode == M.REFERENCE
    assert bad.repo_license == "GPL-3.0" and bad.candidate.license_raw == "MIT"  # what the registry said
    assert bad.license.warnings[0].startswith("Licence mismatch")
    assert plan.warnings == []


async def test_repo_licence_rescues_a_package_without_metadata(respx_mock):
    respx_mock.get("https://api.github.com/repos/org/quiet").respond(
        200, json={"license": {"spdx_id": "Apache-2.0"}})
    plan = await build_plan(DECOMP, "MIT", providers=[FakeProvider(
        [pkg("quiet", None, "https://github.com/org/quiet", 0)])])

    pick = plan.components[0].pick
    assert pick.reuse_mode == M.DEPEND and pick.license.expression == "Apache-2.0"
    assert "so wheeling uses that" in to_markdown(plan)


async def test_failed_lookup_keeps_registry_licence_and_warns(respx_mock):
    respx_mock.get("https://api.github.com/repos/org/pkg").respond(502)
    plan = await build_plan(DECOMP, "MIT", providers=[FakeProvider(
        [pkg("pkg", "MIT", "https://github.com/org/pkg", 0)])])

    assert plan.components[0].pick.reuse_mode == M.DEPEND
    assert plan.components[0].pick.repo_license is None
    assert any("org/pkg" in w for w in plan.warnings)


async def test_repo_check_can_be_turned_off(respx_mock):
    route = respx_mock.get(host="api.github.com")
    plan = await build_plan(DECOMP, "MIT", providers=[FakeProvider(
        [pkg("pkg", "MIT", "https://github.com/org/pkg", 0)])], check_repo_licences=False)
    assert plan.components[0].pick is not None and not route.called
