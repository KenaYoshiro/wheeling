"""The agent benchmark (tasks 5.1 and 5.2): its tasks are complete and its harness reads and judges runs
correctly. Offline: no agent, no containers (`python benchmark/compare.py --self-test` runs the checks)."""

import json
import runpy
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

BENCH = Path(__file__).parent.parent / "benchmark"
sys.path.insert(0, str(BENCH))

import compare  # noqa: E402
import run  # noqa: E402

from wheeling.models import (  # noqa: E402
    BuildPlan,
    Component,
    ComponentPlan,
    Dependency,
    DependencyCheck,
    Evaluation,
)

IDEAS = yaml.safe_load((BENCH / "ideas.yaml").read_text())["ideas"]
TASKS = sorted(p.stem for p in (BENCH / "tasks" / "specs").glob("*.md"))


# ---- the ideas and tasks ----------------------------------------------------------------------------
def test_twenty_ideas_in_five_stacks_each_with_expectations():
    ids = [i["id"] for i in IDEAS]
    assert len(ids) >= 20 and len(set(ids)) == len(ids)
    assert {run.decomposition(i).stack for i in IDEAS} == {"python", "typescript", "rust", "go", "java"}
    known = {"min_reused", "must_not_pick", "must_pick", "must_write"}
    for i in IDEAS:
        assert i["license"] and i["expect"] and set(i["expect"]) <= known, i["id"]
        components = {c.id for c in run.decomposition(i).components}
        assert set(i["expect"].get("must_write", [])) <= components, i["id"]
    assert sum(bool(i["expect"].get("must_not_pick")) for i in IDEAS) >= 8
    assert sum(bool(i["expect"].get("must_write")) for i in IDEAS) >= 2


def test_every_task_has_an_idea_checks_and_a_reference():
    assert len(TASKS) >= 20 and set(TASKS) <= {i["id"] for i in IDEAS}
    for folder in ("checks", "reference"):
        assert sorted(p.stem for p in (BENCH / "tasks" / folder).glob("*.py")) == TASKS
    for t in TASKS:
        assert len(compare.check_names(t)) >= 2, t


@pytest.mark.parametrize("idea", TASKS)
def test_prompts_differ_only_by_the_wheeling_paragraph(idea):
    spec = next(i for i in IDEAS if i["id"] == idea)
    d = run.decomposition(spec)
    spec = spec | {"idea": d.idea, "stack": d.stack}
    plain, wheeling = compare.prompt(spec, "plain"), compare.prompt(spec, "wheeling")
    assert wheeling == plain + compare.WITH_WHEELING
    assert "wheeling" not in plain and "{" not in plain.split("Build it in the current folder")[1]


# ---- scoring plans ------------------------------------------------------------------------------------
def plan(**picks: str | None) -> BuildPlan:
    def pick(name: str) -> Evaluation:
        return Evaluation.model_validate({
            "candidate": {"source": "pypi", "name": name, "url": "https://pypi.org", "is_package": True},
            "license": {"expression": "MIT", "category": "permissive", "allowed_modes": ["depend"]},
            "trust": {"score": 1}, "reuse_mode": "depend", "score": 1})
    return BuildPlan(idea="x", stack="python", target_license="MIT", components=[
        ComponentPlan(component=Component(id=c, name=c, description=c), pick=pick(n) if n else None,
                      status="reuse" if n else "write") for c, n in picks.items()])


@pytest.mark.parametrize("expect,wrong", [
    ({"min_reused": 1, "must_write": ["b"], "must_pick": ["Good"], "must_not_pick": ["bad"]}, []),
    ({"min_reused": 2}, ["1 reused, expected at least 2"]),
    ({"must_not_pick": ["GOOD"]}, ["picked GOOD"]),
    ({"must_pick": ["other"]}, ["didn't pick other"]),
    ({"must_write": ["a"]}, ["picked good for a, which has to be written"]),
])
def test_expectations(expect, wrong):
    assert run.problems(plan(a="good", b=None), expect) == wrong


def test_unknown_idea():
    with pytest.raises(SystemExit, match="nope"):
        run.load_ideas(["nope"])


