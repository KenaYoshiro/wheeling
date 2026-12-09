"""Vendoring (task 4.6): choosing files, reading untrusted archives, the lock file and the header
check. Archives are built here; the forges' APIs are mocked."""

import io
import json
import tarfile
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from wheeling import cli
from wheeling.licenses.repo import Repo
from wheeling.models import BuildPlan, Candidate, Component, ComponentPlan, Source
from wheeling.models import ReuseMode as M
from wheeling.reuse import evaluate_candidate
from wheeling.vendor import (
    Archive,
    Forge,
    VendorError,
    VendorLock,
    check_vendored,
    folder_name,
    header_lines,
    load_lock,
    ref_and_subfolder,
    save_lock,
    select,
    vendor_component,
)

SHA = "a" * 40
SHA2 = "b" * 40
HEADER = "# Copyright (c) 2024 Jane Doe\n# SPDX-License-Identifier: MIT\n"
REPO_FILES = {
    "LICENSE": "MIT License\n\nCopyright (c) 2024 Jane Doe\n",
    "NOTICE": "Slugger includes code by Jane Doe.\n",
    "README.md": "# slugger\n",
    "setup.py": "from setuptools import setup\n",
    "slugger/__init__.py": HEADER + "from .core import slug\n",
    "slugger/core.py": HEADER + "def slug(s):\n    return s.lower()\n",
    "slugger/_data.pyi": "x: int\n",
    "tests/test_core.py": "def test(): pass\n",
    "docs/conf.py": "project = 'x'\n",
    ".github/workflows/ci.py": "x = 1\n",
    "tools/release.py": "x = 1\n",
    "slugger/test_inline.py": "x = 1\n",
}


