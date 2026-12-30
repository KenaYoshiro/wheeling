"""`wheeling init` (task 4.5): the skeleton's files from a plan, and the command around them.
No network, no containers (the real install of a skeleton is in test_integrate_docker.py)."""

import json
import tomllib
from datetime import date

import pytest
from typer.testing import CliRunner

from wheeling import cli
from wheeling.integrate import SandboxUnavailable
from wheeling.models import (
    BuildPlan,
    Candidate,
    Component,
    ComponentPlan,
    Integration,
    IntegrationAttempt,
    Source,
)
from wheeling.models import ReuseMode as M
from wheeling.reuse import evaluate_candidate
from wheeling.skeleton import dependencies, identifier, needs_integration, skeleton_files, slug

TODAY = date(2026, 12, 9)
JWT_TEST = "import jwt\n\n\ndef test_smoke():\n    assert jwt.decode(jwt.encode({}, 'k'), 'k', ['HS256']) == {}\n"


def pick(name, mode=M.DEPEND, source=Source.PYPI, stack="python", version="1.0"):
    c = Candidate(source=source, name=name, url=f"https://example.org/{name}", license_raw="MIT",
                  monthly_downloads=5_000_000, is_package=source not in (Source.GITHUB,), latest_version=version)
    e = evaluate_candidate(c, stack, "MIT")
    e.reuse_mode = mode
    return e


def passed(name, source="pypi", test=None, version="1.0"):
    step = "call" if test else "import"
    return Integration(status="passed", attempts=[IntegrationAttempt(
        candidate=f"{source}:{name}", version=version, step=step, ok=True, smoke_test=test)])


def comp(cid, desc="does a thing", pick_=None, integration=None, status=None):
    return ComponentPlan(component=Component(id=cid, name=cid.replace("-", " ").title(), description=desc),
                         pick=pick_, integration=integration, status=status or ("reuse" if pick_ else "write"))


def integrated_plan(stack="python", source=Source.PYPI, license="MIT"):
    s = source.value
    failed = Integration(status="failed", attempts=[
        IntegrationAttempt(candidate=f"{s}:a", step="install", ok=False, reason="no"),
        IntegrationAttempt(candidate=f"{s}:b", step="import", ok=False, reason="no")])
    return BuildPlan(idea="An invoicing app. It sends PDFs.", stack=stack, target_license=license, components=[
        comp("auth", "Log users in", pick("PyJWT", source=source, stack=stack, version="2.15.1"),
             passed("PyJWT", s, JWT_TEST, "2.15.1")),
        comp("jobs", "Background jobs", pick("rq", source=source, stack=stack), passed("rq", s)),
        comp("pdf-export", "Render PDFs", None, failed),
        comp("charts", "Draw charts", pick("o/charts", M.VENDOR, Source.GITHUB, stack),
             Integration(status="skipped", note="vendor picks aren't installed.")),
        comp("search", "Full-text search", pick("o/search", M.REFERENCE, Source.GITHUB, stack),
             Integration(status="skipped")),
        comp("2fa", "Second factor"),
    ], obligations=["PyJWT: Keep the copyright notice and licence text."])


def test_names():
    assert slug("Invoicing App!") == "invoicing-app" and slug("***") == "my-project"
    assert identifier("pdf-export") == "pdf_export" and identifier("2fa") == "c_2fa"


def test_python_skeleton():
    files = skeleton_files(integrated_plan(), "Invoicing App", notices="# Notices\n", today=TODAY)
    assert sorted(files) == sorted([
        "pyproject.toml", ".gitignore", "README.md", "wheeling-plan.json", "THIRD_PARTY_NOTICES.md",
        "src/invoicing_app/__init__.py", "src/invoicing_app/auth.py", "src/invoicing_app/jobs.py",
        "src/invoicing_app/pdf_export.py", "src/invoicing_app/charts.py", "src/invoicing_app/search.py",
        "src/invoicing_app/c_2fa.py", "tests/smoke/test_smoke_pyjwt.py"])
    meta = tomllib.loads(files["pyproject.toml"])
    assert meta["project"]["name"] == "invoicing-app"
    assert meta["project"]["dependencies"] == ["PyJWT>=2.15.1", "rq>=1.0"]
    assert meta["project"]["license"] == "MIT" and meta["project"]["description"] == "An invoicing app."
    assert meta["project"]["optional-dependencies"]["test"] == ["pytest>=8"]
    assert meta["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"] == ["src/invoicing_app"]
    assert files["tests/smoke/test_smoke_pyjwt.py"] == JWT_TEST
    assert BuildPlan.model_validate_json(files["wheeling-plan.json"]).idea.startswith("An invoicing app")
    auth = files["src/invoicing_app/auth.py"]
    assert auth.startswith('"""Auth: Log users in') and "Reuses PyJWT 2.15.1 (MIT)" in auth
    assert "Working example: tests/smoke/test_smoke_pyjwt.py" in auth
    compile(auth, "auth.py", "exec")
    assert "2 candidate(s) failed in the sandbox" in files["src/invoicing_app/pdf_export.py"]
    assert "nothing reusable was found" in files["src/invoicing_app/c_2fa.py"]
    assert "don't copy its code" in files["src/invoicing_app/search.py"]


