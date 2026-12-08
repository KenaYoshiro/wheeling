"""The sandbox runner (task 4.2) without a container runtime: a fake sandbox plays the containers'
part; the isolation flags and the timeout handling are checked on their own."""

import json
import os
import stat
from pathlib import Path

import pytest
from typer.testing import CliRunner

from wheeling import cli
from wheeling.integrate import (
    DockerSandbox,
    Limits,
    RunResult,
    SandboxUnavailable,
    UnsupportedStack,
    check_picks,
    integrate_plan,
    kit_for,
)
from wheeling.integrate.checks import NODE, PYTHON, key_line
from wheeling.integrate.sandbox import ENV, _exec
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


class FakeSandbox:
    """Writes the result files the in-container scripts would write."""

    def __init__(self, workdir: Path, install: dict | None = None, imports: dict | None = None,
                 install_run: RunResult | None = None, import_run: RunResult | None = None):
        self.workdir = workdir
        self.limits = Limits(install_seconds=60, import_seconds=10)
        self.install, self.imports = install, imports
        self.install_run = install_run or RunResult(0, "", 3.0)
        self.import_run = import_run or RunResult(0, "", 1.0)
        self.calls: list[tuple[str, list[str], bool, float]] = []
        self.pulled: list[str] = []

    def host(self, path: str) -> Path:
        return self.workdir / path.removeprefix("/work/")

    async def ensure_image(self, image):
        self.pulled.append(image)

    async def run(self, image, command, *, network, timeout):
        self.calls.append((image, command, network, timeout))
        if network:
            if self.install is not None:
                self.host(command[-1]).write_text(json.dumps(self.install))
            return self.install_run
        if self.imports is not None:
            self.host(command[-2]).write_text(json.dumps(self.imports))
        return self.import_run

    def close(self):
        pass


def ok(seconds=1.0, built=False):
    return {"ok": True, "built": built, "seconds": seconds, "output": ""}


def failed(output):
    return {"ok": False, "built": False, "seconds": 2.0, "output": output}


UV_NO_VERSION = """  × No solution found when resolving dependencies:
  ╰─▶ Because there is no version of fastapi-mail==99.0 and you require fastapi-mail==99.0, we can
      conclude that your requirements are unsatisfiable."""
TRACEBACK = """Traceback (most recent call last):
  File "<string>", line 1, in <module>
ModuleNotFoundError: No module named '_native'"""


# --------------------------------------------------------------------------- #
# Install, then import
# --------------------------------------------------------------------------- #
async def test_installs_with_network_and_imports_without(tmp_path):
    box = FakeSandbox(tmp_path, install={"fastapi": ok(2.0), "PyJWT": ok(1.0)},
                      imports={"fastapi": {"ok": True, "modules": ["fastapi"], "seconds": 0.5, "output": ""},
                               "PyJWT": {"ok": True, "modules": ["jwt"], "seconds": 0.25, "output": ""}})
    attempts = await check_picks(box, PYTHON, [("fastapi", "0.115.0"), ("PyJWT", "2.10.1")])

    (img1, install, net1, t1), (img2, imports, net2, t2) = box.calls
    assert img1 == img2 == PYTHON.image and net1 is True and net2 is False
    assert install[:2] == ["python3", "/work/.wheeling/py_install.py"] and t1 == 60
    assert imports[0] == "/work/.venv/bin/python" and imports[-1] == "10" and t2 == 2 * 10 + 30
    assert json.loads((tmp_path / ".wheeling/install-spec.json").read_text()) == {
        "packages": [["fastapi", "0.115.0"], ["PyJWT", "2.10.1"]]}
    assert json.loads((tmp_path / ".wheeling/import-spec.json").read_text()) == {"packages": ["fastapi", "PyJWT"]}
    assert (tmp_path / ".wheeling/py_install.py").exists() and (tmp_path / ".wheeling/py_imports.py").exists()
    assert attempts["fastapi"] == IntegrationAttempt(candidate="pypi:fastapi", version="0.115.0", step="import",
                                                     ok=True, seconds=2.5)
    assert attempts["PyJWT"].ok and attempts["PyJWT"].seconds == 1.25


