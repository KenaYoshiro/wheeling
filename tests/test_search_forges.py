"""GitLab and Codeberg (task 3.4): search, licences, deduplication and the repository checks that
used to read GitHub only. No network: respx and recorded responses."""

import httpx
import pytest

from wheeling.dependencies import DependencyLookup
from wheeling.licenses.detect import identify
from wheeling.licenses.repo import Repo, forge_repo
from wheeling.models import BuildPlan, Candidate, Component, ComponentPlan, Decomposition, Evaluation, Source
from wheeling.models import ReuseMode as M
from wheeling.notices import NoticeCollector
from wheeling.pipeline import _dedupe, build_plan
from wheeling.reuse import evaluate_candidate
from wheeling.search import default_providers
from wheeling.search.forges import CodebergSearch, GitLabSearch

GITLAB = "https://gitlab.com/api/v4/projects"
CODEBERG = "https://codeberg.org/api/v1/repos/search"
MIT = """MIT License

Copyright (c) 2024 Jane Doe

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and
associated documentation files (the "Software"), to deal in the Software without restriction...

The above copyright notice and this permission notice shall be included in all copies or
substantial portions of the Software.
"""


def comp(keywords=("pdf",)):
    return Component(id="pdf", name="PDF", description="d", keywords=list(keywords))


async def run(provider_class, component, stack="python", limit=3):
    async with httpx.AsyncClient() as client:
        provider = provider_class(client)
        return await provider.search(component, stack, limit), provider.issues


# --------------------------------------------------------------------------- #
# Repository URLs on every forge
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("url,host,owner,name,sub", [
    ("https://github.com/o/r", "github.com", "o", "r", False),
    ("https://gitlab.com/group/sub/project", "gitlab.com", "group/sub", "project", False),
    ("https://gitlab.com/o/r.git", "gitlab.com", "o", "r", False),
    ("git@gitlab.com:o/r.git", "gitlab.com", "o", "r", False),
    ("https://gitlab.com/o/r/-/tree/main/packages/core", "gitlab.com", "o", "r", True),
    ("https://gitlab.com/o/r/-/issues", "gitlab.com", "o", "r", False),
    ("https://codeberg.org/o/r", "codeberg.org", "o", "r", False),
    ("https://codeberg.org/o/r/src/branch/main/lib", "codeberg.org", "o", "r", True),
    ("https://www.codeberg.org/o/r/", "codeberg.org", "o", "r", False),
])
def test_forge_repo(url, host, owner, name, sub):
    assert forge_repo(url) == Repo(host, owner, name, sub)


@pytest.mark.parametrize("url", [None, "", "https://example.com/o/r", "https://gitlab.com/onlyowner",
                                 "https://notgitlab.com/o/r"])
def test_not_a_forge_repo(url):
    assert forge_repo(url) is None


def test_raw_files_need_no_api():
    assert Repo("github.com", "o", "r").raw("go.mod") == "https://raw.githubusercontent.com/o/r/HEAD/go.mod"
    assert Repo("gitlab.com", "g/s", "r").raw("LICENSE") == "https://gitlab.com/g/s/r/-/raw/HEAD/LICENSE"
    assert Repo("codeberg.org", "o", "r").raw("LICENSE") == "https://codeberg.org/o/r/raw/HEAD/LICENSE"


