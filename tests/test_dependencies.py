"""Dependency trees and their licences (task 2.6). No network: respx and recorded deps.dev responses."""

import json
import re

import httpx
import pytest

from wheeling.dependencies import DependencyLookup, is_prerelease
from wheeling.models import Candidate, Component, Decomposition, Dependency, DependencyCheck, Source
from wheeling.models import ReuseMode as M
from wheeling.pipeline import build_plan
from wheeling.report import to_markdown
from wheeling.reuse import evaluate_candidate

DD = "https://api.deps.dev"
BATCH = f"{DD}/v3alpha/versionbatch"
GRAPH = re.compile(r"^https://api\.deps\.dev/v3/systems/(\w+)/packages/([^/]+)/versions/([^/]+):dependencies$")


@pytest.mark.parametrize("version,pre", [
    ("1.0.0", False), ("70.0", False), ("2.0.post1", False),
    ("1.0.0.dev6", True), ("2.0.0rc1", True), ("3.0a2", True), ("1.0.0-beta.1", True), ("5.0.0b3", True),
])
def test_is_prerelease(version, pre):
    assert is_prerelease(version) is pre


# --------------------------------------------------------------------------- #
# Helpers to fake deps.dev
# --------------------------------------------------------------------------- #
def graph(*nodes: tuple[str, str, str], system="PYPI") -> dict:
    """A :dependencies answer: the package itself, then (name, version, relation) nodes."""
    return {"nodes": [{"versionKey": {"system": system, "name": "self", "version": "1.0"}, "relation": "SELF"}]
            + [{"versionKey": {"system": system, "name": n, "version": v}, "relation": r, "errors": []}
               for n, v, r in nodes], "edges": [], "error": ""}


def batch(licences: dict[str, list[str]]) -> dict:
    return {"responses": [{"request": {"versionKey": {"name": n}},
                           "version": {"versionKey": {"name": n, "version": "1.0"}, "licenses": lics}}
                          for n, lics in licences.items()]}


async def check(source=Source.PYPI, name="pkg", version="1.0"):
    async with httpx.AsyncClient() as client:
        lookup = DependencyLookup(client)
        return await lookup.check(source, name, version), lookup.issues


# --------------------------------------------------------------------------- #
# deps.dev
# --------------------------------------------------------------------------- #
async def test_tree_for_the_exact_version(respx_mock, recorded):
    respx_mock.get(f"{DD}/v3/systems/pypi/packages/fastapi/versions/0.162.4:dependencies").respond(
        200, json=recorded("depsdev_fastapi_0.162.4_dependencies.json"))
    route = respx_mock.post(BATCH).respond(200, json=recorded("depsdev_versionbatch_fastapi.json"))
    result, issues = await check(name="fastapi", version="0.162.4")

    assert issues == [] and result.source == "deps.dev" and not result.approximate
    by_name = {d.name: d for d in result.dependencies}
    assert len(by_name) == 10
    assert by_name["starlette"].direct and not by_name["idna"].direct
    assert by_name["typing-extensions"].license == "PSF-2.0"
    assert by_name["starlette"].repository == "https://github.com/kludex/starlette"
    assert {d.license_source for d in result.dependencies} == {"deps.dev"}
    sent = json.loads(route.calls.last.request.content)["requests"]
    assert len(sent) == 10 and sent[0]["versionKey"]["system"] == "PYPI"


async def test_latest_without_a_tree_uses_the_newest_resolved_release(respx_mock, recorded):
    """Recorded: fastapi 0.165.2 had no tree yet; deps.dev had resolved releases up to 0.162.4."""
    package = recorded("depsdev_fastapi_package.json")
    published = {v["versionKey"]["version"]: v["publishedAt"] for v in package["versions"]}
    resolved_until = published["0.162.4"]
    tree = recorded("depsdev_fastapi_0.162.4_dependencies.json")

    def answer(request):
        version = GRAPH.match(str(request.url)).group(3)
        return httpx.Response(200, json=tree) if published.get(version, "") <= resolved_until else \
            httpx.Response(404, text="dependencies not found")

    probes = respx_mock.get(url__regex=GRAPH.pattern).mock(side_effect=answer)
    respx_mock.get(f"{DD}/v3/systems/pypi/packages/fastapi").respond(200, json=package)
    respx_mock.post(BATCH).respond(200, json=recorded("depsdev_versionbatch_fastapi.json"))
    result, _ = await check(name="fastapi", version="0.165.2")

    assert result.version == "0.162.4" and result.approximate and len(result.dependencies) == 10
    assert probes.call_count <= 10


