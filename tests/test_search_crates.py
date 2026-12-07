"""crates.io (task 3.1): search, licences, dependencies and the Rust paths of the other checks.
No network: respx and recorded crates.io responses."""

import json

import httpx
import pytest

from wheeling.advisories import OSVClient
from wheeling.dependencies import DependencyLookup, is_prerelease
from wheeling.models import Candidate, Component, Decomposition, DependencyCheck, Source
from wheeling.models import ReuseMode as M
from wheeling.pipeline import build_plan
from wheeling.reuse import evaluate_candidate
from wheeling.search import default_providers
from wheeling.search.crates import CratesSearch

API = "https://crates.io/api/v1"
SEARCH = f"{API}/crates"


def comp(suggested=(), keywords=("progress bar",)):
    return Component(id="progress", name="Progress bars", description="d", keywords=list(keywords),
                     suggested_packages=list(suggested))


async def run(component, stack="rust", limit=3):
    async with httpx.AsyncClient() as client:
        provider = CratesSearch(client)
        return await provider.search(component, stack, limit), provider.issues


def version_licence(respx_mock, licence="MIT"):
    """Licences of search hits come from /crates/{name}/{version}."""
    return respx_mock.get(url__regex=rf"^{API}/crates/[^/]+/[^/]+$").respond(
        200, json={"version": {"license": licence}})


# --------------------------------------------------------------------------- #
# Search
# --------------------------------------------------------------------------- #
async def test_search_hits_with_their_licences(respx_mock, recorded):
    route = respx_mock.get(SEARCH).respond(200, json=recorded("crates_search_progress_bar.json"))
    licences = version_licence(respx_mock, "MIT OR Apache-2.0")
    cands, issues = await run(comp())

    assert [c.name for c in cands] == ["progress_bar", "ratatui-comfy-toaster", "tracing-indicatif"]
    assert route.calls.last.request.url.params["q"] == "progress bar"
    assert route.calls.last.request.url.params["per_page"] == "3"
    first = cands[0]
    assert first.source == Source.CRATES and first.is_package and first.license_raw == "MIT OR Apache-2.0"
    assert first.latest_version == "1.7.0" and first.search_rank == 0
    assert first.monthly_downloads == 2179     # recent_downloads covers 90 days
    assert first.repository == first.url == "https://github.com/Mubelotix/progress-bar"
    assert first.last_activity.year == 2026
    assert licences.call_count == 3 and issues == []


async def test_suggested_crate_is_verified_and_goes_first(respx_mock, recorded):
    respx_mock.get(SEARCH).respond(200, json=recorded("crates_search_progress_bar.json"))
    respx_mock.get(f"{API}/crates/indicatif").respond(200, json=recorded("crates_indicatif.json"))
    respx_mock.get(f"{API}/crates/no-such-crate").respond(404, json={"errors": [{"detail": "not found"}]})
    licences = version_licence(respx_mock)
    cands, _ = await run(comp(["no-such-crate", "indicatif"]))

    assert cands[0].name == "indicatif" and cands[0].search_rank == 0
    assert cands[0].latest_version == "0.18.6" and cands[0].license_raw == "MIT"
    assert cands[0].repository == "https://github.com/console-rs/indicatif"
    assert "no-such-crate" not in [c.name for c in cands]
    assert licences.call_count == 3    # the suggestion's licence came with its lookup


async def test_suggestion_found_by_the_search_moves_to_the_front(respx_mock, recorded):
    respx_mock.get(SEARCH).respond(200, json=recorded("crates_search_progress_bar.json"))
    version_licence(respx_mock)
    lookup = respx_mock.get(f"{API}/crates/tracing_indicatif")
    cands, _ = await run(comp(["tracing_indicatif"]))       # crates.io treats - and _ alike

    assert [c.name for c in cands] == ["tracing-indicatif", "progress_bar", "ratatui-comfy-toaster"]
    assert not lookup.called


