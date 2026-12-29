"""Hardening (task 4.8): cancellation, cleanup of leftovers, limits from the policy file and clear
errors. A shell script plays the container runtime."""

import asyncio
import os
import socket
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest
from typer.testing import CliRunner

from wheeling import cli
from wheeling.integrate import DockerSandbox, Limits, SandboxUnavailable
from wheeling.integrate import sandbox as sb
from wheeling.policy import PolicyError, policy_from_dict

HOST = socket.gethostname()


def fake_runtime(tmp_path: Path, body: str, name="fake-docker") -> str:
    script = tmp_path / name
    script.write_text("#!/bin/sh\n" + body)
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


def dead_pid() -> int:
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


# --------------------------------------------------------------------------- #
# The sandbox's own containers
# --------------------------------------------------------------------------- #
def test_labels_name_the_sandbox_host_and_process(tmp_path):
    box = DockerSandbox(runtime="docker", workdir=tmp_path)
    cmd = box.command("img", ["x"], network=False, name="n")
    for label in ["wheeling=1", f"wheeling.sandbox={box.id}", f"wheeling.host={HOST}", f"wheeling.pid={os.getpid()}"]:
        assert f"--label={label}" in cmd
    assert "--userns=keep-id" not in cmd
    assert "--userns=keep-id" in DockerSandbox(runtime="/usr/bin/podman", workdir=tmp_path).command(
        "img", [], network=False, name="n")


def test_a_new_sandbox_folder_records_its_owner():
    box = DockerSandbox(runtime="docker")
    try:
        assert (box.workdir / sb.OWNER_FILE).read_text() == f"{HOST} {os.getpid()}"
        assert box.workdir.name.startswith("wheeling-")
    finally:
        box.close()
    assert not box.workdir.exists()


async def test_cancelling_a_run_kills_its_container(tmp_path):
    log = tmp_path / "calls"
    runtime = fake_runtime(tmp_path, f'echo "$1 $2" >> {log}\nif [ "$1" = run ]; then exec sleep 30; fi\n')
    box = DockerSandbox(runtime=runtime, workdir=tmp_path)
    task = asyncio.create_task(box.run("img", ["x"], network=False, timeout=60))
    await asyncio.sleep(0.5)
    task.cancel()
    start = time.monotonic()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert time.monotonic() - start < 10
    calls = log.read_text().splitlines()
    assert calls[0].startswith("run --rm") and calls[1] == "rm -f"


def test_close_removes_the_sandbox_containers(tmp_path):
    log = tmp_path / "calls"
    runtime = fake_runtime(tmp_path, f'echo "$*" >> {log}\nif [ "$1" = ps ]; then echo c1; echo c2; fi\n')
    work = tmp_path / "work"
    work.mkdir()
    box = DockerSandbox(runtime=runtime, workdir=work)
    box.close()
    assert log.read_text().splitlines() == [f"ps -aq --filter=label=wheeling.sandbox={box.id}", "rm -f c1 c2"]
    assert not work.exists()


# --------------------------------------------------------------------------- #
# Leftovers of runs that died
# --------------------------------------------------------------------------- #
@pytest.fixture
def temp(tmp_path, monkeypatch):
    folder = tmp_path / "tmp"
    folder.mkdir()
    monkeypatch.setattr(sb.tempfile, "gettempdir", lambda: str(folder))
    return folder


def sandbox_folder(temp: Path, name: str, owner: str | None, age: float = 0) -> Path:
    f = temp / name
    f.mkdir()
    (f / "file").write_text("x")
    if owner is not None:
        (f / sb.OWNER_FILE).write_text(owner)
    if age:
        os.utime(f, (time.time() - age, time.time() - age))
    return f


def test_cleanup_removes_only_what_dead_runs_left(tmp_path, temp):
    dead = dead_pid()
    log = tmp_path / "calls"
    listing = "\\n".join([f"c-dead {HOST} {dead}", f"c-mine {HOST} {os.getpid()}", "c-other other-host 1",
                          "c-old"])
    runtime = fake_runtime(tmp_path, f'echo "$*" >> {log}\nif [ "$1" = ps ]; then printf "{listing}\\n"; fi\n')
    gone = [sandbox_folder(temp, "wheeling-dead", f"{HOST} {dead}"),
            sandbox_folder(temp, "wheeling-ancient", None, age=3 * 24 * 3600)]
    kept = [sandbox_folder(temp, "wheeling-mine", f"{HOST} {os.getpid()}"),
            sandbox_folder(temp, "wheeling-elsewhere", f"other-host {dead}"),
            sandbox_folder(temp, "wheeling-fresh", None),
            sandbox_folder(temp, "unrelated", f"{HOST} {dead}")]
    done = sb.cleanup_stale(runtime)
    assert (done.containers, done.folders) == (1, 2) and done
    assert log.read_text().splitlines()[-1] == "rm -f c-dead"
    assert not any(f.exists() for f in gone) and all(f.exists() for f in kept)


