"""The contract every search provider keeps (task 3.5). No network: respx.

A provider must:
1. have a ``name`` and an ``issues`` list;
2. return [] without a single request for a stack it doesn't serve;
3. fill the fields the pipeline relies on: its own ``source``, a name, an https URL, ``is_package``
   (and a version when it is a package), increasing ``search_rank``s, no duplicate names;
4. never raise on network trouble (refused connection, timeout, server error, rate limit, a
   response that isn't JSON), and say in ``issues`` that results are missing;
5. treat "not found" (404) as an answer: drop the name, don't crash.

Each provider gets a working scenario built from recorded responses (Codeberg's search was turning
every request away when it was recorded, so its search answer wraps real repository answers); the
failure tests then break every request it makes. A new provider joins by adding itself to PROVIDERS.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import httpx
import pytest

from wheeling.models import FORGES, Candidate, Component, Source
from wheeling.search import (
    CodebergSearch,
    CratesSearch,
    GitHubSearch,
    GitLabSearch,
    GoSearch,
    MavenSearch,
    NpmSearch,
    PyPISearch,
    default_providers,
)
from wheeling.search.maven import SEARCHES


@dataclass
class Case:
    make: Callable[[httpx.AsyncClient], object]
    source: Source
    stack: str
    component: Component
    happy: Callable[[object, Callable], None]     # (respx_mock, recorded) -> routes for a working search
    other_stack: str = "cobol"


def comp(suggested=(), keywords=("pdf",)):
    return Component(id="c", name="Component", description="d", keywords=list(keywords),
                     suggested_packages=list(suggested))


# --------------------------------------------------------------------------- #
# Working scenarios, from recorded responses
# --------------------------------------------------------------------------- #
def github_ok(respx_mock, recorded):
    respx_mock.get("https://api.github.com/search/repositories").respond(200, json=recorded("github_search_pdf.json"))


def gitlab_ok(respx_mock, recorded):
    respx_mock.get("https://gitlab.com/api/v4/projects").respond(200, json=recorded("gitlab_search_pdf.json"))
    respx_mock.get(url__startswith="https://gitlab.com/api/v4/projects/").respond(
        200, json=recorded("gitlab_project_nextgenerator.json"))


def codeberg_ok(respx_mock, recorded):
    respx_mock.get("https://codeberg.org/api/v1/repos/search").respond(200, json=recorded("codeberg_search_repos.json"))
    respx_mock.get(url__regex=r"/contents$").respond(200, json=recorded("codeberg_contents_mergiraf.json"))
    respx_mock.get(url__startswith="https://codeberg.org/mergiraf/").respond(200, text=GPL_HEAD)


GPL_HEAD = "GNU GENERAL PUBLIC LICENSE\nVersion 3, 29 June 2007\n"


def pypi_ok(respx_mock, recorded):
    respx_mock.get("https://pypi.org/pypi/pyjwt/json").respond(200, json=recorded("pypi_pyjwt.json"))
    respx_mock.get(host="pypistats.org").respond(200, json={"data": {"last_month": 1000}})


def npm_ok(respx_mock, recorded):
    respx_mock.get("https://registry.npmjs.org/-/v1/search").respond(200, json=recorded("npm_search_pdf.json"))
    respx_mock.get("https://registry.npmjs.org/jspdf/latest").respond(200, json=recorded("npm_latest_jspdf.json"))
    respx_mock.get("https://registry.npmjs.org/jspdf").respond(200, json={"modified": "2026-11-01T00:00:00Z"})
    respx_mock.get(host="api.npmjs.org").respond(200, json={"downloads": 1000})


def crates_ok(respx_mock, recorded):
    respx_mock.get("https://crates.io/api/v1/crates").respond(200, json=recorded("crates_search_progress_bar.json"))
    respx_mock.get("https://crates.io/api/v1/crates/indicatif").respond(200, json=recorded("crates_indicatif.json"))
    respx_mock.get(url__regex=r"^https://crates\.io/api/v1/crates/[^/]+/[^/]+$").respond(
        200, json={"version": {"license": "MIT"}})


def go_ok(respx_mock, recorded):
    respx_mock.get("https://api.github.com/search/repositories").respond(200, json={"items": [
        {"full_name": "uber-go/zap", "html_url": "https://github.com/uber-go/zap", "stargazers_count": 24000,
         "license": {"spdx_id": "MIT"}, "pushed_at": "2026-11-01T00:00:00Z"},
        {"full_name": "o/not-go", "html_url": "https://github.com/o/not-go", "stargazers_count": 10}]})
    respx_mock.get("https://raw.githubusercontent.com/uber-go/zap/HEAD/go.mod").respond(
        200, text="module go.uber.org/zap\n")
    respx_mock.get("https://raw.githubusercontent.com/o/not-go/HEAD/go.mod").respond(404)
    respx_mock.get("https://proxy.golang.org/go.uber.org/zap/@latest").respond(
        200, json=recorded("goproxy_zap_latest.json"))
    respx_mock.get(url__startswith="https://api.deps.dev/v3/systems/go/").respond(
        200, json=recorded("depsdev_go_zap.json"))
    respx_mock.get(url__startswith="https://api.deps.dev/v3/projects/").respond(200, json={"starsCount": 24000})


def maven_ok(respx_mock, recorded):
    angus = "https://api.deps.dev/v3/systems/maven/packages/org.eclipse.angus%3Aangus-mail"
    respx_mock.get(SEARCHES[0]).respond(200, json={"response": {"docs": []}})
    respx_mock.get(angus).respond(200, json=recorded("depsdev_maven_angus_mail_package.json"))
    respx_mock.get(f"{angus}/versions/2.0.5").respond(200, json={
        "licenses": ["EPL-2.0"], "relatedProjects": [
            {"projectKey": {"id": "github.com/eclipse-ee4j/angus-mail"}, "relationType": "SOURCE_REPO"}]})
    respx_mock.get(url__startswith="https://api.deps.dev/v3/projects/").respond(
        200, json={"starsCount": 88, "openIssuesCount": 3})


PROVIDERS = {
    "github": Case(GitHubSearch, Source.GITHUB, "python", comp(), github_ok),
    "gitlab": Case(GitLabSearch, Source.GITLAB, "python", comp(), gitlab_ok),
    "codeberg": Case(CodebergSearch, Source.CODEBERG, "go", comp(keywords=("forge",)), codeberg_ok),
    "pypi": Case(PyPISearch, Source.PYPI, "python", comp(["pyjwt"]), pypi_ok),
    "npm": Case(NpmSearch, Source.NPM, "typescript", comp(["jspdf"]), npm_ok),
    "crates": Case(CratesSearch, Source.CRATES, "rust", comp(["indicatif"], ["progress bar"]), crates_ok),
    "go": Case(GoSearch, Source.GO, "go", comp(["go.uber.org/zap"], ["logging"]), go_ok, other_stack="python"),
    "maven": Case(MavenSearch, Source.MAVEN, "java", comp(["org.eclipse.angus:angus-mail"], ["email"]), maven_ok),
}
ALL = pytest.mark.parametrize("key", sorted(PROVIDERS))


async def run(case: Case, stack: str | None = None, limit: int = 3):
    async with httpx.AsyncClient() as client:
        provider = case.make(client)
        found = await provider.search(case.component, stack or case.stack, limit)
        return provider, found


def reported(provider) -> list[str]:
    """The provider's issues, and those of a provider it builds on (Go uses GitHub's search)."""
    inner = getattr(provider, "github", None)
    return list(provider.issues) + (list(inner.issues) if inner is not None else [])


def check_fields(found: list, source: Source) -> None:
    assert isinstance(found, list) and found, "the working scenario should find something"
    ranks = []
    for c in found:
        assert isinstance(c, Candidate)
        assert c.source == source
        assert c.name.strip() and c.url.startswith("https://"), c
        assert c.is_package is (source not in FORGES), c
        if c.is_package:
            assert c.latest_version, f"{c.name} has no version"
        assert c.license_raw is None or isinstance(c.license_raw, str)
        assert c.search_rank >= 0
        ranks.append(c.search_rank)
    assert ranks == sorted(set(ranks)), f"ranks must increase down the list: {ranks}"
    assert len({c.name.lower() for c in found}) == len(found), "duplicate names"


# --------------------------------------------------------------------------- #
# The contract
# --------------------------------------------------------------------------- #
def test_every_default_provider_is_covered():
    assert {p.name for p in default_providers(httpx.AsyncClient())} == set(PROVIDERS)


@ALL
def test_has_a_name_and_an_issue_list(key):
    provider = PROVIDERS[key].make(httpx.AsyncClient())
    assert provider.name == key and provider.issues == []


@ALL
async def test_other_stacks_cost_no_requests(key, respx_mock):
    case = PROVIDERS[key]
    if case.source in FORGES:
        pytest.skip("forges serve every stack (unknown ones without a language filter)")
    route = respx_mock.route()
    _, found = await run(case, stack=case.other_stack)
    assert found == [] and not route.called


@ALL
async def test_fills_the_required_fields(key, respx_mock, recorded):
    case = PROVIDERS[key]
    case.happy(respx_mock, recorded)
    provider, found = await run(case)
    check_fields(found, case.source)
    assert reported(provider) == []


FAILURES = {
    "refused": dict(side_effect=httpx.ConnectError("refused")),
    "timeout": dict(side_effect=httpx.ReadTimeout("slow")),
    "server error": dict(return_value=httpx.Response(500, text="boom")),
    "rate limit": dict(return_value=httpx.Response(429, headers={"Retry-After": "60"}, text="slow down")),
    "not json": dict(return_value=httpx.Response(200, text="<html>maintenance</html>")),
}


@ALL
@pytest.mark.parametrize("failure", sorted(FAILURES))
async def test_never_raises_and_reports_missing_results(key, failure, respx_mock):
    respx_mock.route().mock(**FAILURES[failure])
    provider, found = await run(PROVIDERS[key])
    assert found == []
    assert reported(provider), f"{key} returned nothing after '{failure}' without saying why"


@ALL
async def test_not_found_is_an_answer(key, respx_mock):
    respx_mock.route().respond(404, json={"message": "Not Found"})
    provider, found = await run(PROVIDERS[key])
    assert found == []
    assert all("Traceback" not in i for i in reported(provider))
