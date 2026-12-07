"""THIRD_PARTY_NOTICES (task 2.7). No network: respx and recorded GitHub responses."""

from datetime import date
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from wheeling import cli
from wheeling.licenses import evaluate
from wheeling.models import (
    BuildPlan,
    Candidate,
    Component,
    ComponentPlan,
    Dependency,
    DependencyCheck,
    Evaluation,
    Source,
    TrustReport,
)
from wheeling.models import ReuseMode as M
from wheeling.notices import NoticeCollector, _fence, _licence_ids, copyright_lines, packages_in, to_markdown

FIXTURES = Path(__file__).parent / "fixtures"
GH = "https://api.github.com/repos"
RAW = "https://raw.githubusercontent.com"
APACHE_STUB = "Apache License\nVersion 2.0, January 2004\n\nCopyright [yyyy] [name of copyright owner]\n"


# --------------------------------------------------------------------------- #
# Pure helpers
# --------------------------------------------------------------------------- #
def test_copyright_lines():
    text = "\n".join([
        "Copyright (c) 2018 Sebastián Ramírez",
        "Copyright © 2019, [Encode OSS Ltd](https://www.encode.io/).",   # a link is not a template
        "Copyright (C) Dnspython Contributors",                           # no year, but marked
        "copyright notice that is included in or attached to the work",   # Apache clause
        "(c) You must retain, in the Source form of any Derivative Works",
        "Copyright [yyyy] [name of copyright owner]",                     # template
        "Copyright (C) 2007 Free Software Foundation, Inc. <https://fsf.org/>",
        "Copyright (c) 2018 Sebastián Ramírez",                           # duplicate
    ])
    assert copyright_lines([text]) == ["Copyright (c) 2018 Sebastián Ramírez",
                                       "Copyright © 2019, [Encode OSS Ltd](https://www.encode.io/).",
                                       "Copyright (C) Dnspython Contributors"]


@pytest.mark.parametrize("expression,ids", [
    ("MIT", ["MIT"]),
    ("GPL-2.0-only WITH Classpath-exception-2.0", ["GPL-2.0-only", "Classpath-exception-2.0"]),
    ("Apache-2.0 AND CNRI-Python", ["Apache-2.0", "CNRI-Python"]),
    ("LicenseRef-custom", []),
    (None, []),
])
def test_licence_ids(expression, ids):
    assert _licence_ids(expression, "MIT") == ids


def test_licence_ids_follow_the_chosen_alternative():
    chosen = evaluate("MIT OR GPL-3.0-only", "MIT").chosen
    assert _licence_ids("MIT OR GPL-3.0-only", "MIT") == [chosen] == ["MIT"]


def test_fence_outlasts_backticks_in_the_text():
    assert _fence("use ```code``` here").startswith("````text\n")
    assert _fence("plain") == "```text\nplain\n```"


# --------------------------------------------------------------------------- #
# Plans
# --------------------------------------------------------------------------- #
def pick(name, lic="MIT", repo=None, deps=None, source=Source.PYPI, version="1.0"):
    c = Candidate(source=source, name=name, url=f"https://pypi.org/project/{name}/", repository=repo,
                  license_raw=lic, is_package=True, latest_version=version)
    return Evaluation(candidate=c, license=evaluate(lic, "MIT"), trust=TrustReport(score=0.9),
                      reuse_mode=M.DEPEND, score=1.0, dependencies=deps)


def dep(name, lic="MIT", repo=None):
    return Dependency(name=name, version="2.0", direct=True, license=lic, repository=repo)


def plan(*picks):
    comps = [ComponentPlan(component=Component(id=f"c{i}", name=f"Part {i}", description="x"), pick=p,
                           status="reuse") for i, p in enumerate(picks)]
    comps.append(ComponentPlan(component=Component(id="w", name="Written", description="x"), status="write"))
    return BuildPlan(idea="An invoicing app", stack="python", target_license="MIT", components=comps)


def checked(*deps):
    return DependencyCheck(version="1.0", source="deps.dev", dependencies=list(deps))