def test_cleanup_everything(tmp_path, temp):
    log = tmp_path / "calls"
    runtime = fake_runtime(tmp_path, f'echo "$*" >> {log}\nif [ "$1" = ps ]; then printf "a {HOST} 1\\nb\\n"; fi\n')
    sandbox_folder(temp, "wheeling-mine", f"{HOST} {os.getpid()}")
    done = sb.cleanup_stale(runtime, everything=True)
    assert (done.containers, done.folders) == (2, 1)
    assert log.read_text().splitlines()[-1] == "rm -f a b"


def test_cleanup_without_a_runtime(temp):
    sandbox_folder(temp, "wheeling-x", f"{HOST} {dead_pid()}")
    assert sb.cleanup_stale("no-such-container-runtime") == sb.Cleanup(containers=0, folders=1)
    assert not sb.cleanup_stale("no-such-container-runtime")


def test_cli_cleanup(tmp_path, temp, monkeypatch):
    runtime = fake_runtime(tmp_path, 'if [ "$1" = ps ]; then echo "x"; fi\n')
    monkeypatch.setenv("WHEELING_CONTAINER", runtime)
    r = CliRunner().invoke(cli.app, ["cleanup"])
    assert r.exit_code == 0 and "Nothing left behind" in r.output
    r = CliRunner().invoke(cli.app, ["cleanup", "--all"])
    assert r.exit_code == 0 and "Removed 1 container(s) and 0 sandbox folder(s)" in r.output


# --------------------------------------------------------------------------- #
# Limits from the policy file
# --------------------------------------------------------------------------- #
def test_integration_limits_in_the_policy_file():
    policy = policy_from_dict({"integration": {"install_seconds": 600, "memory": "4g", "fallbacks": 1}})
    limits = Limits.from_settings(policy.settings.get("integration"))
    assert (limits.install_seconds, limits.memory, limits.fallbacks, limits.pids) == (600, "4g", 1, 256)
    assert "install limit 600 s" in policy.summary()
    assert Limits.from_settings(None) == Limits()


@pytest.mark.parametrize(("table", "message"), [
    ({"install_seconds": 0}, "install_seconds: Input should be greater than or equal to 10"),
    ({"memory": "lots"}, "memory: String should match pattern"),
    ({"pid": 5}, "unknown setting. Did you mean 'pids'?"),
])
def test_bad_integration_limits(table, message):
    with pytest.raises(PolicyError, match=message):
        policy_from_dict({"integration": table})


# --------------------------------------------------------------------------- #
# Clear errors
# --------------------------------------------------------------------------- #
async def test_permission_denied_on_the_socket(tmp_path):
    runtime = fake_runtime(tmp_path, 'echo "permission denied while trying to connect to the Docker daemon socket"; '
                                     "exit 1\n")
    with pytest.raises(SandboxUnavailable, match="usermod -aG docker"):
        await DockerSandbox.check(runtime)


@pytest.mark.parametrize("command", [["integrate"], ["init", "--no-integrate", "--no-notices"],
                                     ["alternative", "--no-policy"]])
def test_plan_file_problems_are_explained(tmp_path, command):
    args = [command[0], str(tmp_path / "missing.json")] + (["out"] if command[0] == "init" else []) + \
           (["pdf"] if command[0] == "alternative" else []) + command[1:]
    r = CliRunner().invoke(cli.app, args)
    assert r.exit_code == 1 and "not found" in r.output and "Traceback" not in r.output
    bad = tmp_path / "bad.json"
    bad.write_text('{"idea": "x"}')
    args[1] = str(bad)
    r = CliRunner().invoke(cli.app, args)
    assert r.exit_code == 1 and "isn't a wheeling plan" in r.output


# --------------------------------------------------------------------------- #
# Docker Desktop's commands, when they aren't on the PATH
# --------------------------------------------------------------------------- #
async def test_a_runtime_outside_the_path_is_found_with_its_helpers(tmp_path, monkeypatch):
    bin_ = tmp_path / "home" / ".docker" / "bin"
    bin_.mkdir(parents=True)
    fake_runtime(bin_, "exit 0\n", name="docker-helper-x")
    fake_runtime(bin_, "docker-helper-x\n", name="docker-x")     # fails unless its helper is on the PATH
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert await DockerSandbox.check("docker-x") == "docker-x"
    assert os.environ["PATH"] == f"/usr/bin:/bin:{bin_}"         # last: never shadows other commands
    await DockerSandbox.check("docker-x")
    assert os.environ["PATH"].count(str(bin_)) == 1


async def test_the_path_comes_first_and_a_missing_runtime_changes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(sb, "RUNTIME_FOLDERS", (str(tmp_path / "other"),))
    fake_runtime(tmp_path, "exit 0\n", name="docker-x")
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    before = os.environ["PATH"]
    assert await DockerSandbox.check("docker-x") == "docker-x"
    with pytest.raises(SandboxUnavailable, match="isn't installed"):
        await DockerSandbox.check("no-such-runtime-x")
    assert os.environ["PATH"] == before