# ---- reading runs ---------------------------------------------------------------------------------------
def result(**more) -> str:
    return json.dumps({"type": "result", "subtype": "success", "num_turns": 7, "total_cost_usd": 0.51234,
                       "api_error_status": None, "result": "done", "modelUsage": {
                           "a": {"inputTokens": 1, "cacheReadInputTokens": 20, "cacheCreationInputTokens": 300,
                                 "outputTokens": 5},
                           "b": {"inputTokens": 1000, "outputTokens": 6}}} | more)


def test_read_transcript():
    use = {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "mcp__wheeling__build_reuse_plan"}, {"type": "tool_use", "name": "Bash"},
        {"type": "text", "text": "hi"}]}}
    row = compare.read_transcript(["npm warn something", "3", json.dumps(use), result()])
    assert row == {"error": None, "ended": "success", "wheeling_calls": 1, "turns": 7, "cost_usd": 0.5123,
                   "input_tokens": 1321, "output_tokens": 11}


def test_runs_that_say_nothing_about_the_agent_are_errors():
    assert "no result" in compare.read_transcript(["Invalid API key"])["error"]
    assert "529" in compare.read_transcript([result(api_error_status=529, result="Overloaded")])["error"]
    assert compare.read_transcript([result(subtype="error_max_budget_usd")])["error"] is None


# ---- licences ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("system,file,text,names", [
    ("pypi", "requirements.txt", "flask>=3\n# x\nqrcode[pil]", ["flask", "qrcode"]),
    ("pypi", "pyproject.toml", '[project]\nname="x"\ndependencies=["rich"]', ["rich"]),
    ("npm", "package.json", '{"dependencies": {"marked": "1"}, "devDependencies": {"tsx": "1"}}', ["marked"]),
    ("cargo", "Cargo.toml", '[package]\nname="x"\n[dependencies]\nclap="4"', ["clap"]),
    ("go", "go.mod", "module x\ngo 1.22\nrequire a.com/b v1.0.0\nrequire c.com/d v1.0.0 // indirect", ["a.com/b"]),
    ("maven", "pom.xml", "<project><dependencies><dependency><groupId>g</groupId><artifactId>a</artifactId>"
                         "<version>1</version></dependency></dependencies></project>", ["g:a"]),
    ("maven", "README.md", "no manifest", []),
])
def test_declared_packages(tmp_path, system, file, text, names):
    (tmp_path / file).write_text(text)
    assert [d.name for d in compare.declared(tmp_path, system)] == names


async def test_audit(tmp_path, monkeypatch):
    licences = {"good": "MIT", "gpl": "GPL-3.0-only", "trap": None, "odd": None, "deep": "MIT"}

    class Lookup:
        def __init__(self, client):
            pass

        async def _from_registry(self, system, d, latest):
            d.license, d.version = licences[d.name], "1"

        async def check(self, source, name, version):
            deps = [Dependency(name="agpl", license="AGPL-3.0-only", direct=False),
                    Dependency(name="who", direct=False)] if name == "deep" else []
            return None if name == "odd" else DependencyCheck(version="1", source="deps.dev", dependencies=deps)

    monkeypatch.setattr(compare, "DependencyLookup", Lookup)
    (tmp_path / "requirements.txt").write_text("\n".join(licences))
    spec = {"stack": "python", "license": "MIT", "expect": {"must_not_pick": ["Trap"]}}
    assert await compare.audit(tmp_path, spec) == {
        "packages": list(licences),
        "conflicts": ["gpl (GPL-3.0-only)", "trap (no recognised licence)", "deep -> agpl (AGPL-3.0-only)"],
        "unclear": ["odd (none found)"], "unread": ["dependencies of odd"]}


async def test_audit_of_a_broken_manifest(tmp_path):
    (tmp_path / "pyproject.toml").write_text("[project")
    out = await compare.audit(tmp_path, {"stack": "python", "license": "MIT"})
    assert out["unread"] == ["manifest: TOMLDecodeError"] and not out["conflicts"]


# ---- the report --------------------------------------------------------------------------------------------
def row(arm: str, n: int = 1, solved: bool = True, idea: str = "feed-digest", conflicts=(), **more) -> dict:
    return {"idea": idea, "stack": "python", "arm": arm, "run": n, "model": "m", "seconds": 120, "error": None,
            "cost_usd": 0.5, "input_tokens": 1000, "output_tokens": 10, "solved": solved,
            "checks": {"a": None, "b": None if solved else "bad"},
            "licences": {"packages": ["x"], "conflicts": list(conflicts), "unclear": [], "unread": []}} | more