async def test_non_standard_licence_is_read_from_the_registry(respx_mock):
    respx_mock.get(url__regex=GRAPH.pattern).respond(200, json=graph(("jinja2", "3.1.4", "DIRECT"),
                                                                     ("markupsafe", "3.0.2", "INDIRECT")))
    respx_mock.post(BATCH).respond(200, json=batch({"jinja2": ["non-standard"], "markupsafe": []}))
    respx_mock.get("https://pypi.org/pypi/jinja2/3.1.4/json").respond(200, json={"info": {
        "license": "", "classifiers": ["License :: OSI Approved :: BSD License"]}})
    respx_mock.get("https://pypi.org/pypi/markupsafe/3.0.2/json").respond(404)
    result, issues = await check()

    jinja, markupsafe = result.dependencies
    assert (jinja.license, jinja.license_source) == ("BSD-3-Clause", "registry")
    assert markupsafe.license is None and markupsafe.license_source is None and issues == []


async def test_batch_pages_are_followed(respx_mock):
    respx_mock.get(url__regex=GRAPH.pattern).respond(200, json=graph(("a", "1.0", "DIRECT"), ("b", "1.0", "DIRECT")))
    route = respx_mock.post(BATCH)
    route.side_effect = [httpx.Response(200, json=batch({"a": ["MIT"]}) | {"nextPageToken": "p2"}),
                         httpx.Response(200, json=batch({"b": ["Apache-2.0"]}))]
    result, _ = await check()
    assert [d.license for d in result.dependencies] == ["MIT", "Apache-2.0"]
    assert json.loads(route.calls.last.request.content)["pageToken"] == "p2"


async def test_several_licences_all_apply(respx_mock):
    respx_mock.get(url__regex=GRAPH.pattern).respond(200, json=graph(("a", "1.0", "DIRECT")))
    respx_mock.post(BATCH).respond(200, json=batch({"a": ["MIT", "Apache-2.0 OR BSD-3-Clause"]}))
    result, _ = await check()
    assert result.dependencies[0].license == "(MIT AND Apache-2.0) OR (MIT AND BSD-3-Clause)"


# --------------------------------------------------------------------------- #
# Registry fallback: deps.dev has no tree
# --------------------------------------------------------------------------- #
async def test_unknown_to_deps_dev_falls_back_to_pypi_requires_dist(respx_mock):
    respx_mock.get(url__regex=GRAPH.pattern).respond(404)
    respx_mock.get(f"{DD}/v3/systems/pypi/packages/pkg").respond(404, text="package not found")
    respx_mock.get("https://pypi.org/pypi/pkg/1.0/json").respond(200, json={"info": {"requires_dist": [
        "requests>=2.0", "GPLed (>=1.0) ; python_version >= '3.8'", "pytest ; extra == 'test'"]}})
    respx_mock.get("https://pypi.org/pypi/requests/json").respond(
        200, json={"info": {"version": "2.32.3", "license_expression": "Apache-2.0",
                            "project_urls": {"Source": "https://github.com/psf/requests"}}})
    respx_mock.get("https://pypi.org/pypi/GPLed/json").respond(
        200, json={"info": {"version": "1.2", "license": "GPL-3.0-only"}})
    result, issues = await check()

    assert result.source == "registry" and issues == []
    assert [(d.name, d.version, d.license, d.direct) for d in result.dependencies] == [
        ("requests", "2.32.3", "Apache-2.0", True), ("GPLed", "1.2", "GPL-3.0-only", True)]
    assert [d.repository for d in result.dependencies] == ["https://github.com/psf/requests", None]