async def test_only_for_rust(respx_mock):
    route = respx_mock.route()
    cands, _ = await run(comp(["indicatif"]), stack="python")
    assert cands == [] and not route.called


async def test_search_failure_is_an_issue_but_suggestions_survive(respx_mock, recorded):
    respx_mock.get(SEARCH).respond(503)
    respx_mock.get(f"{API}/crates/indicatif").respond(200, json=recorded("crates_indicatif.json"))
    cands, issues = await run(comp(["indicatif"]))
    assert [c.name for c in cands] == ["indicatif"]
    assert issues == ["crates.io search failed for 'progress' (HTTPStatusError), so it has no crates.io results."]


async def test_unknown_licence_when_the_version_lookup_fails(respx_mock, recorded):
    respx_mock.get(SEARCH).respond(200, json=recorded("crates_search_progress_bar.json"))
    respx_mock.get(url__regex=rf"^{API}/crates/[^/]+/[^/]+$").mock(side_effect=httpx.ConnectTimeout("slow"))
    cands, _ = await run(comp())
    assert [c.license_raw for c in cands] == [None, None, None]


def test_registered_by_default():
    assert any(isinstance(p, CratesSearch) for p in default_providers(httpx.AsyncClient()))


# --------------------------------------------------------------------------- #
# Dependencies: crates.io's own list, never deps.dev's cargo tree
# --------------------------------------------------------------------------- #
def crate(name, version, licence, repo=None):
    return {"crate": {"name": name, "max_stable_version": version, "repository": repo},
            "versions": [{"num": version + "-rc.1", "license": "GPL-3.0"}, {"num": version, "license": licence}]}


def registry(respx_mock):
    respx_mock.get(f"{API}/crates/console").respond(200, json=crate("console", "0.16.1", "MIT",
                                                                     "https://github.com/console-rs/console"))
    respx_mock.get(f"{API}/crates/portable-atomic").respond(200, json=crate("portable-atomic", "1.11.1",
                                                                             "Apache-2.0 OR MIT"))
    respx_mock.get(f"{API}/crates/unit-prefix").respond(200, json=crate("unit-prefix", "0.5.1", "MIT"))


async def test_crate_dependencies_are_the_normal_non_optional_ones(respx_mock, recorded):
    respx_mock.get(f"{API}/crates/indicatif/0.18.6/dependencies").respond(
        200, json=recorded("crates_indicatif_dependencies.json"))
    registry(respx_mock)
    depsdev = respx_mock.route(host="api.deps.dev")
    async with httpx.AsyncClient() as client:
        result = await DependencyLookup(client).check(Source.CRATES, "indicatif", "0.18.6")

    assert not depsdev.called
    assert result.source == "registry" and result.version == "0.18.6"
    assert [(d.name, d.version, d.license) for d in result.dependencies] == [
        ("console", "0.16.1", "MIT"), ("portable-atomic", "1.11.1", "Apache-2.0 OR MIT"),
        ("unit-prefix", "0.5.1", "MIT")]
    assert result.dependencies[0].repository == "https://github.com/console-rs/console"


CARGO_WORKSPACE = """
[workspace]
members = ["cli", "core"]

[workspace.dependencies]
serde = { version = "1", features = ["derive"] }
yaml = { package = "serde_yaml", version = "0.9" }
gui = { version = "0.1", optional = true }
"""


async def test_vendored_workspace_reads_its_cargo_toml(respx_mock):
    respx_mock.get("https://raw.githubusercontent.com/o/tool/HEAD/Cargo.toml").respond(200, text=CARGO_WORKSPACE)
    respx_mock.get(f"{API}/crates/serde").respond(200, json=crate("serde", "1.0.219", "MIT OR Apache-2.0"))
    respx_mock.get(f"{API}/crates/serde_yaml").respond(200, json=crate("serde_yaml", "0.9.34", "MIT OR Apache-2.0"))
    async with httpx.AsyncClient() as client:
        result = await DependencyLookup(client).check_repo("o", "tool", "crates")
    assert result.source == "repository" and result.manifest == "Cargo.toml"
    assert [(d.name, d.version) for d in result.dependencies] == [("serde", "1.0.219"), ("serde_yaml", "0.9.34")]