def test_packages_in_lists_picks_then_shared_dependencies_once():
    p = plan(pick("a", deps=checked(dep("shared"), dep("only-a"))), pick("b", deps=checked(dep("Shared"))))
    pkgs = packages_in(p)
    assert [x.name for x in pkgs] == ["a", "b", "shared", "only-a"]
    assert pkgs[2].used_by == ["Part 0 (via a)", "Part 1 (via b)"]
    assert [x.name for x in packages_in(p, include_dependencies=False)] == ["a", "b"]


# --------------------------------------------------------------------------- #
# Collecting
# --------------------------------------------------------------------------- #
async def collect(p, **kw):
    async with httpx.AsyncClient() as client:
        return await NoticeCollector(client, **kw).collect(p)


async def test_apache_notice_file_is_included(respx_mock, recorded):
    """The release plan's check: requests is Apache-2.0 and ships a NOTICE file."""
    respx_mock.get(f"{GH}/psf/requests/contents").respond(200, json=recorded("github_contents_requests.json"))
    respx_mock.get(f"{RAW}/psf/requests/main/LICENSE").respond(200, text=APACHE_STUB)
    respx_mock.get(f"{RAW}/psf/requests/main/NOTICE").respond(200, text=(FIXTURES / "requests_NOTICE.txt").read_text())
    respx_mock.get(url__startswith="https://pypi.org/").respond(404)
    respx_mock.get(url__startswith=f"{RAW}/spdx/").respond(404)
    n = await collect(plan(pick("stripe-ish", deps=checked(
        dep("requests", "Apache-2.0", "https://github.com/psf/requests")))))

    req = next(x for x in n.packages if x.name == "requests")
    assert [f for f, _ in req.licence_files] == ["LICENSE"] and [f for f, _ in req.notice_files] == ["NOTICE"]
    assert req.copyright == ["Copyright 2019 Kenneth Reitz"]
    md = to_markdown(n, today=date(2026, 12, 7))
    assert "## requests 2.0" in md and "### NOTICE" in md and "Requests\nCopyright 2019 Kenneth Reitz" in md
    assert "| requests | 2.0 | Apache-2.0 | Part 0 (via stripe-ish) |" in md


async def test_dual_licence_files_are_all_kept(respx_mock):
    listing = [{"name": n, "type": "file", "download_url": f"{RAW}/o/r/main/{n}"}
               for n in ("LICENSE-APACHE", "LICENSE-MIT", "README.md")] + [
        {"name": "LICENSES", "type": "dir", "download_url": None}]
    respx_mock.get(f"{GH}/o/r/contents").respond(200, json=listing)
    respx_mock.get(f"{RAW}/o/r/main/LICENSE-APACHE").respond(200, text=APACHE_STUB)
    respx_mock.get(f"{RAW}/o/r/main/LICENSE-MIT").respond(200, text="MIT License\n\nCopyright (c) 2024 Someone\n")
    n = await collect(plan(pick("dual", "MIT OR Apache-2.0", "https://github.com/o/r")))
    assert [f for f, _ in n.packages[0].licence_files] == ["LICENSE-APACHE", "LICENSE-MIT"]
    assert n.packages[0].copyright == ["Copyright (c) 2024 Someone"]


async def test_rate_limit_falls_back_to_common_file_names(respx_mock):
    respx_mock.get(url__regex=rf"^{GH}/.*/contents$").respond(
        403, headers={"x-ratelimit-remaining": "0"}, json={"message": "API rate limit exceeded"})
    respx_mock.get(f"{RAW}/o/a/HEAD/LICENSE").respond(200, text="Copyright (c) 2020 A\n")
    respx_mock.get(f"{RAW}/o/a/HEAD/NOTICE.txt").respond(200, text="A notice\n")
    respx_mock.get(f"{RAW}/o/b/HEAD/LICENSE.txt").respond(200, text="Copyright (c) 2021 B\n")
    respx_mock.get(url__regex=rf"^{RAW}/o/[ab]/HEAD/").respond(404)
    n = await collect(plan(pick("a", repo="https://github.com/o/a"), pick("b", repo="https://github.com/o/b")))

    a, b = n.packages
    assert [f for f, _ in a.licence_files] == ["LICENSE"] and [f for f, _ in a.notice_files] == ["NOTICE.txt"]
    assert [f for f, _ in b.licence_files] == ["LICENSE.txt"] and b.copyright == ["Copyright (c) 2021 B"]
    assert len(n.issues) == 1 and "GITHUB_TOKEN" in n.issues[0]


