"""The sandbox with real containers (tasks 4.2 and 4.3). Needs Docker or Podman: `pytest -m docker`.
CI runs these in their own job; elsewhere they're deselected by default.

Uses the network (base images, PyPI, npm)."""

import subprocess
import time

import pytest

from wheeling.integrate import DockerSandbox, SmokeWriter, integrate_plan
from wheeling.integrate.checks import NODE, PYTHON
from wheeling.models import BuildPlan, Candidate, Component, ComponentPlan, Source
from wheeling.reuse import evaluate_candidate

pytestmark = pytest.mark.docker

# The invoicing benchmark idea's picks (benchmark/ideas.yaml), at the versions planned on 2026-12-08
INVOICING = [("fastapi", "0.165.2"), ("PyJWT", "2.15.1"), ("reportlab", "5.1.3"), ("fastapi-mail", "1.6.8"),
             ("rq", "3.0.1"), ("stripe", "17.1.0")]


@pytest.fixture
async def box():
    runtime = await DockerSandbox.check()
    sandbox = DockerSandbox(runtime=runtime)
    await sandbox.ensure_image(PYTHON.image)
    yield sandbox
    sandbox.close()


def leftovers(runtime: str) -> list[str]:
    out = subprocess.run([runtime, "ps", "-aq", "--filter", "label=wheeling"], capture_output=True, text=True)
    return out.stdout.split()


def evaluation(name, version, stack, source):
    c = Candidate(source=source, name=name, url=f"https://example.org/{name}", license_raw="MIT",
                  monthly_downloads=10_000_000, is_package=True, latest_version=version)
    return evaluate_candidate(c, stack, "MIT")


def plan_of(picks, stack, source, alternatives=None):
    comps = []
    for i, (name, version) in enumerate(picks):
        alts = [evaluation(n, v, stack, source) for n, v in (alternatives or {}).get(name, [])]
        comps.append(ComponentPlan(component=Component(id=f"c{i}", name=name, description="d"),
                                   pick=evaluation(name, version, stack, source), alternatives=alts,
                                   status="reuse"))
    return BuildPlan(idea="x", stack=stack, target_license="MIT", components=comps)


async def sh(box, script, network=False, timeout=60):
    return await box.run(PYTHON.image, ["sh", "-c", script], network=network, timeout=timeout)


# --------------------------------------------------------------------------- #
# Isolation
# --------------------------------------------------------------------------- #
async def test_no_network_when_not_installing(box):
    probe = "import socket; socket.create_connection(('pypi.org', 443), 5)"
    assert not (await box.run(PYTHON.image, ["python3", "-c", probe], network=False, timeout=60)).ok
    assert (await box.run(PYTHON.image, ["python3", "-c", probe], network=True, timeout=60)).ok


async def test_no_host_secrets_not_root_read_only(box, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "tok-9f3a1c")
    r = await sh(box, "env; echo uid=$(id -u); touch /usr/x 2>/dev/null && echo root-writable; "
                      "touch /work/ok && echo work-writable")
    assert r.ok, r.output
    assert "9f3a1c" not in r.output and "HOME=/tmp" in r.output
    assert "uid=0" not in r.output and "root-writable" not in r.output and "work-writable" in r.output
    assert (box.workdir / "ok").exists()


async def test_timeout_leaves_nothing_behind(box):
    start = time.monotonic()
    r = await sh(box, "sleep 120", timeout=3)
    assert r.timed_out and time.monotonic() - start < 30
    assert leftovers(box.runtime) == []


async def test_process_limit(box):
    r = await sh(box, "for i in $(seq 400); do sleep 5 & done; wait", timeout=60)
    assert not r.ok   # fork fails past --pids-limit


# --------------------------------------------------------------------------- #
# Install and import
# --------------------------------------------------------------------------- #
async def test_invoicing_picks_install_and_import_in_under_two_minutes(box):
    start = time.monotonic()
    plan = await integrate_plan(plan_of(INVOICING, "python", Source.PYPI), box)
    took = time.monotonic() - start
    results = {cp.pick.candidate.name: cp.integration for cp in plan.components}
    assert all(i.status == "passed" for i in results.values()), {n: i.attempts for n, i in results.items()}
    assert took < 120, f"took {took:.0f} s"
    assert leftovers(box.runtime) == []