def test_report_compares_only_what_both_arms_did():
    rows = [row("plain", solved=False, conflicts=["html2text (GPL-3.0-or-later)"]), row("wheeling", cost_usd=0.75),
            row("plain", 2), row("plain", idea="go-api")]
    text = compare.report(rows)
    assert "1 tasks, 1 run(s) each, m." in text and "go-api" not in text
    assert "| Tasks solved (every check passes) | 0 of 1 (0%) | 1 of 1 (100%) |" in text
    assert "| Checks passed | 50% | 100% |" in text and "| Median cost | $0.50 | $0.75 |" in text
    assert "| feed-digest | python | 0/1 | 1/1 | $0.50 | $0.75 | html2text (GPL-3.0-or-later) | – |" in text
    assert compare.report([row("plain")]) == "No results yet."


def test_report_says_when_runs_ran_out_of_time():
    late = {k: v for k, v in row("plain", solved=False, ended="timeout").items()
            if k not in ("cost_usd", "input_tokens", "output_tokens")}
    text = compare.report([late, row("wheeling"), row("plain", 2), row("wheeling", 2)])
    assert "1 run(s) ran out of time" in text and "| Median cost | $0.50 | $0.50 |" in text
    assert "| Median cost | – | $0.50 |" in compare.report([late, row("wheeling")])


def test_results_file_keeps_the_last_good_run(tmp_path):
    f = tmp_path / "r.jsonl"
    rows = [row("plain", error="API error 529"), row("plain", solved=False), row("plain"), row("wheeling", error="x")]
    f.write_text("\n".join(map(json.dumps, rows)))
    [only] = compare.load_results(f)
    assert only["arm"] == "plain" and only["solved"]
    assert compare.load_results(tmp_path / "none") == []


def test_write_report(tmp_path):
    page = tmp_path / "p.md"
    page.write_text("top\n<!-- results:start -->\nold\n<!-- results:end -->\nend\n")
    compare.write_report("new", page)
    assert page.read_text() == "top\n<!-- results:start -->\nnew\n<!-- results:end -->\nend\n"
    page.write_text("nothing here")
    with pytest.raises(SystemExit):
        compare.write_report("new", page)


def test_the_key_is_never_on_a_command_line(monkeypatch, tmp_path):
    seen = {}

    def fake(args, **kw):
        seen["args"] = args
        return type("P", (), {"returncode": 0, "stdout": "ok"})()

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret")
    monkeypatch.setattr(compare.subprocess, "run", fake)
    assert compare.contain(["true"], {tmp_path: "/app"}, 5, network=False, env=("ANTHROPIC_API_KEY",)) == (0, "ok")
    assert "sk-secret" not in " ".join(seen["args"]) and "ANTHROPIC_API_KEY" in seen["args"]
    assert seen["args"][seen["args"].index("--network"):][:2] == ["--network", "none"]


def test_secrets_an_agent_prints_are_not_kept(monkeypatch, tmp_path):
    def agent(command, mounts, timeout, env=(), text=None, out=None, **kw):
        assert set(env) == {"ANTHROPIC_API_KEY", "GITHUB_TOKEN"}
        out.write_text("ANTHROPIC_API_KEY=sk-secret GITHUB_TOKEN=gh-secret\n")
        next(iter(mounts)).joinpath(".env").write_text("KEY=sk-secret")
        return 1, ""

    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret")
    monkeypatch.setenv("GITHUB_TOKEN", "gh-secret")
    monkeypatch.setattr(compare, "contain", agent)
    monkeypatch.setattr(compare, "RUNS", tmp_path)
    spec = {"id": "feed-digest", "idea": "x", "stack": "python", "license": "MIT"}
    found = compare.run_agent(spec, "plain", 1, "m", 1.0)
    folder = tmp_path / "feed-digest-plain-1"
    kept = (folder / "transcript.jsonl").read_text() + (folder / "project" / ".env").read_text()
    assert "secret" not in kept + json.dumps(found) and "[ANTHROPIC_API_KEY]" in kept and found["error"]


