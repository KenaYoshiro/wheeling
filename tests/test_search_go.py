"""Go modules (task 3.2): GitHub hits turned into modules, suggested paths verified on
proxy.golang.org, go.mod dependencies and the Go paths of the other checks.
No network: respx and recorded proxy.golang.org / deps.dev responses."""

import asyncio
import json
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from wheeling.advisories import OSVClient
from wheeling.dependencies import DependencyLookup
from wheeling.models import Candidate, Component, Decomposition, Dependency, DependencyCheck, Source, utcnow
from wheeling.models import ReuseMode as M
from wheeling.pipeline import _dedupe, build_plan
from wheeling.report import _dependency_line
from wheeling.reuse import evaluate_candidate
from wheeling.search import default_providers
from wheeling.search.github import GitHubSearch
from wheeling.search.golang import GoSearch, escape, is_module_path, module_of, requirements
from wheeling.trust import assess

PROXY = "https://proxy.golang.org"
DD = "https://api.deps.dev"
GH_SEARCH = "https://api.github.com/search/repositories"
RAW = "https://raw.githubusercontent.com"
BATCH = f"{DD}/v3alpha/versionbatch"
ZAP_MOD = (Path(__file__).parent / "fixtures" / "goproxy_zap.mod").read_text()


def comp(suggested=(), keywords=("structured logging",)):
    return Component(id="log", name="Logging", description="d", keywords=list(keywords),
                     suggested_packages=list(suggested))


def hit(full_name, stars=1000, lic="MIT"):
    return {"full_name": full_name, "html_url": f"https://github.com/{full_name}", "description": f"{full_name} repo",
            "license": {"spdx_id": lic}, "stargazers_count": stars, "open_issues_count": 7,
            "pushed_at": "2026-11-01T00:00:00Z", "archived": False}


def latest(version, origin=None, time="2026-10-01T00:00:00Z"):
    body = {"Version": version, "Time": time}
    if origin:
        body["Origin"] = {"VCS": "git", "URL": origin}
    return body


@pytest.fixture
def no_licences(respx_mock):
    """deps.dev knows nothing unless a test says otherwise."""
    respx_mock.get(url__startswith=f"{DD}/v3/systems/").respond(404)


async def run(component, stack="go", limit=3):
    async with httpx.AsyncClient() as client:
        provider = GoSearch(client)
        return await provider.search(component, stack, limit), provider


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def test_escape_and_module_paths():
    assert escape("github.com/BurntSushi/toml") == "github.com/!burnt!sushi/toml"
    assert is_module_path("go.uber.org/zap") and is_module_path("github.com/spf13/cobra")
    assert not is_module_path("cobra") and not is_module_path("gopkg.in")


def test_go_mod_parsing():
    go_mod = ZAP_MOD
    assert module_of(go_mod) == "go.uber.org/zap"
    reqs = requirements(go_mod)
    assert ("go.uber.org/multierr", "v1.10.0", True) in reqs
    assert ("gopkg.in/yaml.v3", "v3.0.1", False) in reqs and len(reqs) == 8
    assert requirements('module x\n\nrequire github.com/a/b v1.2.3\nrequire "github.com/c/d" v0.1.0 // indirect\n') \
        == [("github.com/a/b", "v1.2.3", True), ("github.com/c/d", "v0.1.0", False)]


# --------------------------------------------------------------------------- #
# Search
# --------------------------------------------------------------------------- #
async def test_github_hits_with_a_published_go_mod_become_modules(respx_mock, recorded):
    route = respx_mock.get(GH_SEARCH).respond(200, json={"items": [hit("uber-go/zap", 24000), hit("o/tool")]})
    respx_mock.get(f"{RAW}/uber-go/zap/HEAD/go.mod").respond(200, text="module go.uber.org/zap\n\ngo 1.19\n")
    respx_mock.get(f"{RAW}/o/tool/HEAD/go.mod").respond(404)        # not a Go module: stays a GitHub hit only
    respx_mock.get(f"{PROXY}/go.uber.org/zap/@latest").respond(200, json=recorded("goproxy_zap_latest.json"))
    respx_mock.get(f"{DD}/v3/systems/go/packages/go.uber.org%2Fzap/versions/v1.28.0").respond(
        200, json=recorded("depsdev_go_zap.json"))
    [zap], provider = await run(comp())

    assert "language:Go" in route.calls.last.request.url.params["q"]
    assert zap.source == Source.GO and zap.is_package and zap.name == "go.uber.org/zap"
    assert zap.url == "https://pkg.go.dev/go.uber.org/zap" and zap.repository == "https://github.com/uber-go/zap"
    assert zap.latest_version == "v1.28.0" and zap.license_raw == "MIT"
    assert zap.stars == 24000 and zap.monthly_downloads is None and zap.last_activity.year == 2026
    assert provider.issues == []