async def test_a_broken_pick_fails_alone(box):
    plan = await integrate_plan(plan_of([("PyJWT", "2.15.1"), ("wheeling-no-such-package-x7", "1.0")],
                                        "python", Source.PYPI), box)
    good, bad = (cp.integration for cp in plan.components)
    assert good.status == "passed"
    assert bad.status == "failed" and bad.attempts[0].step == "install" and bad.attempts[0].reason


async def test_a_broken_pick_is_replaced(box):
    """Task 4.4's done-when: a pick that doesn't exist is replaced by its alternative."""
    plan = await integrate_plan(plan_of([("wheeling-no-such-package-x7", "1.0"), ("rq", "3.0.1")], "python",
                                        Source.PYPI, {"wheeling-no-such-package-x7": [("PyJWT", "2.15.1")]}), box)
    replaced, rq = plan.components
    assert replaced.pick.candidate.name == "PyJWT" and replaced.integration.status == "passed", replaced.integration
    assert [a.step for a in replaced.integration.attempts] == ["install", "import"]
    assert rq.integration.status == "passed"
    assert leftovers(box.runtime) == []


async def test_node_picks(box):
    await box.ensure_image(NODE.image)
    plan = await integrate_plan(plan_of([("marked", None), ("zod", None), ("wheeling-no-such-package-x7", None)],
                                        "typescript", Source.NPM), box)
    marked, zod, missing = (cp.integration for cp in plan.components)
    assert marked.status == "passed" and zod.status == "passed", (marked, zod)
    assert missing.status == "failed" and missing.attempts[0].step == "install"
    assert (box.workdir / "node_modules" / "marked").is_dir()


# --------------------------------------------------------------------------- #
# Smoke (call) tests, with canned tests standing in for the LLM's
# --------------------------------------------------------------------------- #
PYJWT_TEST = """import jwt


def test_smoke():
    token = jwt.encode({"sub": "42"}, "secret", algorithm="HS256")
    assert jwt.decode(token, "secret", algorithms=["HS256"]) == {"sub": "42"}
"""
PHONES_HOME = """import socket


def test_smoke():
    socket.create_connection(("pypi.org", 443), 5)
"""
ZOD_TEST = """import test from 'node:test';
import assert from 'node:assert/strict';
import { z } from 'zod';

test('smoke', () => {
  assert.equal(z.string().parse('hi'), 'hi');
  assert.equal(z.number().safeParse('x').success, false);
});
"""


class Canned:
    """Answers with the test written for the package the prompt names, the same one every time."""

    def __init__(self, tests):
        self.tests = tests

    def complete(self, prompt):
        name = next(n for n in self.tests if f"package `{n}`" in prompt)
        return f"```\n{self.tests[name]}```"


def canned_writer(tests, source):
    w = SmokeWriter(Canned(tests), client=None)
    for name in tests:
        w._readmes[(source, name)] = f"# {name}"
    return w


async def test_smoke_tests_run_offline(box):
    w = canned_writer({"PyJWT": PYJWT_TEST, "requests": PHONES_HOME}, "pypi")
    plan = await integrate_plan(plan_of([("PyJWT", "2.15.1"), ("requests", None)], "python", Source.PYPI), box, w)
    jwt_, requests = (cp.integration for cp in plan.components)
    assert jwt_.status == "passed" and jwt_.attempts[0].step == "call", jwt_
    assert requests.status == "failed" and requests.attempts[0].step == "call"   # network is off
    assert requests.attempts[0].reason, requests
    assert leftovers(box.runtime) == []


async def test_node_smoke_test(box):
    await box.ensure_image(NODE.image)
    w = canned_writer({"zod": ZOD_TEST}, "npm")
    plan = await integrate_plan(plan_of([("zod", None)], "typescript", Source.NPM), box, w)
    zod = plan.components[0].integration
    assert zod.status == "passed" and zod.attempts[0].step == "call", zod