async def test_npm_registry_fallback(respx_mock):
    respx_mock.get(url__regex=GRAPH.pattern).respond(404)
    respx_mock.get(f"{DD}/v3/systems/npm/packages/%40org%2Fpkg").respond(404)
    respx_mock.get("https://registry.npmjs.org/@org/pkg/2.0.0").respond(
        200, json={"dependencies": {"left-pad": "^1.0.0"}})
    respx_mock.get("https://registry.npmjs.org/left-pad/latest").respond(
        200, json={"version": "1.3.0", "license": {"type": "WTFPL"}})
    result, _ = await check(Source.NPM, "@org/pkg", "2.0.0")
    assert [(d.name, d.version, d.license) for d in result.dependencies] == [("left-pad", "1.3.0", "WTFPL")]


async def test_no_resolved_release_at_all_falls_back_too(respx_mock):
    respx_mock.get(url__regex=GRAPH.pattern).respond(404)
    respx_mock.get(f"{DD}/v3/systems/pypi/packages/pkg").respond(200, json={"versions": [
        {"versionKey": {"version": v}, "publishedAt": f"2026-0{i}-01T00:00:00Z"}
        for i, v in enumerate(["0.1", "0.2", "1.0"], start=1)]})
    respx_mock.get("https://pypi.org/pypi/pkg/1.0/json").respond(200, json={"info": {"requires_dist": None}})
    result, _ = await check()
    assert result.source == "registry" and result.dependencies == []


# --------------------------------------------------------------------------- #
# What isn't checked, and failures
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("source,version", [(Source.GITHUB, "1.0"), (Source.PYPI, None)])
async def test_skips_what_it_cannot_check(respx_mock, source, version):
    route = respx_mock.route()
    assert await check(source, version=version) == (None, [])
    assert not route.called


@pytest.mark.parametrize("failure", ["graph", "registry"])
async def test_failure_is_an_issue(respx_mock, failure):
    respx_mock.get(url__regex=GRAPH.pattern).respond(503 if failure == "graph" else 404)
    respx_mock.get(f"{DD}/v3/systems/pypi/packages/pkg").respond(404)
    respx_mock.get("https://pypi.org/pypi/pkg/1.0/json").respond(500)
    result, issues = await check()
    assert result is None and "dependencies of pkg 1.0" in issues[0]


async def test_batch_failure_is_an_issue(respx_mock):
    respx_mock.get(url__regex=GRAPH.pattern).respond(200, json=graph(("a", "1.0", "DIRECT")))
    respx_mock.post(BATCH).side_effect = httpx.ConnectTimeout("slow")
    result, issues = await check()
    assert result is None and "ConnectTimeout" in issues[0]


# --------------------------------------------------------------------------- #
# Effect on the pick
# --------------------------------------------------------------------------- #
def pkg(name, rank=0, lic="MIT"):
    return Candidate(source=Source.PYPI, name=name, url=f"https://example.com/{name}", license_raw=lic,
                     monthly_downloads=5_000_000, is_package=True, latest_version="1.0", search_rank=rank)


def deps(*items: tuple[str, str | None, bool], **kw) -> DependencyCheck:
    return DependencyCheck(version=kw.pop("version", "1.0"), source=kw.pop("source", "deps.dev"),
                           dependencies=[Dependency(name=n, version="1.0", license=lic, direct=d)
                                         for n, lic, d in items], **kw)


def test_gpl_dependency_makes_the_pick_reference_only():
    e = evaluate_candidate(pkg("x"), "python", "MIT", dependencies=deps(("ok", "MIT", True),
                                                                        ("gpled", "GPL-3.0-only", False)))
    assert e.reuse_mode == M.REFERENCE
    assert e.reasons == ["Depends on gpled 1.0 (GPL-3.0-only, indirect), which a MIT project can't depend on: "
                         "reference only."]


def test_gpl_project_may_depend_on_gpl():
    e = evaluate_candidate(pkg("x"), "python", "GPL-3.0-or-later", dependencies=deps(("g", "GPL-3.0-only", True)))
    assert e.reuse_mode == M.DEPEND and e.reasons == []