# --------------------------------------------------------------------------- #
# Licence files recognised from their text
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("text,spdx", [
    (MIT, "MIT"),
    ("# " + MIT.replace("\n", "\n# "), "MIT"),                     # a commented-out copy
    ("                    GNU GENERAL PUBLIC LICENSE\n                       Version 3, 29 June 2007", "GPL-3.0"),
    ("GNU LESSER GENERAL PUBLIC LICENSE\nVersion 3, 29 June 2007\n\nThis version of the GNU Lesser General "
     "Public License incorporates the terms of version 3 of the GNU General Public License", "LGPL-3.0"),
    ("GNU GENERAL PUBLIC LICENSE\nVersion 3\n... 13. Use with the GNU Affero General Public License.", "GPL-3.0"),
    ("Apache License\nVersion 2.0, January 2004\nhttp://www.apache.org/licenses/", "Apache-2.0"),
    ("Mozilla Public License Version 2.0\n==================================", "MPL-2.0"),
    ("Copyright 2020 X\n\nRedistribution and use in source and binary forms, with or without modification, "
     "are permitted...\n2. Redistributions in binary form must reproduce the above copyright notice", "BSD-2-Clause"),
    ("Redistribution and use in source and binary forms ... 3. Neither the name of the copyright holder",
     "BSD-3-Clause"),
    ("This is free and unencumbered software released into the public domain.", "Unlicense"),
    ("Permission to use, copy, modify, and/or distribute this software for any purpose with or without fee is "
     "hereby granted, provided that the above copyright notice and this permission notice appear in all copies.",
     "ISC"),
])
def test_identifies_common_licences(text, spdx):
    assert identify(text) == spdx


@pytest.mark.parametrize("text", [None, "", "All rights reserved.", "See https://example.com/terms",
                                  "Permission is hereby granted, free of charge, to any person obtaining a copy"])
def test_unsure_is_none(text):
    assert identify(text) is None


# --------------------------------------------------------------------------- #
# GitLab
# --------------------------------------------------------------------------- #
async def test_gitlab_search_with_licences(respx_mock, recorded):
    search = respx_mock.get(GITLAB).respond(200, json=recorded("gitlab_search_pdf.json"))
    detail = respx_mock.get(url__startswith=f"{GITLAB}/").respond(
        200, json=recorded("gitlab_project_nextgenerator.json"))
    cands, issues = await run(GitLabSearch, comp())

    params = search.calls.last.request.url.params
    assert params["search"] == "pdf" and params["with_programming_language"] == "Python"
    assert params["order_by"] == "star_count" and params["archived"] == "false" and params["per_page"] == "3"
    assert [c.name for c in cands] == ["mudlej_android/mj_pdf_reader", "Moini/nextgenerator", "dennevi/Board2Pdf"]
    first = cands[0]
    assert first.source == Source.GITLAB and not first.is_package and first.search_rank == 0
    assert first.url == "https://gitlab.com/mudlej_android/mj_pdf_reader" and first.stars == 227
    assert first.last_activity.year == 2026 and first.license_raw == "gpl-3.0"
    assert detail.call_count == 3
    assert "license=true" in str(detail.calls[0].request.url)
    assert "mudlej_android%2Fmj_pdf_reader" in str(detail.calls[0].request.url)
    assert issues == []


async def test_gitlab_reads_a_licence_it_cannot_name(respx_mock):
    respx_mock.get(GITLAB).respond(200, json=[{"path_with_namespace": "o/r", "web_url": "https://gitlab.com/o/r"}])
    respx_mock.get(f"{GITLAB}/o%2Fr").respond(200, json={
        "license": {"key": "other"}, "license_url": "https://gitlab.com/o/r/-/blob/main/COPYING"})
    respx_mock.get("https://gitlab.com/o/r/-/raw/main/COPYING").respond(200, text=MIT)
    cands, _ = await run(GitLabSearch, comp())
    assert cands[0].license_raw == "MIT"


async def test_gitlab_tries_the_next_keyword_and_skips_mirrors(respx_mock):
    route = respx_mock.get(GITLAB)
    route.side_effect = [
        httpx.Response(200, json=[]),
        httpx.Response(200, json=[
            {"path_with_namespace": "m/r", "web_url": "https://gitlab.com/m/r",
             "description": "Mirror of github.com/x"},
            {"path_with_namespace": "o/r", "web_url": "https://gitlab.com/o/r", "description": "PDF tools"}]),
    ]
    respx_mock.get(url__startswith=f"{GITLAB}/").respond(404)
    cands, issues = await run(GitLabSearch, comp(["pdf generation", "pdf", "never tried"]))
    assert [r.request.url.params["search"] for r in route.calls] == ["pdf generation", "pdf"]
    assert [c.name for c in cands] == ["o/r"] and cands[0].license_raw is None and issues == []