# --------------------------------------------------------------------------- #
# The skeleton (task 4.5): it installs, and its smoke tests pass
# --------------------------------------------------------------------------- #
def write_skeleton(box, plan, name="app"):
    from wheeling.skeleton import skeleton_files
    for rel, text in skeleton_files(plan, name).items():
        path = box.workdir / name / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


async def test_python_skeleton_installs_and_its_smoke_tests_pass(box):
    w = canned_writer({"PyJWT": PYJWT_TEST}, "pypi")
    plan = await integrate_plan(plan_of([("PyJWT", "2.15.1"), ("rq", "3.0.1")], "python", Source.PYPI), box, w)
    write_skeleton(box, plan)
    assert (box.workdir / "app/tests/smoke/test_smoke_pyjwt.py").exists()
    install = await sh(box, "uv venv /work/app/.venv --python python3 && "
                            "uv pip install --python /work/app/.venv/bin/python -e '/work/app[test]'",
                       network=True, timeout=300)
    assert install.ok, install.output
    test = await sh(box, "cd /work/app && .venv/bin/python -c 'import app.c0, jwt, rq' && "
                         ".venv/bin/python -m pytest -q -p no:cacheprovider tests/smoke", timeout=120)
    assert test.ok and "1 passed" in test.output, test.output


async def test_node_skeleton_installs_and_its_smoke_tests_pass(box):
    await box.ensure_image(NODE.image)
    w = canned_writer({"zod": ZOD_TEST}, "npm")
    plan = await integrate_plan(plan_of([("zod", None)], "javascript", Source.NPM), box, w)
    write_skeleton(box, plan)
    install = await box.run(NODE.image, ["sh", "-c", "cd /work/app && npm install --ignore-scripts --no-audit "
                                                     "--no-fund"], network=True, timeout=300)
    assert install.ok, install.output
    test = await box.run(NODE.image, ["sh", "-c", "cd /work/app && npm run test:smoke"], network=False, timeout=120)
    assert test.ok and "pass 1" in test.output, test.output


# --------------------------------------------------------------------------- #
# MCP (task 4.7): the agent's own smoke tests, with a broken pick replaced
# --------------------------------------------------------------------------- #
async def test_mcp_integrate_plan(box, tmp_path, monkeypatch):
    from wheeling import mcp_server
    monkeypatch.chdir(tmp_path)
    plan = plan_of([("wheeling-no-such-package-x7", "1.0")], "python", Source.PYPI,
                   {"wheeling-no-such-package-x7": [("PyJWT", "2.15.1")]})
    file = tmp_path / "plan.json"
    file.write_text(plan.model_dump_json())
    out = await mcp_server.integrate_plan(str(file), smoke_tests={"PyJWT": PYJWT_TEST})
    assert "PyJWT 2.15.1" in out and "wheeling-no-such-package-x7 1.0 failed at install" in out, out
    cp = BuildPlan.model_validate_json(file.read_text()).components[0]
    assert cp.pick.candidate.name == "PyJWT" and cp.integration.status == "passed", cp.integration
    assert [a.step for a in cp.integration.attempts] == ["install", "call"]
    assert leftovers(box.runtime) == []


# --------------------------------------------------------------------------- #
# Hardening (task 4.8)
# --------------------------------------------------------------------------- #
async def test_cancelling_leaves_nothing_behind(box):
    import asyncio
    task = asyncio.create_task(sh(box, "sleep 120", timeout=300))
    await asyncio.sleep(3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert leftovers(box.runtime) == []


async def test_stale_containers_of_dead_runs_are_removed(box):
    import socket
    import sys

    from wheeling.integrate import cleanup_stale
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    subprocess.run([box.runtime, "run", "-d", "--label=wheeling=1", f"--label=wheeling.host={socket.gethostname()}",
                    f"--label=wheeling.pid={p.pid}", PYTHON.image, "sleep", "300"], check=True, capture_output=True)
    assert len(leftovers(box.runtime)) == 1
    assert cleanup_stale(box.runtime).containers == 1
    assert leftovers(box.runtime) == []