async def test_install_failure_skips_the_import_and_says_why(tmp_path):
    box = FakeSandbox(tmp_path, install={"fastapi": ok(), "fastapi-mail": failed(UV_NO_VERSION)},
                      imports={"fastapi": {"ok": True, "seconds": 0.1}})
    attempts = await check_picks(box, PYTHON, [("fastapi", "1"), ("fastapi-mail", "99.0")])
    bad = attempts["fastapi-mail"]
    assert (bad.step, bad.ok) == ("install", False)
    assert bad.reason.startswith("╰─▶ Because there is no version of fastapi-mail==99.0")
    assert json.loads((tmp_path / ".wheeling/import-spec.json").read_text()) == {"packages": ["fastapi"]}


async def test_import_failure_keeps_the_key_line(tmp_path):
    box = FakeSandbox(tmp_path, install={"foo": ok(built=True)},
                      imports={"foo": {"ok": False, "modules": ["foo"], "seconds": 0.3, "output": TRACEBACK}})
    attempt = (await check_picks(box, PYTHON, [("foo", "1.0")]))["foo"]
    assert (attempt.step, attempt.ok, attempt.built_from_source) == ("import", False, True)
    assert attempt.reason == "ModuleNotFoundError: No module named '_native'"


async def test_nothing_installed_means_no_import_container(tmp_path):
    box = FakeSandbox(tmp_path, install={"foo": failed("npm error 404 Not Found - GET https://registry/foo")})
    attempts = await check_picks(box, NODE, [("foo", "1.0")])
    assert len(box.calls) == 1 and attempts["foo"].candidate == "npm:foo"
    assert attempts["foo"].reason == "npm error 404 Not Found - GET https://registry/foo"


async def test_install_phase_timeout(tmp_path):
    box = FakeSandbox(tmp_path, install_run=RunResult(None, "Downloading…", 60.0))
    attempt = (await check_picks(box, PYTHON, [("big", "1.0")]))["big"]
    assert (attempt.step, attempt.ok, attempt.seconds) == ("install", False, 60.0)
    assert attempt.reason == "Installing took longer than 60 s and was stopped."


async def test_install_script_crash_without_results(tmp_path):
    box = FakeSandbox(tmp_path, install_run=RunResult(1, "error: Failed to create virtualenv\n", 0.5))
    attempt = (await check_picks(box, PYTHON, [("x", None)]))["x"]
    assert attempt.reason == "error: Failed to create virtualenv"


async def test_import_phase_timeout(tmp_path):
    box = FakeSandbox(tmp_path, install={"x": ok()}, import_run=RunResult(None, "", 40.0))
    attempt = (await check_picks(box, PYTHON, [("x", "1")]))["x"]
    assert attempt.reason == "Importing took longer than 40 s and was stopped." and not attempt.ok


async def test_same_package_picked_twice_is_installed_once(tmp_path):
    box = FakeSandbox(tmp_path, install={"x": ok()}, imports={"x": {"ok": True}})
    attempts = await check_picks(box, PYTHON, [("x", "1"), ("x", "1")])
    assert list(attempts) == ["x"]
    assert json.loads((tmp_path / ".wheeling/install-spec.json").read_text()) == {"packages": [["x", "1"]]}


@pytest.mark.parametrize("output,line", [
    ("", None),
    ("all good\n", "all good"),
    (TRACEBACK, "ModuleNotFoundError: No module named '_native'"),
    ("npm error code E404\nnpm error 404 Not Found - GET x\nnpm error A complete log …", "npm error A complete log …"),
])
def test_key_line(output, line):
    assert key_line(output) == line


# --------------------------------------------------------------------------- #
# The plan
# --------------------------------------------------------------------------- #
def pick(name, mode=M.DEPEND, source=Source.PYPI):
    c = Candidate(source=source, name=name, url=f"https://pypi.org/project/{name}/", license_raw="MIT",
                  monthly_downloads=5_000_000, is_package=source != Source.GITHUB, latest_version="1.0")
    e = evaluate_candidate(c, "python", "MIT")
    e.reuse_mode = mode
    return e


def plan(*evals, stack="python"):
    comps = [ComponentPlan(component=Component(id=f"c{i}", name=f"C{i}", description="d"), pick=e, status="reuse")
             for i, e in enumerate(evals)]
    comps.append(ComponentPlan(component=Component(id="w", name="Write", description="d"), status="write"))
    return BuildPlan(idea="x", stack=stack, target_license="MIT", components=comps)