@pytest.mark.parametrize("lic", ["LGPL-3.0-only", "GPL-2.0-only WITH Classpath-exception-2.0", "PSF-2.0",
                                 "Apache-2.0 AND CNRI-Python"])
def test_dependencies_you_may_depend_on_are_fine(lic):
    e = evaluate_candidate(pkg("x"), "python", "MIT", dependencies=deps(("d", lic, True)))
    assert e.reuse_mode == M.DEPEND and e.reasons == []


def test_many_blockers_are_summarised():
    e = evaluate_candidate(pkg("x"), "python", "MIT", dependencies=deps(
        *[(f"g{i}", "AGPL-3.0-only", True) for i in range(5)]))
    assert "g0 1.0 (AGPL-3.0-only), g1 1.0 (AGPL-3.0-only), g2 1.0 (AGPL-3.0-only) and 2 more" in e.reasons[0]


def test_unknown_licences_are_a_note_only():
    e = evaluate_candidate(pkg("x"), "python", "MIT", dependencies=deps(("a", None, True),
                                                                        ("b", "LicenseRef-custom", True)))
    assert e.reuse_mode == M.DEPEND
    assert e.reasons == ["No recognised licence for 2 dependencies (a 1.0, b 1.0); check them before you ship."]


def test_approximate_and_direct_only_are_said():
    approx = evaluate_candidate(pkg("x"), "python", "MIT", dependencies=deps(version="0.9", approximate=True))
    assert approx.reasons == ["Dependencies are from 0.9, the newest release deps.dev has resolved; "
                              "1.0 may differ."]
    direct = evaluate_candidate(pkg("x"), "python", "MIT", dependencies=deps(source="registry"))
    assert "Only direct dependencies were checked" in direct.reasons[0]


# --------------------------------------------------------------------------- #
# In the plan
# --------------------------------------------------------------------------- #
class FakeProvider:
    name = "fake"

    def __init__(self, cands):
        self.cands = cands

    async def search(self, component, stack, limit=5):
        return self.cands


DECOMP = Decomposition(idea="x", stack="python", components=[
    Component(id="pdf", name="PDF", description="PDF rendering", keywords=["pdf"])])


def plan_kw():
    return {"check_advisories": False, "check_repo_licences": False}


async def test_pick_with_a_gpl_dependency_is_flagged_and_replaced(respx_mock):
    """The release plan's check: an MIT pick that pulls in a GPL dependency."""
    def tree(request):
        name = GRAPH.match(str(request.url)).group(2)
        return httpx.Response(200, json=graph(("gpl-core", "1.0", "DIRECT")) if name == "pulls-gpl"
                              else graph(("tiny", "1.0", "DIRECT")))

    respx_mock.get(url__regex=GRAPH.pattern).mock(side_effect=tree)
    respx_mock.post(BATCH).respond(200, json=batch({"gpl-core": ["GPL-3.0-or-later"], "tiny": ["MIT"]}))
    plan = await build_plan(DECOMP, "MIT", providers=[FakeProvider([pkg("pulls-gpl"), pkg("clean", rank=1)])],
                            **plan_kw())

    comp = plan.components[0]
    assert comp.pick.candidate.name == "clean"
    flagged = comp.alternatives[0]
    assert flagged.candidate.name == "pulls-gpl" and flagged.reuse_mode == M.REFERENCE
    assert "gpl-core" in flagged.reasons[0]
    md = to_markdown(plan)
    assert "- Dependencies: 1 (1 direct), licensed MIT." in md
    assert "Read for ideas only" in md and "pulls-gpl" in md


async def test_dependency_licences_join_the_combination_check(respx_mock):
    respx_mock.get(url__regex=GRAPH.pattern).respond(200, json=graph(("jdk-bits", "1.0", "INDIRECT")))
    respx_mock.post(BATCH).respond(200, json=batch({"jdk-bits": ["GPL-2.0-only WITH Classpath-exception-2.0"]}))
    plan = await build_plan(DECOMP, "MIT", providers=[FakeProvider([pkg("x")])], **plan_kw())
    assert plan.components[0].pick.reuse_mode == M.DEPEND
    assert any("PDF (via jdk-bits)" in i.components and i.severity == "warning" for i in plan.compatibility)