async def test_suggested_paths_go_first_and_are_verified(respx_mock, no_licences):
    respx_mock.get(GH_SEARCH).respond(200, json={"items": [hit("rs/zerolog")]})
    respx_mock.get(f"{RAW}/rs/zerolog/HEAD/go.mod").respond(200, text="module github.com/rs/zerolog\n")
    respx_mock.get(f"{PROXY}/github.com/rs/zerolog/@latest").respond(200, json=latest("v1.35.1"))
    respx_mock.get(f"{PROXY}/go.uber.org/zap/@latest").respond(
        200, json=latest("v1.28.0", "https://github.com/uber-go/zap"))
    respx_mock.get(f"{PROXY}/github.com/no/such/@latest").respond(404, text="not found")
    project = respx_mock.get(f"{DD}/v3/projects/github.com%2Fuber-go%2Fzap").respond(
        200, json={"starsCount": 24697, "openIssuesCount": 150, "license": "MIT", "description": "Fast logging"})
    cands, _ = await run(comp(["github.com/no/such", "go.uber.org/zap", "made-up-name"]))

    assert [(c.name, c.search_rank) for c in cands] == [("go.uber.org/zap", 0), ("github.com/rs/zerolog", 1)]
    zap = cands[0]
    assert project.called and zap.stars == 24697 and zap.license_raw == "MIT"      # from deps.dev's project
    assert zap.repository == "https://github.com/uber-go/zap"                         # from the proxy's Origin


async def test_bare_suggestion_matching_a_hit_goes_first(respx_mock, no_licences):
    respx_mock.get(GH_SEARCH).respond(200, json={"items": [hit("rs/zerolog"), hit("spf13/cobra")]})
    for repo in ("rs/zerolog", "spf13/cobra"):
        respx_mock.get(f"{RAW}/{repo}/HEAD/go.mod").respond(200, text=f"module github.com/{repo}\n")
        respx_mock.get(f"{PROXY}/github.com/{repo}/@latest").respond(200, json=latest("v1.0.0"))
    cands, _ = await run(comp(["cobra"]))
    assert [c.name for c in cands] == ["github.com/spf13/cobra", "github.com/rs/zerolog"]


async def test_one_github_request_for_both_providers(respx_mock, no_licences):
    route = respx_mock.get(GH_SEARCH).respond(200, json={"items": [hit("rs/zerolog")]})
    respx_mock.get(f"{RAW}/rs/zerolog/HEAD/go.mod").respond(200, text="module github.com/rs/zerolog\n")
    respx_mock.get(f"{PROXY}/github.com/rs/zerolog/@latest").respond(200, json=latest("v1.35.1"))
    async with httpx.AsyncClient() as client:
        github = GitHubSearch(client)
        repos, mods = await asyncio.gather(github.search(comp(), "go"),
                                         GoSearch(client, github).search(comp(), "go"))
    assert route.call_count == 1 and repos[0].source == Source.GITHUB and mods[0].source == Source.GO


async def test_proxy_failure_is_an_issue(respx_mock, no_licences):
    respx_mock.get(GH_SEARCH).respond(200, json={"items": []})
    respx_mock.get(f"{PROXY}/go.uber.org/zap/@latest").respond(502)
    cands, provider = await run(comp(["go.uber.org/zap"]))
    assert cands == []
    assert provider.issues == ["proxy.golang.org lookup failed for 'go.uber.org/zap' (HTTPStatusError), "
                               "so it couldn't be checked."]