async def test_integrate_plan_records_results(tmp_path):
    box = FakeSandbox(tmp_path, install={"good": ok(), "bad": failed("error: no wheel")},
                      imports={"good": {"ok": True}})
    p = await integrate_plan(plan(pick("good"), pick("bad"), pick("o/repo", M.VENDOR, Source.GITHUB)), box)
    good, bad, vendored, written = p.components
    assert good.integration.status == "passed" and good.integration.attempts[0].candidate == "pypi:good"
    assert bad.integration.status == "failed" and bad.integration.attempts[0].reason == "error: no wheel"
    assert vendored.integration == Integration(status="skipped", note="vendor picks aren't installed.")
    assert written.integration is None
    assert box.pulled == [PYTHON.image]
    again = BuildPlan.model_validate_json(p.model_dump_json())     # the JSON round-trips
    assert again.components[1].integration.attempts[0].step == "install"


async def test_nothing_to_install(tmp_path):
    box = FakeSandbox(tmp_path)
    p = await integrate_plan(plan(pick("o/r", M.REFERENCE, Source.GITHUB)), box)
    assert box.calls == [] and p.components[0].integration.status == "skipped"


def test_old_plans_still_load():
    old = plan(pick("x")).model_dump(mode="json")
    for cp in old["components"]:
        del cp["integration"]
    assert BuildPlan.model_validate(old).components[0].integration is None


@pytest.mark.parametrize("stack,kit", [("python", PYTHON), ("TypeScript", NODE), ("javascript", NODE)])
def test_kits(stack, kit):
    assert kit_for(stack) is kit and "@sha256:" in kit.image


def test_other_stacks_are_not_integrated_yet():
    with pytest.raises(UnsupportedStack, match="not 'rust'"):
        kit_for("rust")


# --------------------------------------------------------------------------- #
# The container: isolation flags, timeouts, availability
# --------------------------------------------------------------------------- #
def test_every_isolation_flag(tmp_path):
    box = DockerSandbox(runtime="docker", workdir=tmp_path)
    offline = box.command("img@sha256:1", ["python3", "-V"], network=False, name="wheeling-x")
    assert offline[:3] == ["docker", "run", "--rm"] and offline[-3:] == ["img@sha256:1", "python3", "-V"]
    for flag in ["--network=none", "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
                 "--memory=2g", "--cpus=2", "--pids-limit=256", "--label=wheeling=1", "--pull=never",
                 f"--volume={tmp_path.resolve()}:/work", "--workdir=/work", "--name=wheeling-x",
                 "--tmpfs=/tmp:rw,exec,size=512m", f"--user={os.getuid()}:{os.getgid()}"]:
        assert flag in offline, flag
    assert "--network=bridge" in box.command("img", [], network=True, name="n")
    assert not any(a.startswith("--env=GITHUB_TOKEN") or "/var/run/docker.sock" in a for a in offline)
    assert sorted(a for a in offline if a.startswith("--env=")) == sorted(f"--env={k}={v}" for k, v in ENV.items())


def test_host_secrets_never_reach_the_command(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "tok-9f3a1c")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "key-9f3a1c")
    line = " ".join(DockerSandbox(runtime="docker", workdir=tmp_path).command("i", [], network=True, name="n"))
    assert "9f3a1c" not in line


def fake_runtime(tmp_path: Path, body: str) -> str:
    script = tmp_path / "fake-docker"
    script.write_text("#!/bin/sh\n" + body)
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


async def test_run_captures_output_and_exit_code(tmp_path):
    runtime = fake_runtime(tmp_path, 'echo "ran: $1"; exit 3\n')
    result = await DockerSandbox(runtime=runtime, workdir=tmp_path).run("img", ["x"], network=False, timeout=10)
    assert result.exit_code == 3 and result.output == "ran: run\n" and not result.ok and not result.timed_out