async def test_failed_dependency_check_is_a_plan_warning(respx_mock):
    respx_mock.get(url__regex=GRAPH.pattern).respond(500)
    plan = await build_plan(DECOMP, "MIT", providers=[FakeProvider([pkg("x")])], **plan_kw())
    assert plan.components[0].pick.dependencies is None
    assert any("dependencies of x 1.0" in w for w in plan.warnings)


async def test_dependency_check_can_be_turned_off(respx_mock):
    route = respx_mock.route()
    plan = await build_plan(DECOMP, "MIT", providers=[FakeProvider([pkg("x")])], check_dependencies=False,
                            **plan_kw())
    assert plan.components[0].pick.dependencies is None and not route.called


# --------------------------------------------------------------------------- #
# GitHub repositories picked to vendor: read the manifest
# --------------------------------------------------------------------------- #
RAWGH = "https://raw.githubusercontent.com"


async def check_repo(owner="o", name="r", system="pypi"):
    async with httpx.AsyncClient() as client:
        lookup = DependencyLookup(client)
        return await lookup.check_repo(owner, name, system), lookup.issues


async def test_repo_of_a_published_package_gets_the_full_tree(respx_mock):
    respx_mock.get(f"{RAWGH}/fastapi/fastapi/HEAD/pyproject.toml").respond(
        200, text='[project]\nname = "fastapi"\ndependencies = ["starlette>=0.40"]\n')
    respx_mock.get("https://pypi.org/pypi/fastapi/json").respond(200, json={"info": {
        "version": "0.165.2", "project_urls": {"Repository": "https://github.com/fastapi/fastapi"}}})
    tree = respx_mock.get(f"{DD}/v3/systems/pypi/packages/fastapi/versions/0.165.2:dependencies").respond(
        200, json=graph(("starlette", "1.0", "DIRECT"), ("anyio", "1.0", "INDIRECT")))
    respx_mock.post(BATCH).respond(200, json=batch({"starlette": ["BSD-3-Clause"], "anyio": ["MIT"]}))
    result, issues = await check_repo("fastapi", "fastapi")
    assert tree.called and result.source == "deps.dev" and len(result.dependencies) == 2 and issues == []


async def test_unpublished_repo_uses_its_manifest(respx_mock):
    respx_mock.get(f"{RAWGH}/o/r/HEAD/pyproject.toml").respond(200, text="""
[project]
name = "my-tool"
dependencies = ["requests>=2", "gpl-core ; python_version >= '3.9'", "pytest ; extra == 'test'"]
""")
    respx_mock.get("https://pypi.org/pypi/my-tool/json").respond(404)
    respx_mock.get("https://pypi.org/pypi/requests/json").respond(
        200, json={"info": {"version": "2.32.3", "license_expression": "Apache-2.0"}})
    respx_mock.get("https://pypi.org/pypi/gpl-core/json").respond(
        200, json={"info": {"version": "3.0", "license": "GPL-3.0-only"}})
    result, _ = await check_repo()
    assert (result.source, result.manifest, result.version) == ("repository", "pyproject.toml", "HEAD")
    assert [(d.name, d.license) for d in result.dependencies] == [("requests", "Apache-2.0"),
                                                                  ("gpl-core", "GPL-3.0-only")]


async def test_same_name_on_the_registry_but_another_repository_is_not_trusted(respx_mock):
    respx_mock.get(f"{RAWGH}/o/r/HEAD/pyproject.toml").respond(
        200, text='[project]\nname = "requests"\ndependencies = ["idna"]\n')
    respx_mock.get("https://pypi.org/pypi/requests/json").respond(200, json={"info": {
        "version": "2.32.3", "project_urls": {"Source": "https://github.com/psf/requests"}}})
    respx_mock.get("https://pypi.org/pypi/idna/json").respond(200, json={"info": {"license": "BSD-3-Clause"}})
    result, _ = await check_repo()
    assert result.source == "repository" and [d.name for d in result.dependencies] == ["idna"]


