"""CLI commands, with the pipeline faked so nothing touches the network."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from wheeling import __version__, cli
from wheeling.pipeline import build_plan

runner = CliRunner()
EXAMPLE = Path(__file__).parent.parent / "examples" / "invoicing-saas.yaml"


class EmptyProvider:
    name = "empty"

    async def search(self, component, stack, limit=5):
        return []


@pytest.fixture
def offline_plan(monkeypatch):
    """Run the real pipeline with a provider that finds nothing."""
    seen = {}

    async def fake_build_plan(d, target_license="MIT", limit=5, use_cache=True, **kw):
        seen.update(license=target_license, limit=limit, use_cache=use_cache, components=len(d.components),
                    repo_check=kw.get("check_repo_licences"), advisories=kw.get("check_advisories"),
                    dependencies=kw.get("check_dependencies"))
        return await build_plan(d, target_license, providers=[EmptyProvider()], limit=limit)

    monkeypatch.setattr(cli, "build_plan", fake_build_plan)
    return seen


def test_plan_no_repo_check_flag(tmp_path, offline_plan):
    args = ["plan", "--components", str(EXAMPLE), "--out", str(tmp_path / "plan")]
    assert runner.invoke(cli.app, args).exit_code == 0 and offline_plan["repo_check"] is True
    assert runner.invoke(cli.app, [*args, "--no-repo-check"]).exit_code == 0 and offline_plan["repo_check"] is False
    assert runner.invoke(cli.app, [*args, "--no-advisories"]).exit_code == 0 and offline_plan["advisories"] is False
    assert runner.invoke(cli.app, [*args, "--no-dependency-check"]).exit_code == 0
    assert offline_plan["dependencies"] is False


def test_version():
    r = runner.invoke(cli.app, ["version"])
    assert r.exit_code == 0 and r.stdout.strip() == __version__


def test_plan_from_components_file(tmp_path, offline_plan):
    out = tmp_path / "plan"
    r = runner.invoke(cli.app, ["plan", "--components", str(EXAMPLE), "--license", "Apache-2.0",
                                "--out", str(out), "--no-cache", "--limit", "2"])
    assert r.exit_code == 0, r.output
    assert offline_plan == {"license": "Apache-2.0", "limit": 2, "use_cache": False, "repo_check": True,
                            "advisories": True, "dependencies": True, "components": offline_plan["components"]}
    assert offline_plan["components"] > 0
    data = json.loads(out.with_suffix(".json").read_text())
    assert data["target_license"] == "Apache-2.0"
    assert out.with_suffix(".md").exists()
    assert "0 licence conflict(s)" in r.output


def test_plan_needs_idea_or_components():
    r = runner.invoke(cli.app, ["plan"])
    assert r.exit_code != 0


def test_license_check():
    r = runner.invoke(cli.app, ["license", "check", "GPL-3.0", "--target", "MIT"])
    assert r.exit_code == 0
    verdict = json.loads(r.stdout)
    assert verdict["category"] == "strong-copyleft"
    assert "depend" not in verdict["allowed_modes"]


def test_license_compat_conflict_exits_2():
    r = runner.invoke(cli.app, ["license", "compat", "Apache-2.0", "GPL-2.0-only", "--target", "GPL-2.0-only"])
    assert r.exit_code == 2


def test_license_compat_ok():
    r = runner.invoke(cli.app, ["license", "compat", "MIT", "BSD-3-Clause", "--target", "MIT"])
    assert r.exit_code == 0 and "No conflicts" in r.stdout


def test_cache_path_and_clear(tmp_path, monkeypatch):
    monkeypatch.setenv("WHEELING_CACHE_DIR", str(tmp_path / "c"))
    r = runner.invoke(cli.app, ["cache", "path"])
    assert r.stdout.strip() == str(tmp_path / "c" / "http.sqlite")
    r = runner.invoke(cli.app, ["cache", "clear"])
    assert r.exit_code == 0 and "Removed 0 cached response(s)" in r.stdout


def test_plan_prints_warnings(tmp_path, monkeypatch):
    class Limited(EmptyProvider):
        def __init__(self):
            self.issues = []

        async def search(self, component, stack, limit=5):
            self.issues.append(f"GitHub search was rate-limited for '{component.id}'.")
            return []

    async def fake_build_plan(d, target_license="MIT", limit=5, use_cache=True, **kw):
        return await build_plan(d, target_license, providers=[Limited()], limit=limit)

    monkeypatch.setattr(cli, "build_plan", fake_build_plan)
    r = runner.invoke(cli.app, ["plan", "--components", str(EXAMPLE), "--out", str(tmp_path / "p")])
    assert r.exit_code == 0
    assert "search incomplete (6 warning(s))" in r.output
    assert "rate-limited for 'auth'" in r.output


def test_plan_prints_picks_table(tmp_path, monkeypatch):
    from wheeling.models import Candidate, Source

    class OneHit(EmptyProvider):
        async def search(self, component, stack, limit=5):
            if component.id != "auth":
                return []
            return [Candidate(source=Source.PYPI, name="PyJWT", url="https://x", license_raw="MIT",
                              monthly_downloads=10_000_000, is_package=True)]

    async def fake_build_plan(d, target_license="MIT", limit=5, use_cache=True, **kw):
        return await build_plan(d, target_license, providers=[OneHit()], limit=limit)

    monkeypatch.setattr(cli, "build_plan", fake_build_plan)
    r = runner.invoke(cli.app, ["plan", "--components", str(EXAMPLE), "--out", str(tmp_path / "p")])
    lines = r.stdout.splitlines()
    assert lines[0].split() == ["COMPONENT", "PICK", "HOW", "LICENCE"]
    auth = next(line for line in lines if line.startswith("User authentication"))
    assert auth.split()[-3:] == ["PyJWT", "depend", "MIT"]
    assert any(line.startswith("PDF invoice rendering") and "write it" in line for line in lines)
