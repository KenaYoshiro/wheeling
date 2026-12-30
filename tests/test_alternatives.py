"""find_alternative (task 4.7), its CLI and the MCP tools around integration. No network: the
verifier and the search providers are fakes, and so is the sandbox."""

import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from wheeling import alternatives, cli, mcp_server
from wheeling.alternatives import NoSuchComponent, find_alternative
from wheeling.integrate import GivenTests, Limits, RunResult
from wheeling.models import (
    BuildPlan,
    Candidate,
    Component,
    ComponentPlan,
    Integration,
    IntegrationAttempt,
    Source,
    utcnow,
)
from wheeling.models import ReuseMode as M
from wheeling.reuse import evaluate_candidate

PY_TEST = "import x\n\n\ndef test_smoke():\n    assert x\n"


def ev(name, mode=M.DEPEND, lic="MIT", verified=False):
    c = Candidate(source=Source.PYPI, name=name, url=f"https://pypi.org/project/{name}/", license_raw=lic,
                  monthly_downloads=5_000_000, is_package=True, latest_version="1.0", last_activity=utcnow())
    e = evaluate_candidate(c, "python", "MIT")
    e.reuse_mode = mode
    if verified:
        e.advisories = []
    return e


def plan_with(pick, *alts, integration=None):
    cp = ComponentPlan(component=Component(id="pdf", name="PDF", description="Render PDFs", keywords=["pdf"]),
                       pick=pick, alternatives=list(alts), status="reuse" if pick else "write",
                       integration=integration)
    return BuildPlan(idea="x", stack="python", target_license="MIT", components=[cp])


@pytest.fixture
def verify(monkeypatch):
    """Verification marks a candidate checked; names in `bad` come back unusable."""
    seen, bad = [], set()

    async def fake(e, stack, target, client, policy=None):
        seen.append(e.candidate.name)
        mode = M.DO_NOT_USE if e.candidate.name in bad else e.reuse_mode
        return e.model_copy(update={"advisories": [], "reuse_mode": mode})

    monkeypatch.setattr(alternatives, "verify_candidate", fake)
    return seen, bad


class FakeProvider:
    name = "fake"

    def __init__(self, *names):
        self.names, self.calls = names, 0

    async def search(self, component, stack, limit=5):
        self.calls += 1
        return [Candidate(source=Source.PYPI, name=n, url=f"https://pypi.org/project/{n}/", license_raw="MIT",
                          monthly_downloads=9_000_000 - i, is_package=True, latest_version="2.0",
                          last_activity=utcnow()) for i, n in enumerate(self.names)][:limit]


# --------------------------------------------------------------------------- #
# find_alternative
# --------------------------------------------------------------------------- #
async def test_next_alternative_is_verified_and_becomes_the_pick(verify):
    seen, _ = verify
    attempt = IntegrationAttempt(candidate="pypi:old", version="1.0", step="import", ok=True)
    plan = plan_with(ev("old"), ev("next"), ev("later"), integration=Integration(status="passed", attempts=[attempt]))
    chosen = await find_alternative(plan, "pdf", None, reason="its API can't draw tables", search=False)
    cp = plan.components[0]
    assert chosen.candidate.name == "next" and cp.pick is chosen and cp.status == "reuse"
    assert seen == ["next"]
    assert [a.candidate.name for a in cp.alternatives] == ["old", "later"]
    assert cp.integration.status == "pending" and cp.integration.attempts == [attempt]
    assert cp.integration.note == "old set aside (its API can't draw tables); next not checked in the sandbox yet."
    assert any(o.startswith("next:") for o in plan.obligations)


async def test_failed_excluded_and_unusable_candidates_are_skipped(verify):
    seen, bad = verify
    bad.add("vulnerable")
    failed = IntegrationAttempt(candidate="pypi:broken", step="install", ok=False, reason="no")
    plan = plan_with(None, ev("old"), ev("broken"), ev("ref", M.REFERENCE), ev("Nope"), ev("vulnerable"),
                     ev("checked", verified=True), integration=Integration(status="failed", attempts=[failed]))
    chosen = await find_alternative(plan, "pdf", None, exclude=["nope", "old"], search=False)
    assert chosen.candidate.name == "checked" and seen == ["vulnerable"]
    assert plan.components[0].status == "reuse"