def test_readme():
    text = skeleton_files(integrated_plan(), "invoicing", today=TODAY)["README.md"]
    assert text.startswith("# invoicing\n\nAn invoicing app. It sends PDFs.")
    assert "on 2026-12-09: 3 of 6 components reuse existing open source; the rest is yours to write." in text
    assert "| Auth | [PyJWT](https://example.org/PyJWT) 2.15.1 | MIT | smoke test passes |" in text
    assert "| Jobs | [rq](https://example.org/rq) 1.0 | MIT | installs and imports |" in text
    assert "## To vendor" in text and "- **Charts**: Vendor (copy" in text
    still = text.split("## Still to write")[1].split("##")[0]
    assert all(f"**{n}**" in still for n in ("Pdf Export", "Search", "2Fa")) and "Auth" not in still
    assert "pytest tests/smoke" in text and "- PyJWT: Keep the copyright notice" in text


@pytest.mark.parametrize("stack, source", [("python", Source.PYPI), ("typescript", Source.NPM)])
def test_readme_without_smoke_tests_doesnt_say_to_run_them(stack, source):
    plan = integrated_plan(stack, source)
    for cp in plan.components:
        for a in cp.integration.attempts if cp.integration else []:
            a.smoke_test = None
    files = skeleton_files(plan, "x", today=TODAY)
    text = files["README.md"]
    assert not any("smoke" in name for name in files)
    assert "pytest tests/smoke" not in text and "test:smoke" not in text and "install" in text


def test_typescript_skeleton():
    files = skeleton_files(integrated_plan("typescript", Source.NPM), "web", today=TODAY)
    pkg = json.loads(files["package.json"])
    assert pkg["dependencies"] == {"PyJWT": "^2.15.1", "rq": "^1.0"} and pkg["type"] == "module"
    assert pkg["scripts"]["test:smoke"] == 'node --test "tests/smoke/*.test.mjs"'
    assert pkg["devDependencies"] == {"typescript": "^5"} and pkg["license"] == "MIT"
    assert "tests/smoke/pyjwt.test.mjs" in files and "tsconfig.json" in files
    assert files["src/pdf-export.ts"].startswith("// Pdf Export: Render PDFs") and "export {};" in files["src/auth.ts"]
    assert "npm run test:smoke" in files["README.md"] and files[".gitignore"].startswith("node_modules/")


def test_javascript_has_no_typescript_setup():
    files = skeleton_files(integrated_plan("javascript", Source.NPM), "web")
    assert "tsconfig.json" not in files and "src/auth.js" in files
    assert "devDependencies" not in json.loads(files["package.json"])


def test_proprietary_projects_get_no_licence_field():
    plan = integrated_plan(license="LicenseRef-Proprietary")
    assert "license" not in tomllib.loads(skeleton_files(plan, "x")["pyproject.toml"])["project"]


def test_a_plan_that_was_not_integrated_uses_every_depend_pick():
    plan = BuildPlan(idea="x", stack="python", target_license="MIT", components=[
        comp("a", pick_=pick("fastapi", version=None)), comp("b", pick_=pick("o/r", M.VENDOR, Source.GITHUB))])
    assert needs_integration(plan)
    assert [(d.name, d.version) for d in dependencies(plan)] == [("fastapi", None)]
    files = skeleton_files(plan, "x")
    assert tomllib.loads(files["pyproject.toml"])["project"]["dependencies"] == ["fastapi"]
    assert "| A | [fastapi](https://example.org/fastapi)  | MIT | not run |" in files["README.md"]
    assert not any(f.startswith("tests/") for f in files)
    assert not needs_integration(integrated_plan())


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
@pytest.fixture
def no_llm_env(monkeypatch):
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "WHEELING_PROVIDER", "WHEELING_MODEL"):
        monkeypatch.delenv(var, raising=False)