async def test_only_for_go(respx_mock):
    route = respx_mock.route()
    cands, _ = await run(comp(["go.uber.org/zap"]), stack="rust")
    assert cands == [] and not route.called


def test_registered_by_default_and_sharing_github():
    providers = default_providers(httpx.AsyncClient())
    go = next(p for p in providers if isinstance(p, GoSearch))
    assert go.github is next(p for p in providers if isinstance(p, GitHubSearch))


def test_github_copy_of_a_package_is_dropped():
    pkg = Candidate(source=Source.GO, name="github.com/rs/zerolog", url="https://pkg.go.dev/github.com/rs/zerolog",
                    repository="https://github.com/rs/zerolog", is_package=True)
    repo = Candidate(source=Source.GITHUB, name="rs/zerolog", url="https://github.com/RS/zerolog", is_package=False)
    other = Candidate(source=Source.GITHUB, name="o/other", url="https://github.com/o/other", is_package=False)
    assert _dedupe([repo, pkg, other]) == [pkg, other]


def test_long_quiet_modules_are_judged_by_stars():
    c = Candidate(source=Source.GO, name="github.com/o/done", url="https://pkg.go.dev/github.com/o/done",
                  stars=5000, open_issues=10, is_package=True, last_activity=utcnow() - timedelta(days=1200))
    assert assess(c).status == "finished"
    assert assess(c.model_copy(update={"stars": 50})).status == "stale"


# --------------------------------------------------------------------------- #
# Dependencies: the go.mod, licences from deps.dev
# --------------------------------------------------------------------------- #
def batch_answer(request):
    reqs = json.loads(request.content)["requests"]
    lic = {"github.com/stretchr/testify": ["MIT"], "go.uber.org/multierr": ["MIT"], "gopkg.in/yaml.v3": [
        "MIT AND Apache-2.0"]}
    return httpx.Response(200, json={"responses": [
        {"request": r, "version": {"versionKey": r["versionKey"], "licenses": lic.get(r["versionKey"]["name"], [])}}
        for r in reqs]})


async def test_module_dependencies_come_from_its_go_mod(respx_mock):
    respx_mock.get(f"{PROXY}/go.uber.org/zap/@v/v1.28.0.mod").respond(200, text=ZAP_MOD)
    route = respx_mock.post(BATCH).mock(side_effect=batch_answer)
    graph = respx_mock.get(url__regex=r":dependencies$")
    async with httpx.AsyncClient() as client:
        result = await DependencyLookup(client).check(Source.GO, "go.uber.org/zap", "v1.28.0")

    assert not graph.called and route.called
    assert json.loads(route.calls.last.request.content)["requests"][0]["versionKey"]["system"] == "GO"
    assert result.source == "go.mod" and not result.approximate
    assert len(result.dependencies) == 8 and sum(d.direct for d in result.dependencies) == 4
    yaml = next(d for d in result.dependencies if d.name == "gopkg.in/yaml.v3")
    assert (yaml.version, yaml.license, yaml.direct) == ("v3.0.1", "MIT AND Apache-2.0", False)
    assert next(d for d in result.dependencies if d.name == "go.uber.org/goleak").license is None


async def test_old_go_mod_is_approximate(respx_mock):
    respx_mock.get(f"{PROXY}/github.com/o/old/@v/v1.0.0.mod").respond(
        200, text="module github.com/o/old\n\ngo 1.15\n\nrequire github.com/a/b v1.0.0\n")
    respx_mock.post(BATCH).mock(side_effect=batch_answer)
    async with httpx.AsyncClient() as client:
        result = await DependencyLookup(client).check(Source.GO, "github.com/o/old", "v1.0.0")
    assert result.approximate
    c = Candidate(source=Source.GO, name="github.com/o/old", url="https://pkg.go.dev/github.com/o/old",
                  license_raw="MIT", stars=5000, is_package=True, latest_version="v1.0.0")
    e = evaluate_candidate(c, "go", "MIT", dependencies=result)
    assert "Its go.mod predates Go 1.17, so it may not list every indirect dependency." in e.reasons