async def test_nothing_left_means_write(verify):
    plan = plan_with(ev("old"))
    assert await find_alternative(plan, "pdf", None, reason="too slow", search=False) is None
    cp = plan.components[0]
    assert cp.pick is None and cp.status == "write" and cp.integration.status == "failed"
    assert cp.integration.note == "old set aside (too slow); no other suitable candidate was found. Write this part."
    assert [a.candidate.name for a in cp.alternatives] == ["old"] and plan.obligations == []


async def test_searches_again_when_the_alternatives_run_out(verify):
    provider = FakeProvider("old", "fresh", "fresher")
    plan = plan_with(ev("old"), ev("tried"),
                     integration=Integration(status="failed", attempts=[
                         IntegrationAttempt(candidate="pypi:tried", step="import", ok=False)]))
    chosen = await find_alternative(plan, "pdf", None, providers=[provider])
    assert provider.calls == 1 and chosen.candidate.name == "fresh"
    assert [a.candidate.name for a in plan.components[0].alternatives] == ["old", "tried", "fresher"]


async def test_unknown_component(verify):
    with pytest.raises(NoSuchComponent, match="No component 'nope' in the plan. Its components: pdf"):
        await find_alternative(plan_with(ev("old")), "nope", None)


# --------------------------------------------------------------------------- #
# Given smoke tests (the agent writes them)
# --------------------------------------------------------------------------- #
async def test_given_tests():
    w = GivenTests({"PyJWT": f"```python\n{PY_TEST}```", "bad": "not code"})
    assert await w.write("pypi", "pyjwt", "1") == (PY_TEST, None)
    retry = await w.write("pypi", "pyjwt", "1", previous=PY_TEST, output="boom")
    assert retry == (None, "Given tests aren't rewritten.")
    assert await w.write("pypi", "rq", "1") == (None, "no smoke test was given for rq.")
    assert await w.write("pypi", "bad", "1") == (None, "the smoke test given for bad isn't a usable test file.")


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def test_cli_alternative(tmp_path, verify):
    f = tmp_path / "plan.json"
    f.write_text(plan_with(ev("old"), ev("next")).model_dump_json())
    r = CliRunner().invoke(cli.app, ["alternative", str(f), "pdf", "--reason", "no tables", "--no-search",
                                     "--no-policy"])
    assert r.exit_code == 0, r.output
    assert "pdf: next (depend, MIT) instead of old · wrote" in r.output
    saved = BuildPlan.model_validate_json(f.read_text())
    assert saved.components[0].pick.candidate.name == "next" and saved.components[0].integration.status == "pending"
    r = CliRunner().invoke(cli.app, ["alternative", str(f), "pdf", "--no-search", "--no-policy", "-x", "old"])
    assert r.exit_code == 1 and "now marked 'write'" in r.output
    r = CliRunner().invoke(cli.app, ["alternative", str(f), "nope", "--no-policy"])
    assert r.exit_code == 1 and "No component 'nope'" in r.output


# --------------------------------------------------------------------------- #
# MCP tools
# --------------------------------------------------------------------------- #
def saved_plan(out: str) -> BuildPlan:
    """The plan in the file a tool's answer names."""
    return BuildPlan.model_validate_json(Path(re.search(r"Plan saved in `(.+?)`", out)[1]).read_text())