def tarball(files: dict[str, str], top="slugger-aaaa", extra=None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(f"{top}/{path}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        for info in extra or []:
            tar.addfile(info, io.BytesIO(b"evil") if info.isreg() else None)
    return buf.getvalue()


def vendor_cp(url="https://github.com/jane/slugger", cid="slugs", name="jane/slugger"):
    c = Candidate(source=Source.GITHUB, name=name, url=url, license_raw="MIT", is_package=False)
    e = evaluate_candidate(c, "python", "MIT")
    e.reuse_mode = M.VENDOR
    return ComponentPlan(component=Component(id=cid, name=cid.title(), description="d"), pick=e, status="reuse")


def mock_github(respx_mock, files=REPO_FILES, sha=SHA, path="jane/slugger"):
    respx_mock.get(f"https://api.github.com/repos/{path}").respond(json={"default_branch": "main"})
    respx_mock.get(f"https://api.github.com/repos/{path}/commits/main").respond(json={"sha": sha})
    return respx_mock.get(f"https://api.github.com/repos/{path}/tarball/{sha}").respond(content=tarball(files))


# --------------------------------------------------------------------------- #
# Pure parts
# --------------------------------------------------------------------------- #
def test_default_selection_is_the_stack_source_without_tests_docs_and_tools():
    sources, licences = select(list(REPO_FILES), "python")
    assert sources == ["slugger/__init__.py", "slugger/_data.pyi", "slugger/core.py"]
    assert licences == ["LICENSE", "NOTICE"]


def test_selection_in_a_subfolder_and_with_globs():
    paths = ["LICENSE", "pkgs/a/LICENSE.txt", "pkgs/a/src/a.ts", "pkgs/a/src/a.test.ts", "pkgs/b/b.ts",
             "pkgs/a/jest.config.js"]
    assert select(paths, "typescript", "pkgs/a") == (["pkgs/a/src/a.ts"], ["LICENSE", "pkgs/a/LICENSE.txt"])
    assert select(list(REPO_FILES), "python", include=["slugger/core.py", "tools/*"])[0] == \
        ["slugger/core.py", "tools/release.py"]


@pytest.mark.parametrize(("url", "host", "expected"), [
    ("https://github.com/o/r", "github.com", (None, None)),
    ("https://github.com/o/r/tree/v2/src/pkg", "github.com", ("v2", "src/pkg")),
    ("https://gitlab.com/g/s/r/-/tree/main/lib", "gitlab.com", ("main", "lib")),
    ("https://codeberg.org/o/r/src/branch/dev", "codeberg.org", ("dev", None)),
])
def test_ref_and_subfolder(url, host, expected):
    assert ref_and_subfolder(url, host) == expected


def test_header_lines():
    text = HEADER + "from .__version__ import __copyright__\n\ndef f(): pass\n" + "\n" * 40 + "# Copyright late\n"
    assert header_lines(text) == ["# Copyright (c) 2024 Jane Doe", "# SPDX-License-Identifier: MIT"]


def test_folder_names():
    repo = Repo("github.com", "jane", "slugger")
    assert folder_name(repo, {}) == "slugger"
    assert folder_name(repo, {"slugger": "github.com/jane/slugger"}) == "slugger"
    assert folder_name(repo, {"slugger": "gitlab.com/other/slugger"}) == "jane-slugger"


def test_untrusted_archive_entries_are_ignored():
    link = tarfile.TarInfo("top/link.py")
    link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
    up = tarfile.TarInfo("top/../../escape.py")
    up.size = 4
    absolute = tarfile.TarInfo("/abs.py")
    absolute.size = 4
    hard = tarfile.TarInfo("top/hard.py")
    hard.type, hard.linkname = tarfile.LNKTYPE, "top/ok.py"
    archive = Archive(tarball({"ok.py": "x = 1\n"}, top="top", extra=[link, up, absolute, hard]))
    assert list(archive.files) == ["ok.py"] and archive.read("ok.py") == b"x = 1\n"


def test_unreadable_archive():
    with pytest.raises(VendorError, match="couldn't be read"):
        Archive(b"not a tarball")


# --------------------------------------------------------------------------- #
# Forges
# --------------------------------------------------------------------------- #
async def test_github_commit_and_archive_with_token(respx_mock):
    route = mock_github(respx_mock)
    async with httpx.AsyncClient() as c:
        forge = Forge(c, github_token="tok-1")
        repo = Repo("github.com", "jane", "slugger")
        assert await forge.commit(repo) == SHA
        assert await forge.commit(repo, SHA2) == SHA2          # a commit in the URL needs no lookup
        assert (await forge.archive(repo, SHA)).startswith(b"\x1f\x8b")
    assert route.calls.last.request.headers["Authorization"] == "Bearer tok-1"


async def test_gitlab_and_codeberg_commits(respx_mock):
    respx_mock.get("https://gitlab.com/api/v4/projects/g%2Fsub%2Fr/repository/branches/dev").respond(
        json={"commit": {"id": SHA}})
    respx_mock.get("https://codeberg.org/api/v1/repos/o/r").respond(json={"default_branch": "main"})
    respx_mock.get("https://codeberg.org/api/v1/repos/o/r/branches/main").respond(json={"commit": {"id": SHA2}})
    async with httpx.AsyncClient() as c:
        forge = Forge(c, github_token="", gitlab_token="")
        assert await forge.commit(Repo("gitlab.com", "g/sub", "r"), "dev") == SHA
        assert await forge.commit(Repo("codeberg.org", "o", "r")) == SHA2
    assert forge.archive_url(Repo("gitlab.com", "g/sub", "r"), SHA) == \
        f"https://gitlab.com/api/v4/projects/g%2Fsub%2Fr/repository/archive.tar.gz?sha={SHA}"
    assert forge.archive_url(Repo("codeberg.org", "o", "r"), SHA) == \
        f"https://codeberg.org/api/v1/repos/o/r/archive/{SHA}.tar.gz"


@pytest.mark.parametrize(("response", "message"), [
    (httpx.Response(404), "wasn't found"),
    (httpx.Response(500), "HTTP 500"),
    (httpx.Response(200, json={}), "no default branch"),
    (httpx.Response(200, text="<html>"), "didn't answer with JSON"),
])
async def test_forge_errors(respx_mock, response, message):
    respx_mock.get("https://api.github.com/repos/o/r").mock(return_value=response)
    async with httpx.AsyncClient() as c:
        with pytest.raises(VendorError, match=message):
            await Forge(c, github_token="").commit(Repo("github.com", "o", "r"))


async def test_bad_commit_answer(respx_mock):
    respx_mock.get("https://api.github.com/repos/o/r/commits/main").respond(json={"sha": "nope"})
    async with httpx.AsyncClient() as c:
        with pytest.raises(VendorError, match="Couldn't find the commit"):
            await Forge(c, github_token="").commit(Repo("github.com", "o", "r"), "main")


async def test_archive_too_large(respx_mock, monkeypatch):
    monkeypatch.setattr("wheeling.vendor.MAX_ARCHIVE", 10)
    respx_mock.get(f"https://api.github.com/repos/o/r/tarball/{SHA}").respond(content=b"x" * 100)
    async with httpx.AsyncClient() as c:
        with pytest.raises(VendorError, match="larger than"):
            await Forge(c, github_token="").archive(Repo("github.com", "o", "r"), SHA)


async def test_archive_download_failure(respx_mock):
    respx_mock.get(f"https://api.github.com/repos/o/r/tarball/{SHA}").respond(403)
    async with httpx.AsyncClient() as c:
        with pytest.raises(VendorError, match="HTTP 403"):
            await Forge(c, github_token="").archive(Repo("github.com", "o", "r"), SHA)


# --------------------------------------------------------------------------- #
# Vendoring and the header check
# --------------------------------------------------------------------------- #
async def vendor(tmp_path, cp=None, lock=None, **kw):
    lock = lock if lock is not None else VendorLock()
    async with httpx.AsyncClient() as c:
        entry = await vendor_component(cp or vendor_cp(), "python", tmp_path, Forge(c, github_token=""), lock, **kw)
    save_lock(tmp_path, lock)
    return entry


async def test_vendoring_copies_source_and_notices_with_provenance(tmp_path, respx_mock):
    mock_github(respx_mock)
    entry = await vendor(tmp_path)
    root = tmp_path / "third_party/slugger"
    assert sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()) == \
        ["LICENSE", "NOTICE", "slugger/__init__.py", "slugger/_data.pyi", "slugger/core.py"]
    assert (root / "slugger/core.py").read_text() == REPO_FILES["slugger/core.py"]      # byte for byte
    lock = load_lock(tmp_path)
    assert lock.packages == [entry]
    assert (entry.commit, entry.repository, entry.license, entry.folder) == \
        (SHA, "github.com/jane/slugger", "MIT", "third_party/slugger")
    core = next(f for f in entry.files if f.source == "slugger/core.py")
    assert core.path == "third_party/slugger/slugger/core.py" and len(core.sha256) == 64
    assert core.header == ["# Copyright (c) 2024 Jane Doe", "# SPDX-License-Identifier: MIT"]
    assert entry.licence_files == ["third_party/slugger/LICENSE", "third_party/slugger/NOTICE"]
    assert check_vendored(tmp_path) == []


async def test_header_check(tmp_path, respx_mock):
    mock_github(respx_mock)
    await vendor(tmp_path)
    core = tmp_path / "third_party/slugger/slugger/core.py"
    core.write_text(core.read_text() + "\n\ndef extra():\n    pass\n")       # changed, header kept: fine
    assert check_vendored(tmp_path) == []
    core.write_text("def slug(s):\n    return s\n")                          # header removed
    init = tmp_path / "third_party/slugger/slugger/__init__.py"
    init.unlink()
    (tmp_path / "third_party/slugger/LICENSE").unlink()
    (tmp_path / "third_party/slugger/NOTICE").unlink()
    problems = check_vendored(tmp_path)
    assert problems == [
        "third_party/slugger: its LICENSE/NOTICE file is missing.",
        "third_party/slugger/slugger/__init__.py: missing (remove it from vendor.lock.json if it's no longer used).",
        "third_party/slugger/slugger/core.py: changed and lost its licence header ('# Copyright (c) 2024 Jane Doe').",
    ]


async def test_revendoring_replaces_the_files_unless_they_were_changed(tmp_path, respx_mock):
    mock_github(respx_mock)
    await vendor(tmp_path)
    files = {k: v for k, v in REPO_FILES.items() if k != "slugger/_data.pyi"}
    mock_github(respx_mock, files, SHA2)
    lock = load_lock(tmp_path)
    entry = await vendor(tmp_path, lock=lock)
    assert entry.commit == SHA2 and len(load_lock(tmp_path).packages) == 1
    assert not (tmp_path / "third_party/slugger/slugger/_data.pyi").exists()     # gone upstream, gone here
    (tmp_path / "third_party/slugger/slugger/core.py").write_text("mine\n")
    with pytest.raises(VendorError, match="1 vendored file\\(s\\) were changed"):
        await vendor(tmp_path, lock=load_lock(tmp_path))
    await vendor(tmp_path, lock=load_lock(tmp_path), force=True)
    assert (tmp_path / "third_party/slugger/slugger/core.py").read_text() == REPO_FILES["slugger/core.py"]


async def test_an_existing_folder_not_in_the_lock_is_not_overwritten(tmp_path, respx_mock):
    mock_github(respx_mock)
    (tmp_path / "third_party/slugger").mkdir(parents=True)
    (tmp_path / "third_party/slugger/mine.py").write_text("x")
    with pytest.raises(VendorError, match="isn't in vendor.lock.json"):
        await vendor(tmp_path)


async def test_subfolder_url_and_include(tmp_path, respx_mock):
    files = {"LICENSE": "MIT", "pkg/a/one.py": HEADER, "pkg/a/two.py": "x", "pkg/b/three.py": "x"}
    respx_mock.get("https://api.github.com/repos/jane/mono/commits/v1").respond(json={"sha": SHA})
    respx_mock.get(f"https://api.github.com/repos/jane/mono/tarball/{SHA}").respond(content=tarball(files))
    cp = vendor_cp("https://github.com/jane/mono/tree/v1/pkg/a", name="jane/mono")
    entry = await vendor(tmp_path, cp, include=["pkg/a/one.py"])
    assert entry.subfolder == "pkg/a" and [f.path for f in entry.files] == ["third_party/mono/one.py"]


@pytest.mark.parametrize(("files", "kw", "message"), [
    ({"core.py": "x"}, {}, "has no LICENSE, COPYING or NOTICE"),
    ({"LICENSE": "MIT", "README.md": "x"}, {}, "Choose files with --include"),
    ({"LICENSE": "MIT", "a.py": "x"}, {"include": ["nope/*"]}, "Check the --include patterns"),
])
async def test_nothing_to_vendor(tmp_path, respx_mock, files, kw, message):
    mock_github(respx_mock, files)
    with pytest.raises(VendorError, match=message):
        await vendor(tmp_path, **kw)


async def test_limits(tmp_path, respx_mock, monkeypatch):
    mock_github(respx_mock)
    monkeypatch.setattr("wheeling.vendor.MAX_FILES", 2)
    with pytest.raises(VendorError, match="3 files is more than 2"):
        await vendor(tmp_path)
    monkeypatch.setattr("wheeling.vendor.MAX_FILES", 400)
    monkeypatch.setattr("wheeling.vendor.MAX_BYTES", 10)
    with pytest.raises(VendorError, match="KB of source is more than"):
        await vendor(tmp_path)


async def test_only_forge_repositories(tmp_path):
    with pytest.raises(VendorError, match="only GitHub, GitLab and Codeberg"):
        await vendor(tmp_path, vendor_cp("https://example.org/x", name="x"))


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def write_plan(tmp_path: Path, *cps) -> Path:
    f = tmp_path / "plan.json"
    f.write_text(BuildPlan(idea="x", stack="python", target_license="MIT", components=list(cps)).model_dump_json())
    return f


def test_cli_vendor_add_and_check(tmp_path, respx_mock):
    mock_github(respx_mock)
    f = write_plan(tmp_path, vendor_cp())
    r = CliRunner().invoke(cli.app, ["vendor", "add", str(f), "--into", str(tmp_path)])
    assert r.exit_code == 0, r.output
    assert "✅ jane/slugger: 3 file(s) from github.com/jane/slugger at aaaaaaaaaaaa" in r.output
    assert json.loads((tmp_path / "third_party/vendor.lock.json").read_text())["packages"][0]["commit"] == SHA
    r = CliRunner().invoke(cli.app, ["vendor", "check", str(tmp_path)])
    assert r.exit_code == 0 and "1 package(s), 3 file(s) checked · 0 problem(s)" in r.output
    (tmp_path / "third_party/slugger/slugger/core.py").write_text("x\n")
    r = CliRunner().invoke(cli.app, ["vendor", "check", str(tmp_path)])
    assert r.exit_code == 1 and "lost its licence header" in r.output


def test_cli_vendor_add_failure(tmp_path):
    f = write_plan(tmp_path, vendor_cp("https://example.org/x", name="x"))
    r = CliRunner().invoke(cli.app, ["vendor", "add", str(f), "--into", str(tmp_path)])
    assert r.exit_code == 1 and "only GitHub, GitLab and Codeberg" in r.output


def test_cli_nothing_to_vendor(tmp_path):
    f = write_plan(tmp_path, vendor_cp())
    r = CliRunner().invoke(cli.app, ["vendor", "add", str(f), "--only", "other"])
    assert r.exit_code == 0 and "no `vendor` picks with those ids" in r.output


def test_cli_init_vendors_and_says_so(tmp_path, respx_mock):
    mock_github(respx_mock)
    f = write_plan(tmp_path, vendor_cp(), vendor_cp("https://example.org/y", cid="other", name="y"))
    r = CliRunner().invoke(cli.app, ["init", str(f), str(tmp_path / "app"), "--no-notices"])
    assert r.exit_code == 0, r.output
    assert "⚠️  y: only GitHub" in r.output and "1 vendored" in r.output
    readme = (tmp_path / "app/README.md").read_text()
    assert "## Vendored" in readme and "into third_party/slugger/ at commit aaaaaaaaaaaa" in readme
    assert "## To vendor" in readme and "wheeling vendor add wheeling-plan.json" in readme
    assert "Vendored from https://github.com/jane/slugger" in (tmp_path / "app/src/app/slugs.py").read_text()
    assert (tmp_path / "app/third_party/slugger/LICENSE").exists()
    r = CliRunner().invoke(cli.app, ["vendor", "check", str(tmp_path / "app")])
    assert r.exit_code == 0