async def test_gitlab_rate_limit_is_reported_and_respected(respx_mock):
    route = respx_mock.get(GITLAB).respond(429)
    async with httpx.AsyncClient() as client:
        gitlab = GitLabSearch(client)
        assert await gitlab.search(comp(), "python") == []
        assert await gitlab.search(Component(id="other", name="x", description="d"), "python") == []
    assert route.call_count == 1
    assert gitlab.issues == [GitLabSearch.refused]     # once, not once per component
    assert "GITLAB_TOKEN" in GitLabSearch.refused


async def test_gitlab_token(respx_mock, monkeypatch):
    monkeypatch.setenv("GITLAB_TOKEN", "t0k")
    route = respx_mock.get(GITLAB).respond(200, json=[])
    await run(GitLabSearch, comp())
    assert route.calls.last.request.headers["PRIVATE-TOKEN"] == "t0k"


# --------------------------------------------------------------------------- #
# Codeberg
# --------------------------------------------------------------------------- #
async def test_codeberg_search_keeps_the_stack_language(respx_mock, recorded):
    search = respx_mock.get(CODEBERG).respond(200, json=recorded("codeberg_search_repos.json"))
    contents = respx_mock.get(url__regex=r"/contents$").respond(200, json=[])
    cands, issues = await run(CodebergSearch, comp(["forge"]), stack="go")

    params = search.calls.last.request.url.params
    assert params["q"] == "forge" and params["mode"] == "source" and params["archived"] == "false"
    assert params["sort"] == "stars" and params["includeDesc"] == "true" and params["limit"] == "12"
    assert [c.name for c in cands] == ["Codeberg/pages-server", "forgejo/forgejo"]   # mergiraf is Rust
    first = cands[0]
    assert first.source == Source.CODEBERG and not first.is_package and [c.search_rank for c in cands] == [0, 1]
    assert first.url == "https://codeberg.org/Codeberg/pages-server" and first.stars == 390
    assert first.open_issues is not None and first.last_activity is not None
    assert first.license_raw is None and contents.call_count == 2 and issues == []


async def test_codeberg_licence_from_the_licence_file(respx_mock, recorded):
    respx_mock.get(CODEBERG).respond(200, json=recorded("codeberg_search_repos.json"))
    respx_mock.get("https://codeberg.org/api/v1/repos/mergiraf/mergiraf/contents").respond(
        200, json=recorded("codeberg_contents_mergiraf.json"))
    licence = respx_mock.get("https://codeberg.org/mergiraf/mergiraf/raw/branch/main/LICENSE.txt").respond(
        200, text="                    GNU GENERAL PUBLIC LICENSE\n                       Version 3, 29 June 2007\n")
    cands, _ = await run(CodebergSearch, comp(["merge"]), stack="rust")
    assert [(c.name, c.license_raw) for c in cands] == [("mergiraf/mergiraf", "GPL-3.0")]
    assert licence.called


async def test_codeberg_drops_forks_mirrors_and_empty_repositories(respx_mock):
    def repo(name, **flags):
        return {"full_name": name, "html_url": f"https://codeberg.org/{name}", "language": "Python", **flags}
    respx_mock.get(CODEBERG).respond(200, json={"ok": True, "data": [
        repo("a/fork", fork=True), repo("a/mirror", mirror=True), repo("a/empty", empty=True), repo("a/kept")]})
    respx_mock.get(url__regex=r"/contents$").respond(404)
    cands, _ = await run(CodebergSearch, comp())
    assert [c.name for c in cands] == ["a/kept"]


async def test_codeberg_turning_searches_away_is_a_rate_limit(respx_mock):
    respx_mock.get(CODEBERG).respond(429, text="Search and filtering is seeing a high influx of requests")
    cands, issues = await run(CodebergSearch, comp())
    assert cands == []
    assert issues == ["Codeberg turned searches away (it does when busy), so some components have no Codeberg "
                      "results."]


def test_registered_by_default():
    names = [p.name for p in default_providers(httpx.AsyncClient())]
    assert names[:3] == ["github", "gitlab", "codeberg"]