async def test_timeout_kills_the_container(tmp_path):
    log = tmp_path / "calls"
    runtime = fake_runtime(tmp_path, f'echo "$1 $2" >> {log}\nif [ "$1" = run ]; then exec sleep 30; fi\n')
    result = await DockerSandbox(runtime=runtime, workdir=tmp_path).run("img", ["x"], network=False, timeout=0.5)
    assert result.timed_out and result.seconds < 10
    calls = log.read_text().splitlines()
    assert calls[0].startswith("run --rm") and calls[1].startswith("kill wheeling-")


async def test_missing_program():
    assert (await _exec(["/nonexistent/docker", "info"], 5))[0] == 127


async def test_no_runtime_installed():
    with pytest.raises(SandboxUnavailable, match="isn't installed.*brew install colima"):
        await DockerSandbox.check("no-such-container-runtime")


async def test_runtime_installed_but_not_running(tmp_path):
    runtime = fake_runtime(tmp_path, 'echo "Cannot connect to the Docker daemon"; exit 1\n')
    with pytest.raises(SandboxUnavailable, match="not running.*Cannot connect"):
        await DockerSandbox.check(runtime)


async def test_runtime_ok_and_podman_by_env(tmp_path, monkeypatch):
    runtime = fake_runtime(tmp_path, 'echo "27.0.1"\n')
    assert await DockerSandbox.check(runtime) == runtime
    monkeypatch.setenv("WHEELING_CONTAINER", "podman")
    assert DockerSandbox(workdir=tmp_path).runtime == "podman"


async def test_image_pulled_only_when_missing(tmp_path):
    log = tmp_path / "calls"
    runtime = fake_runtime(tmp_path, f'echo "$1 $2" >> {log}\nif [ "$2" = inspect ]; then exit 1; fi\n')
    await DockerSandbox(runtime=runtime, workdir=tmp_path).ensure_image("img")
    assert log.read_text().splitlines() == ["image inspect", "pull img"]


async def test_failed_pull(tmp_path):
    runtime = fake_runtime(tmp_path, 'echo "denied"; exit 1\n')
    with pytest.raises(SandboxUnavailable, match="Couldn't pull img: denied"):
        await DockerSandbox(runtime=runtime, workdir=tmp_path).ensure_image("img")


def test_close_removes_the_folder(tmp_path):
    box = DockerSandbox(runtime="docker")
    (box.workdir / "f").write_text("x")
    box.close()
    assert not box.workdir.exists()


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def test_cli_without_a_runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("WHEELING_CONTAINER", "no-such-container-runtime")
    f = tmp_path / "plan.json"
    f.write_text(plan(pick("x")).model_dump_json())
    r = CliRunner().invoke(cli.app, ["integrate", str(f)])
    assert r.exit_code == 3 and "only inside a container" in r.output
    assert "integration" not in json.loads(f.read_text())["components"][0] or \
        json.loads(f.read_text())["components"][0]["integration"] is None


def test_cli_unsupported_stack(tmp_path):
    f = tmp_path / "plan.json"
    f.write_text(plan(pick("x"), stack="go").model_dump_json())
    r = CliRunner().invoke(cli.app, ["integrate", str(f)])
    assert r.exit_code == 3 and "not 'go'" in r.output


def test_cli_writes_results(tmp_path, monkeypatch):
    async def fake(p, keep):
        box = FakeSandbox(tmp_path, install={"good": ok(1.5, built=True), "bad": failed(TRACEBACK)},
                          imports={"good": {"ok": True, "seconds": 0.5}})
        return await integrate_plan(p, box), tmp_path
    monkeypatch.setattr(cli, "_integrate", fake)
    f, out = tmp_path / "plan.json", tmp_path / "out.json"
    f.write_text(plan(pick("good"), pick("bad"), pick("o/r", M.VENDOR, Source.GITHUB)).model_dump_json())
    r = CliRunner().invoke(cli.app, ["integrate", str(f), "-o", str(out)])
    assert r.exit_code == 1
    assert "| C0 | good | ✅ installs and imports (built from source) | 2 |" in r.output
    assert "| C1 | bad | ❌ install failed: ModuleNotFoundError: No module named '_native' | 2 |" in r.output
    assert "| C2 | o/r | – vendor picks aren't installed. |  |" in r.output
    assert "1 passed, 1 failed" in r.output
    assert json.loads(out.read_text())["components"][0]["integration"]["status"] == "passed"