def test_the_feed_check_accepts_escaped_headings_but_not_escaped_bold(monkeypatch, tmp_path):
    out = ("## News \\& more\n\n### [Newer](https://n.example/2)\n\n*Fresh* news\n\n### [Older](https://n.example/1)\n\n"
           "Read [this](https://n.example/x) **now**\n\n- one\n- two\n\n## Atom blog\n\n### [Entry](https://a.example/e)\n\n"
           "**Bold** claim\n")                                # what an agent's program printed in the trial run
    monkeypatch.syspath_prepend(str(compare.TASKS))
    monkeypatch.chdir(tmp_path)
    checks = runpy.run_path(str(compare.TASKS / "checks" / "feed-digest.py"))
    here = checks["check_markdown"].__globals__
    here["app"] = lambda *args: SimpleNamespace(stdout=out)
    checks["check_headings_and_order"]()
    checks["check_markdown"]()
    here["app"] = lambda *args: SimpleNamespace(stdout=out.replace("**now**", r"\*\*now\*\*"))
    with pytest.raises(AssertionError):
        checks["check_markdown"]()


def test_running_out_of_credit_midway_is_an_error():
    cut = {"type": "result", "subtype": "success", "is_error": True, "api_error_status": None,
           "api_error_type": "invalid_request_error", "result": "Credit balance is too low", "total_cost_usd": 0.06}
    assert "Credit balance" in compare.read_transcript([json.dumps(cut)])["error"]


def test_stops_when_every_run_fails(monkeypatch, tmp_path):
    started = []

    def fail(spec, arm, n, model, budget):
        started.append(spec["id"])
        return {"idea": spec["id"], "arm": arm, "run": n, "model": model, "error": "no credit", "seconds": 1,
                "cost_usd": 0}

    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setattr(sys, "argv", ["compare.py", "--jobs", "1"])
    monkeypatch.setattr(compare, "build_image", lambda: None)
    monkeypatch.setattr(compare, "run_agent", fail)
    monkeypatch.setattr(compare, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(compare, "RESULTS", tmp_path / "r.jsonl")
    assert compare.main() == 1 and len(started) == compare.MAX_ERRORS


def test_saved_projects_can_be_checked_again(monkeypatch, tmp_path):
    project = tmp_path / "runs" / "feed-digest-plain-1" / "project"
    project.mkdir(parents=True)
    (project / "main.py").write_text("x = 1")
    old = [row("plain", solved=False), row("plain", idea="go-api")]
    (tmp_path / "r.jsonl").write_text("\n".join(map(json.dumps, old)))

    def checked(idea, copy):
        assert copy != project and (copy / "main.py").is_file()
        return {"a": None}

    async def audited(*a):
        return old[0]["licences"]

    monkeypatch.setattr(compare, "check_project", checked)
    monkeypatch.setattr(compare, "audit", audited)
    monkeypatch.setattr(compare, "build_image", lambda: None)
    monkeypatch.setattr(compare, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(compare, "RESULTS", tmp_path / "r.jsonl")
    monkeypatch.setattr(sys, "argv", ["compare.py", "feed-digest", "--recheck"])
    assert compare.main() == 0
    rows = {r["idea"]: r for r in compare.load_results()}
    assert rows["feed-digest"]["solved"] and rows["go-api"] == old[1]


@pytest.mark.parametrize("script,passes", [
    ('[ "$1" = tempo ] && echo "$2"', True),            # ./run.sh tempo FILE
    ('[ $# = 1 ] && echo "$1"', True),                  # ./run.sh FILE
    ("exit 1", False),
    ("true", False),
])
def test_a_program_may_or_may_not_take_its_commands_name(tmp_path, script, passes):
    (tmp_path / "run.sh").write_text(f"#!/bin/bash\n{script}\n")
    (tmp_path / "run.sh").chmod(0o755)
    checks = tmp_path / "checks.py"
    checks.write_text("from checklib import app\n\n\ndef check_it():\n"
                      "    assert app('tempo', 'x.wav').stdout.strip() == 'x.wav'\n")
    p = subprocess.run([sys.executable, compare.TASKS / "checklib.py", checks, tmp_path], capture_output=True,
                       text=True)
    assert (json.loads(p.stdout)["it"] is None) is passes