async def test_no_repository_uses_the_standard_text(respx_mock):
    respx_mock.get("https://pypi.org/pypi/quiet/json").respond(200, json={"info": {"project_urls": None}})
    respx_mock.get("https://pypi.org/pypi/other/json").respond(404)
    spdx = respx_mock.get(f"{RAW}/spdx/license-list-data/main/text/MIT.txt").respond(200, text="MIT License\n…")
    n = await collect(plan(pick("quiet"), pick("other")))
    assert n.packages[0].standard_texts == [("MIT", "MIT License\n…")] and n.packages[0].copyright == []
    assert spdx.call_count == 1      # fetched once, used twice
    md = to_markdown(n)
    assert "**quiet 1.0**: no licence file found, so the standard MIT text is used" in md
    assert "### MIT (standard text)" in md


async def test_no_text_at_all_needs_attention(respx_mock):
    respx_mock.get("https://pypi.org/pypi/odd/json").respond(404)
    n = await collect(plan(pick("odd", "LicenseRef-custom")))
    assert "**odd 1.0**: no licence text found (LicenseRef-custom)" in to_markdown(n)


async def test_old_plans_find_dependency_repositories_on_the_registry(respx_mock):
    respx_mock.get("https://registry.npmjs.org/left-pad/latest").respond(
        200, json={"repository": {"type": "git", "url": "git+https://github.com/stevemao/left-pad.git"}})
    respx_mock.get(f"{GH}/stevemao/left-pad/contents").respond(200, json=[
        {"name": "COPYING", "type": "file", "download_url": f"{RAW}/stevemao/left-pad/master/COPYING"}])
    respx_mock.get(f"{RAW}/stevemao/left-pad/master/COPYING").respond(200, text="WTFPL\n")
    respx_mock.get("https://registry.npmjs.org/app/latest").respond(404)
    respx_mock.get(f"{RAW}/spdx/license-list-data/main/text/MIT.txt").respond(404)
    n = await collect(plan(pick("app", source=Source.NPM, deps=checked(dep("left-pad", "WTFPL")))))
    pad = n.packages[1]
    assert pad.repository == "https://github.com/stevemao/left-pad" and pad.licence_files == [("COPYING", "WTFPL\n")]


async def test_empty_plan():
    n = await collect(BuildPlan(idea="x", stack="python", target_license="MIT", components=[]))
    assert "nothing to list" in to_markdown(n)


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
runner = CliRunner()


def test_cli_writes_the_file(tmp_path, respx_mock):
    respx_mock.get(f"{GH}/o/r/contents").respond(200, json=[
        {"name": "LICENSE", "type": "file", "download_url": f"{RAW}/o/r/main/LICENSE"}])
    respx_mock.get(f"{RAW}/o/r/main/LICENSE").respond(200, text="Copyright (c) 2024 R\n")
    plan_file = tmp_path / "wheeling-plan.json"
    plan_file.write_text(plan(pick("r", repo="https://github.com/o/r")).model_dump_json())
    out = tmp_path / "NOTICES.md"
    r = runner.invoke(cli.app, ["notices", str(plan_file), "--out", str(out)])
    assert r.exit_code == 0, r.output
    assert "1 package(s) · wrote" in r.stdout and "Copyright (c) 2024 R" in out.read_text()


def test_cli_needs_a_plan(tmp_path):
    r = runner.invoke(cli.app, ["notices", str(tmp_path / "missing.json")])
    assert r.exit_code == 1 and "missing.json not found. Run `wheeling plan` first." in r.output