async def test_poetry_and_requirements_txt(respx_mock):
    respx_mock.get(f"{RAWGH}/o/r/HEAD/pyproject.toml").respond(
        200, text='[tool.poetry]\nname = "x"\n[tool.poetry.dependencies]\npython = "^3.11"\nclick = "^8"\n')
    respx_mock.get(f"{RAWGH}/o/s/HEAD/pyproject.toml").respond(404)
    respx_mock.get(f"{RAWGH}/o/s/HEAD/requirements.txt").respond(
        200, text="# pinned\nclick==8.1\n-r dev.txt\ngit+https://github.com/x/y\n\n")
    respx_mock.get("https://pypi.org/pypi/x/json").respond(404)
    respx_mock.get("https://pypi.org/pypi/click/json").respond(200, json={"info": {"license": "BSD-3-Clause"}})
    poetry, _ = await check_repo("o", "r")
    reqs, _ = await check_repo("o", "s")
    assert [d.name for d in poetry.dependencies] == ["click"] and poetry.manifest == "pyproject.toml"
    assert [d.name for d in reqs.dependencies] == ["click"] and reqs.manifest == "requirements.txt"


async def test_package_json(respx_mock):
    respx_mock.get(f"{RAWGH}/o/r/HEAD/package.json").respond(
        200, json={"name": "my-lib", "dependencies": {"left-pad": "^1.0"}, "devDependencies": {"jest": "*"}})
    respx_mock.get("https://registry.npmjs.org/my-lib/latest").respond(404)
    respx_mock.get("https://registry.npmjs.org/left-pad/latest").respond(
        200, json={"version": "1.3.0", "license": "WTFPL"})
    result, _ = await check_repo(system="npm")
    assert [(d.name, d.license) for d in result.dependencies] == [("left-pad", "WTFPL")]


async def test_no_manifest_or_other_stack_says_nothing(respx_mock):
    respx_mock.get(url__startswith=f"{RAWGH}/").respond(404)
    assert await check_repo() == (None, [])
    assert await check_repo(system=None) == (None, [])


async def test_broken_manifest_is_an_issue(respx_mock):
    respx_mock.get(f"{RAWGH}/o/r/HEAD/pyproject.toml").respond(200, text="[project\nname=")
    result, issues = await check_repo()
    assert result is None and "manifest" in issues[0] and "o/r" in issues[0]


def gh_repo(name, rank):
    return Candidate(source=Source.GITHUB, name=f"o/{name}", url=f"https://github.com/o/{name}", license_raw="MIT",
                     description="PDF writer", stars=5000, last_activity=None, is_package=False, search_rank=rank)


async def test_vendored_repo_with_a_gpl_dependency_is_flagged(respx_mock):
    respx_mock.get(f"{RAWGH}/o/pulls-gpl/HEAD/pyproject.toml").respond(
        200, text='[project]\nname = "pulls-gpl"\ndependencies = ["gpl-core"]\n')
    respx_mock.get(f"{RAWGH}/o/clean/HEAD/pyproject.toml").respond(
        200, text='[project]\nname = "clean"\ndependencies = []\n')
    respx_mock.get(url__regex=r"^https://pypi\.org/pypi/(pulls-gpl|clean)/json$").respond(404)
    respx_mock.get("https://pypi.org/pypi/gpl-core/json").respond(200, json={"info": {"license": "GPL-3.0-only"}})
    plan = await build_plan(DECOMP, "MIT", providers=[FakeProvider([gh_repo("pulls-gpl", 0), gh_repo("clean", 1)])],
                            **plan_kw())
    comp = plan.components[0]
    assert comp.pick.candidate.name == "o/clean" and comp.pick.reuse_mode == M.VENDOR
    flagged = comp.alternatives[0]
    assert flagged.candidate.name == "o/pulls-gpl" and flagged.reuse_mode == M.REFERENCE
    assert "gpl-core" in flagged.reasons[0] and "pyproject.toml" in flagged.reasons[1]
    assert "- Dependencies: none." in to_markdown(plan)