async def test_missing_go_mod_is_an_issue(respx_mock):
    respx_mock.get(url__regex=r"\.mod$").respond(404)
    async with httpx.AsyncClient() as client:
        lookup = DependencyLookup(client)
        assert await lookup.check(Source.GO, "github.com/o/x", "v1.0.0") is None
    assert lookup.issues and "github.com/o/x v1.0.0" in lookup.issues[0]


async def test_vendored_go_repository(respx_mock):
    respx_mock.get(f"{RAW}/o/tool/HEAD/go.mod").respond(
        200, text="module example.com/tool\n\ngo 1.22\n\nrequire (\n\tgo.uber.org/multierr v1.10.0\n"
                  "\tgopkg.in/yaml.v3 v3.0.1 // indirect\n)\n")
    respx_mock.post(BATCH).mock(side_effect=batch_answer)
    async with httpx.AsyncClient() as client:
        result = await DependencyLookup(client).check_repo("o", "tool", "go")
    assert (result.source, result.manifest, result.version, result.approximate) == ("repository", "go.mod",
                                                                                     "HEAD", False)
    assert [(d.name, d.license, d.direct) for d in result.dependencies] == [
        ("go.uber.org/multierr", "MIT", True), ("gopkg.in/yaml.v3", "MIT AND Apache-2.0", False)]
    c = Candidate(source=Source.GITHUB, name="o/tool", url="https://github.com/o/tool", license_raw="MIT", stars=900,
                  is_package=False)
    e = evaluate_candidate(c, "go", "MIT", dependencies=result)
    assert "Dependencies are the modules its go.mod requires at HEAD." in e.reasons


async def test_vendored_repository_of_a_published_module_uses_its_release(respx_mock):
    respx_mock.get(f"{RAW}/rs/zerolog/HEAD/go.mod").respond(200, text="module github.com/rs/zerolog\n\ngo 1.21\n")
    respx_mock.get(f"{PROXY}/github.com/rs/zerolog/@latest").respond(200, json=latest("v1.35.1"))
    respx_mock.get(f"{PROXY}/github.com/rs/zerolog/@v/v1.35.1.mod").respond(
        200, text="module github.com/rs/zerolog\n\ngo 1.21\n\nrequire go.uber.org/multierr v1.10.0\n")
    respx_mock.post(BATCH).mock(side_effect=batch_answer)
    async with httpx.AsyncClient() as client:
        result = await DependencyLookup(client).check_repo("rs", "zerolog", "go")
    assert result.source == "go.mod" and result.version == "v1.35.1" and len(result.dependencies) == 1


# --------------------------------------------------------------------------- #
# Advisories, report and the pipeline
# --------------------------------------------------------------------------- #
async def test_advisories_use_the_go_ecosystem(respx_mock):
    route = respx_mock.post("https://api.osv.dev/v1/query").respond(200, json={"vulns": []})
    async with httpx.AsyncClient() as client:
        assert await OSVClient(client).advisories(Source.GO, "golang.org/x/net", "v0.1.0") == []
    assert json.loads(route.calls.last.request.content)["package"] == {"name": "golang.org/x/net", "ecosystem": "Go"}


class FakeProvider:
    name = "fake"

    def __init__(self, cands):
        self.cands = cands

    async def search(self, component, stack, limit=5):
        return self.cands


async def test_go_modules_are_dependencies_in_a_go_stack():
    c = Candidate(source=Source.GO, name="go.uber.org/zap", url="https://pkg.go.dev/go.uber.org/zap",
                  license_raw="MIT", stars=24000, is_package=True, latest_version="v1.28.0")
    d = Decomposition(idea="x", stack="go", components=[comp()])
    plan = await build_plan(d, "MIT", providers=[FakeProvider([c])], check_repo_licences=False,
                            check_advisories=False, check_dependencies=False)
    assert plan.components[0].pick.reuse_mode == M.DEPEND


def test_report_counts_the_whole_go_mod():
    d = DependencyCheck(version="v1", source="go.mod", dependencies=[
        Dependency(name="a", license="MIT", direct=True), Dependency(name="b", license="MIT", direct=False)])
    assert _dependency_line(d) == "Dependencies: 2 (1 direct), licensed MIT ×2."