# --------------------------------------------------------------------------- #
# One repository once, whichever forges found it
# --------------------------------------------------------------------------- #
def repo(source, url, name=None):
    return Candidate(source=source, name=name or url.split("/", 3)[3], url=url, is_package=False)


def test_the_same_repository_on_two_forges_is_kept_once():
    cands = [repo(Source.GITHUB, "https://github.com/o/tool"), repo(Source.GITLAB, "https://gitlab.com/O/Tool"),
             repo(Source.CODEBERG, "https://codeberg.org/o/tool"), repo(Source.GITLAB, "https://gitlab.com/x/tool")]
    assert [c.url for c in _dedupe(cands)] == ["https://github.com/o/tool", "https://gitlab.com/x/tool"]


def test_a_repository_a_package_comes_from_is_dropped():
    pkg = Candidate(source=Source.PYPI, name="tool", url="https://pypi.org/project/tool/", is_package=True,
                    repository="https://gitlab.com/o/tool", latest_version="1.0")
    cands = [repo(Source.GITLAB, "https://gitlab.com/o/tool"), pkg, repo(Source.CODEBERG, "https://codeberg.org/o/b")]
    assert [c.source for c in _dedupe(cands)] == [Source.PYPI, Source.CODEBERG]


# --------------------------------------------------------------------------- #
# Checks on picks: manifests, notices, reuse modes
# --------------------------------------------------------------------------- #
async def test_vendored_gitlab_repository_reads_its_manifest(respx_mock):
    respx_mock.get("https://gitlab.com/g/s/tool/-/raw/HEAD/pyproject.toml").respond(
        200, text='[project]\nname = "tool-x"\ndependencies = ["requests>=2"]\n')
    respx_mock.get("https://pypi.org/pypi/tool-x/json").respond(404)
    respx_mock.get("https://pypi.org/pypi/requests/json").respond(
        200, json={"info": {"version": "2.32.3", "license": "Apache-2.0"}})
    async with httpx.AsyncClient() as client:
        result = await DependencyLookup(client).check_repo("g/s", "tool", "pypi", host="gitlab.com")
    assert result.source == "repository" and result.manifest == "pyproject.toml"
    assert [(d.name, d.license) for d in result.dependencies] == [("requests", "Apache-2.0")]


async def test_codeberg_pick_gets_its_licence_file_in_the_notices(respx_mock):
    respx_mock.get("https://codeberg.org/o/tool/raw/HEAD/LICENSE").respond(200, text=MIT)
    respx_mock.get(url__startswith="https://codeberg.org/o/tool/raw/HEAD/").respond(404)
    github = respx_mock.route(host="api.github.com")
    c = repo(Source.CODEBERG, "https://codeberg.org/o/tool")
    c.license_raw = "MIT"
    pick = evaluate_candidate(c, "python", "MIT")
    plan = BuildPlan(idea="x", stack="python", target_license="MIT",
                     components=[ComponentPlan(component=comp(), pick=pick, status="reuse")])
    async with httpx.AsyncClient() as client:
        notices = await NoticeCollector(client).collect(plan)
    assert notices.packages[0].licence_files == [("LICENSE", MIT)]
    assert notices.packages[0].copyright == ["Copyright (c) 2024 Jane Doe"]
    assert not github.called


class FakeProvider:
    name = "fake"

    def __init__(self, cands):
        self.cands = cands

    async def search(self, component, stack, limit=5):
        return self.cands


@pytest.mark.parametrize("source", [Source.GITLAB, Source.CODEBERG])
async def test_forge_repositories_are_vendored_like_github_ones(source):
    c = Candidate(source=source, name="o/tool", url=f"https://{source.value}.example/o/tool", license_raw="MIT",
                  description="Renders PDFs", stars=5_000, is_package=False)
    d = Decomposition(idea="x", stack="python", components=[comp()])
    plan = await build_plan(d, "MIT", providers=[FakeProvider([c])], check_repo_licences=False,
                            check_advisories=False, check_dependencies=False)
    pick: Evaluation = plan.components[0].pick
    assert pick.reuse_mode == M.VENDOR