def test_cli_init_from_an_integrated_plan(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "collect_notices", lambda plan: (_ for _ in ()).throw(AssertionError("offline")))
    f = tmp_path / "plan.json"
    f.write_text(integrated_plan().model_dump_json())
    r = CliRunner().invoke(cli.app, ["init", str(f), str(tmp_path / "my-app"), "--no-notices"])
    assert r.exit_code == 0, r.output
    assert "2 dependencies, 1 smoke test(s), 3 component(s) still to write" in r.output
    assert (tmp_path / "my-app/src/my_app/auth.py").exists()
    assert (tmp_path / "my-app/tests/smoke/test_smoke_pyjwt.py").read_text() == JWT_TEST
    assert not (tmp_path / "my-app/THIRD_PARTY_NOTICES.md").exists()


def test_cli_init_writes_notices(tmp_path, monkeypatch):
    from wheeling.notices import Notices
    monkeypatch.setattr(cli, "collect_notices",
                        lambda plan: Notices(plan=plan, packages=[], issues=["deps.dev was slow"]))
    f = tmp_path / "plan.json"
    f.write_text(integrated_plan().model_dump_json())
    r = CliRunner().invoke(cli.app, ["init", str(f), str(tmp_path / "app"), "--name", "Billing"])
    assert r.exit_code == 0, r.output
    assert "deps.dev was slow" in r.output and (tmp_path / "app/THIRD_PARTY_NOTICES.md").exists()
    assert 'name = "billing"' in (tmp_path / "app/pyproject.toml").read_text()


def test_cli_init_refuses_a_folder_that_is_not_empty(tmp_path):
    f = tmp_path / "plan.json"
    f.write_text(integrated_plan().model_dump_json())
    (tmp_path / "app").mkdir()
    (tmp_path / "app/keep.txt").write_text("mine")
    r = CliRunner().invoke(cli.app, ["init", str(f), str(tmp_path / "app"), "--no-notices"])
    assert r.exit_code == 1 and "isn't empty" in r.output
    r = CliRunner().invoke(cli.app, ["init", str(f), str(tmp_path / "app"), "--no-notices", "--force"])
    assert r.exit_code == 0 and (tmp_path / "app/keep.txt").read_text() == "mine"


def test_cli_init_unsupported_stack(tmp_path):
    f = tmp_path / "plan.json"
    f.write_text(integrated_plan().model_copy(update={"stack": "go"}).model_dump_json())
    r = CliRunner().invoke(cli.app, ["init", str(f), str(tmp_path / "app")])
    assert r.exit_code == 3 and "not 'go'" in r.output


def test_cli_init_integrates_first_when_needed(tmp_path, monkeypatch, no_llm_env):
    seen = {}

    async def fake(plan, keep, llm=None, policy=None):
        seen["keep"] = keep
        plan.components[0].integration = passed("fastapi")
        return plan, tmp_path
    monkeypatch.setattr(cli, "_integrate", fake)
    f = tmp_path / "plan.json"
    f.write_text(BuildPlan(idea="x", stack="python", target_license="MIT",
                           components=[comp("api", pick_=pick("fastapi"))]).model_dump_json())
    r = CliRunner().invoke(cli.app, ["init", str(f), str(tmp_path / "app"), "--no-notices", "--no-llm"])
    assert r.exit_code == 0, r.output
    assert seen == {"keep": False} and "✅ installs and imports" in r.output
    assert "installs and imports" in (tmp_path / "app/README.md").read_text()
    assert json.loads(f.read_text())["components"][0]["integration"] is None      # the plan file is untouched


def test_cli_init_without_docker_suggests_skipping(tmp_path, monkeypatch, no_llm_env):
    async def fake(plan, keep, llm=None, policy=None):
        raise SandboxUnavailable("docker isn't installed.")
    monkeypatch.setattr(cli, "_integrate", fake)
    f = tmp_path / "plan.json"
    f.write_text(BuildPlan(idea="x", stack="python", target_license="MIT",
                           components=[comp("api", pick_=pick("fastapi"))]).model_dump_json())
    r = CliRunner().invoke(cli.app, ["init", str(f), str(tmp_path / "app"), "--no-llm"])
    assert r.exit_code == 3 and "--no-integrate" in r.output and not (tmp_path / "app").exists()
    r = CliRunner().invoke(cli.app, ["init", str(f), str(tmp_path / "app"), "--no-integrate", "--no-notices"])
    assert r.exit_code == 0 and "fastapi" in (tmp_path / "app/pyproject.toml").read_text()