async def test_mcp_find_alternative(verify, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = await mcp_server.find_alternative(plan_with(ev("old"), ev("next")).model_dump_json(), "pdf",
                                            reason="wrong API")
    assert "`pdf`: next 1.0 (depend, MIT): ⏳ pending" in out and "Other candidates: old" in out
    cp = saved_plan(out).components[0]
    assert cp.pick.candidate.name == "next" and "wrong API" in cp.integration.note


class FakeBox:
    """Every install and import passes; smoke tests pass when they mention 'assert x'."""

    def __init__(self, tmp_path):
        self.workdir, self.limits, self.closed, self.commands = tmp_path / "box", Limits(), False, []
        self.workdir.mkdir()

    def host(self, path):
        return self.workdir / path.removeprefix("/work/")

    async def run(self, image, command, *, network, timeout):
        self.commands.append(command)
        spec = json.loads(self.host(command[-3] if "smoke" in command[1] else command[-2 - (not network)])
                          .read_text())
        out = self.host(command[-2] if not network else command[-1])
        if "smoke" in command[1]:
            out.write_text(json.dumps({n: {"ok": True} for n in spec["tests"]}))
        elif network:
            out.write_text(json.dumps({n: {"ok": True, "seconds": 1} for n, _ in spec["packages"]}))
        else:
            out.write_text(json.dumps({n: {"ok": True} for n in spec["packages"]}))
        return RunResult(0, "", 1.0)

    def close(self):
        self.closed = True


async def test_mcp_integrate_plan_with_agent_smoke_tests(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    box = FakeBox(tmp_path)

    async def check(cls=None):
        return "docker"
    monkeypatch.setattr(mcp_server.DockerSandbox, "check", staticmethod(check))
    monkeypatch.setattr(mcp_server, "DockerSandbox", type("D", (), {"check": staticmethod(check),
                                                                    "__new__": lambda cls, runtime, limits=None: box}))
    monkeypatch.setattr(mcp_server, "cleanup_stale", lambda runtime: None)
    plan = plan_with(ev("x"))
    out = await mcp_server.integrate_plan(plan.model_dump_json(), smoke_tests={"x": PY_TEST})
    assert "`pdf`: x 1.0 (depend, MIT): ✅ passed (smoke test" in out and PY_TEST not in out
    i = saved_plan(out).components[0].integration
    assert i.status == "passed" and i.attempts[-1].step == "call" and i.attempts[-1].smoke_test == PY_TEST
    assert box.closed and any("smoke" in c[1] for c in box.commands)


async def test_mcp_parallel_swaps_on_one_plan_file_are_both_kept(verify, tmp_path, monkeypatch):
    import asyncio
    monkeypatch.chdir(tmp_path)
    plan = plan_with(ev("old"), ev("next"))
    other = plan_with(ev("old2"), ev("next2")).components[0]
    other.component = Component(id="mail", name="Mail", description="d")
    plan.components.append(other)
    file = tmp_path / "wheeling-plan.json"
    file.write_text(plan.model_dump_json())
    real = mcp_server.swap_pick

    async def slow(*args, **kwargs):
        await asyncio.sleep(0.02)       # both calls have read the file by now, unless they take turns
        return await real(*args, **kwargs)
    monkeypatch.setattr(mcp_server, "swap_pick", slow)
    outs = await asyncio.gather(*(mcp_server.find_alternative(str(file), c) for c in ("pdf", "mail")))
    assert all(f"`{file.resolve()}`" in out for out in outs)       # updated in place
    picks = [c.pick.candidate.name for c in BuildPlan.model_validate_json(file.read_text()).components]
    assert picks == ["next", "next2"]


async def test_mcp_smoke_tests_that_passed_are_run_again(tmp_path, monkeypatch):
    """A second integrate_plan with only the new pick's test used to drop the other picks' results."""
    monkeypatch.chdir(tmp_path)
    file = tmp_path / "plan.json"
    old = IntegrationAttempt(candidate="pypi:X", step="call", ok=True, smoke_test=PY_TEST)
    file.write_text(plan_with(ev("X"), integration=Integration(status="passed", attempts=[old])).model_dump_json())

    async def check():
        return "docker"
    monkeypatch.setattr(mcp_server, "cleanup_stale", lambda runtime: None)
    for n, tests in enumerate([None, {"other": PY_TEST}, {"x": PY_TEST + "# new\n"}]):
        (tmp_path / str(n)).mkdir()
        box = FakeBox(tmp_path / str(n))
        monkeypatch.setattr(mcp_server, "DockerSandbox", type("D", (), {
            "check": staticmethod(check), "__new__": lambda cls, runtime, limits=None, box=box: box}))
        out = await mcp_server.integrate_plan(str(file), smoke_tests=tests)
        last = saved_plan(out).components[0].integration.attempts[-1]
        assert last.step == "call" and last.smoke_test.strip() == (tests or {}).get("x", PY_TEST).strip()


async def test_integration_after_a_swap_keeps_the_history(tmp_path, verify):
    from wheeling.integrate import integrate_plan
    failed = IntegrationAttempt(candidate="pypi:old", step="import", ok=False, reason="ImportError")
    plan = plan_with(None, ev("old"), ev("next"), integration=Integration(status="failed", attempts=[failed]))
    await find_alternative(plan, "pdf", None, search=False)
    plan = await integrate_plan(plan, FakeBox(tmp_path))
    i = plan.components[0].integration
    assert i.status == "passed" and [a.candidate for a in i.attempts] == ["pypi:old", "pypi:next"]
    assert plan.components[0].pick.candidate.name == "next"