async def test_vendored_crate_that_is_published_uses_its_release(respx_mock, recorded):
    respx_mock.get("https://raw.githubusercontent.com/console-rs/indicatif/HEAD/Cargo.toml").respond(
        200, text='[package]\nname = "indicatif"\n\n[dependencies]\nconsole = "0.16"\n')
    respx_mock.get(f"{API}/crates/indicatif").respond(200, json=recorded("crates_indicatif.json"))
    respx_mock.get(f"{API}/crates/indicatif/0.18.6/dependencies").respond(
        200, json=recorded("crates_indicatif_dependencies.json"))
    registry(respx_mock)
    async with httpx.AsyncClient() as client:
        result = await DependencyLookup(client).check_repo("console-rs", "indicatif", "crates")
    assert result.source == "registry" and result.version == "0.18.6" and len(result.dependencies) == 3


async def test_unresolved_deps_dev_graph_is_no_tree(respx_mock):
    """deps.dev answers 200 with no nodes and an error when it can't resolve a version."""
    respx_mock.get(url__regex=r":dependencies$").respond(
        200, json={"nodes": [], "edges": [], "error": "bytes/^1.2: no candidates found"})
    respx_mock.get("https://api.deps.dev/v3/systems/pypi/packages/pkg").respond(404)
    respx_mock.get("https://pypi.org/pypi/pkg/1.0/json").respond(200, json={"info": {"requires_dist": None}})
    async with httpx.AsyncClient() as client:
        result = await DependencyLookup(client).check(Source.PYPI, "pkg", "1.0")
    assert result.source == "registry"


def test_build_metadata_is_not_a_prerelease():
    assert not is_prerelease("1.2.3+spec-1.1.0") and is_prerelease("1.0.0-rc.1+build")


def test_the_note_names_crates_io():
    c = Candidate(source=Source.CRATES, name="indicatif", url="https://crates.io/crates/indicatif",
                  license_raw="MIT", monthly_downloads=5_000_000, is_package=True, latest_version="0.18.6")
    e = evaluate_candidate(c, "rust", "MIT", dependencies=DependencyCheck(version="0.18.6", source="registry"))
    assert e.reuse_mode == M.DEPEND
    assert "Only the direct dependencies crates.io lists were checked; their own dependencies weren't." in e.reasons


# --------------------------------------------------------------------------- #
# Advisories and the pipeline
# --------------------------------------------------------------------------- #
async def test_advisories_use_the_crates_io_ecosystem(respx_mock):
    route = respx_mock.post("https://api.osv.dev/v1/query").respond(200, json={"vulns": []})
    async with httpx.AsyncClient() as client:
        assert await OSVClient(client).advisories(Source.CRATES, "time", "0.1.40") == []
    assert json.loads(route.calls.last.request.content)["package"] == {"name": "time", "ecosystem": "crates.io"}


class FakeProvider:
    name = "fake"

    def __init__(self, cands):
        self.cands = cands

    async def search(self, component, stack, limit=5):
        return self.cands


@pytest.mark.parametrize("stack,mode", [("rust", M.DEPEND), ("python", M.VENDOR)])
async def test_crates_are_dependencies_in_a_rust_stack(stack, mode):
    c = Candidate(source=Source.CRATES, name="indicatif", url="https://crates.io/crates/indicatif",
                  license_raw="MIT", monthly_downloads=5_000_000, is_package=True, latest_version="0.18.6")
    d = Decomposition(idea="x", stack=stack, components=[comp()])
    plan = await build_plan(d, "MIT", providers=[FakeProvider([c])], check_repo_licences=False,
                            check_advisories=False, check_dependencies=False)
    assert plan.components[0].pick.reuse_mode == mode
