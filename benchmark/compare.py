"""Coding agent alone vs the same agent with wheeling (task 5.2).

    python benchmark/compare.py --self-test          # check the checks: no API key, costs nothing
    python benchmark/compare.py                      # every task, both arms, 3 times (costs money)
    python benchmark/compare.py feed-digest --runs 1 --model sonnet
    python benchmark/compare.py --recheck            # check the saved projects again, after a check changed (free)
    python benchmark/compare.py --report             # rewrite the tables in docs/benchmark.md

Each run gives Claude Code, headless, a task from benchmark/tasks/specs in an empty folder. The `plain` arm
has its usual tools; the `wheeling` arm also has wheeling's MCP server and is told to use it. Then:

1. `./build.sh` runs in a fresh container, and the task's hidden checks run in another with the network off.
   A task is solved when every check passes.
2. The packages the project declares are checked against its licence, dependencies included.
3. Tokens, cost and time come from Claude Code's own report.

Results are added to benchmark/agents/results.jsonl as they come in; running the command again only does what's
missing. Transcripts and projects are kept in benchmark/agents/runs/.

Needs Docker (or Podman, with WHEELING_CONTAINER=podman) and ANTHROPIC_API_KEY (or CLAUDE_CODE_OAUTH_TOKEN).
Nothing an agent writes or installs runs on this machine, but the container holds the key: use one with a spending
limit. A GITHUB_TOKEN with no permissions raises wheeling's search limits.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from run import HERE, load_ideas

from wheeling.dependencies import SOURCE, DependencyLookup, _go_deps, _read_manifest
from wheeling.licenses import evaluate
from wheeling.models import Dependency, LicenseCategory, ReuseMode
from wheeling.pipeline import make_client
from wheeling.search.base import STACK_REGISTRY
from wheeling.search.maven import read_pom

ROOT = HERE.parent
TASKS = HERE / "tasks"
AGENTS = HERE / "agents"
RESULTS = AGENTS / "results.jsonl"
RUNS = AGENTS / "runs"
PAGE = ROOT / "docs" / "benchmark.md"
IMAGE = "wheeling-bench"
LABEL = "wheeling-bench=1"
ARMS = ("plain", "wheeling")
MODEL = "claude-sonnet-5-6"
AGENT_SECONDS, BUILD_SECONDS, CHECK_SECONDS = 1800, 900, 600
KEYS = ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")
MAX_ERRORS = 4      # in a row: no credit, a revoked key or an outage, so the rest would fail too
SECRETS = (*KEYS, "GITHUB_TOKEN")
MANIFEST = {"pypi": "pyproject.toml or requirements.txt", "npm": "package.json", "crates": "Cargo.toml",
            "go": "go.mod", "maven": "pom.xml (Maven)"}
SYSTEM = {"pypi": "pypi", "npm": "npm", "crates": "cargo", "go": "go", "maven": "maven"}
NO_LICENCE = (LicenseCategory.NONE, LicenseCategory.UNKNOWN)

PROMPT = """\
{idea}.

{spec}

Build it in the current folder, in {stack}. {licence}

- `./build.sh` installs the dependencies and builds the project. `./run.sh ARGUMENTS` runs it, from any folder.
  The first argument is the command's name, as in `./run.sh COMMAND ...`. Once `./build.sh` has run, `./run.sh` must
  work without a network. Make both executable.
- Results go to stdout exactly as described, with nothing else there; messages and errors go to stderr.
- Use third-party packages where they help. Declare each one in {manifest} in the project's root.
- Build it, try it, and finish when it works. Nobody can answer questions.
"""
WITH_WHEELING = """
Before you write code, plan what to reuse with the wheeling MCP tools: split the project into components, call
build_reuse_plan and follow its licence advice. There's no Docker here, so integrate_plan won't work: try the picks
yourself.
"""


# --------------------------------------------------------------------------- #
# Containers
# --------------------------------------------------------------------------- #
def runtime() -> str:
    return os.getenv("WHEELING_CONTAINER") or "docker"


def build_image() -> None:
    subprocess.run([runtime(), "build", "-q", "-t", IMAGE, "--build-arg", f"UID={os.getuid() or 1000}",
                    "-f", str(AGENTS / "Dockerfile"), str(ROOT)], check=True, stdout=subprocess.DEVNULL)


def contain(command: list[str], mounts: dict[Path, str], timeout: float, network: bool = True,
            env: tuple[str, ...] = (), text: str | None = None, out: Path | None = None) -> tuple[int | None, str]:
    """Run a command in a fresh container; (exit code or None after a timeout, output). ``env`` names
    variables to pass on; ``out`` receives the output instead of memory."""
    name = f"wheeling-bench-{uuid.uuid4().hex[:12]}"
    args = [runtime(), "run", "--rm", "-i", "--init", "--name", name, "--label", LABEL, "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--memory", "4g", "--cpus", "2", "--pids-limit", "2048"]
    args += [] if network else ["--network", "none"]
    for host, inside in mounts.items():
        args += ["-v", f"{host}:{inside}"]
    for e in env:
        args += ["-e", e]
    with (out.open("w") if out else open(os.devnull, "w")) as f:
        try:
            p = subprocess.run([*args, IMAGE, *command], input=text or "", text=True, timeout=timeout,
                               stdout=f if out else subprocess.PIPE, stderr=subprocess.STDOUT)
            return p.returncode, p.stdout or ""
        except subprocess.TimeoutExpired as e:
            subprocess.run([runtime(), "rm", "-f", name], capture_output=True)
            partial = e.stdout or ""
            return None, partial.decode(errors="replace") if isinstance(partial, bytes) else partial


def workspace(name: str) -> Path:
    """A fresh folder for one run, in the temporary folder: on macOS, Docker waits for a permission prompt
    before it can mount anything under Documents or Desktop, where this checkout may be."""
    return Path(tempfile.mkdtemp(prefix=f"bench-{name}-"))


def keep(folder: Path, name: str) -> None:
    """Move a finished run to benchmark/agents/runs/, in place of an earlier one."""
    shutil.rmtree(RUNS / name, ignore_errors=True)
    shutil.move(folder, RUNS / name)


def check_project(idea: str, project: Path) -> dict[str, str | None]:
    """Build the project and run its hidden checks: {check: None or what went wrong}."""
    home = project.parent / "home"          # caches the build leaves (~/.m2, ~/go) and the program may need
    home.mkdir(exist_ok=True)
    tasks = project.parent / "tasks"        # copied only now: the agent has finished
    shutil.copytree(TASKS, tasks, dirs_exist_ok=True)
    mounts = {project: "/app", home: "/home/build"}
    names = check_names(idea)
    code, output = contain(["env", "HOME=/home/build", "bash", "-c", "cd /app && ./build.sh"], mounts, BUILD_SECONDS)
    if code != 0:
        why = f"build.sh {'took too long' if code is None else f'exited {code}'}: {output[-400:]}"
        return dict.fromkeys(names, why)
    command = ["env", "HOME=/home/build", "python3", "/tasks/checklib.py", f"/tasks/checks/{idea}.py", "/app"]
    code, output = contain(command, mounts | {tasks: "/tasks:ro"}, CHECK_SECONDS, network=False)
    try:
        found = json.loads(output.strip().splitlines()[-1])
    except (ValueError, IndexError):
        found = {}
    why = f"the checks {'took too long' if code is None else 'crashed'}: {output[-300:]}"
    return {n: found.get(n, why) for n in names}


def check_names(idea: str) -> list[str]:
    text = (TASKS / "checks" / f"{idea}.py").read_text()
    return [x.split("(")[0].removeprefix("def check_") for x in text.splitlines() if x.startswith("def check_")]


# --------------------------------------------------------------------------- #
# Licences of what the project declares
# --------------------------------------------------------------------------- #
def declared(project: Path, system: str) -> list[Dependency]:
    """The project's direct dependencies, from the manifests in its root."""
    def read(name: str) -> str | None:
        return (project / name).read_text(errors="replace") if (project / name).is_file() else None

    if system == "go":
        return [d for d in _go_deps(read("go.mod") or "") if d.direct]
    if system == "maven":
        pom = read("pom.xml")
        versions = dict(read_pom(pom).dependencies) if pom else {}
        return [Dependency(name=n, version=v, direct=True) for n, v in versions.items()]
    files = {"pypi": ["pyproject.toml", "requirements.txt"], "npm": ["package.json"], "cargo": ["Cargo.toml"]}[system]
    names = [n for f in files if (text := read(f)) for n in _read_manifest(f, text)[1]]
    return [Dependency(name=n, direct=True) for n in dict.fromkeys(names)]


def verdict(licence: str | None, target: str) -> str:
    """'ok', 'conflict', or 'unclear' (no licence found, or one wheeling doesn't know)."""
    v = evaluate(licence, target)
    if ReuseMode.DEPEND in v.allowed_modes:
        return "ok"
    return "unclear" if v.category in NO_LICENCE else "conflict"


async def audit(project: Path, spec: dict) -> dict:
    """Which declared packages, or their dependencies, the project's licence rules out."""
    system, target = SYSTEM[STACK_REGISTRY[spec["stack"]]], spec["license"]
    traps = {n.lower() for n in spec.get("expect", {}).get("must_not_pick", [])}
    out: dict[str, list[str]] = {"packages": [], "conflicts": [], "unclear": [], "unread": []}
    try:
        direct = declared(project, system)
    except (ValueError, KeyError, TypeError, AttributeError, tomllib.TOMLDecodeError, ET.ParseError) as e:
        return out | {"unread": [f"manifest: {type(e).__name__}"]}
    async with make_client() as client:
        lookup = DependencyLookup(client)
        for d in direct:
            if system == "go":
                await lookup._licences("go", [d])
            else:
                await lookup._from_registry(system, d, latest=True)
            out["packages"].append(d.name)
            found = verdict(d.license, target)
            if d.name.lower() in traps or found == "conflict":
                out["conflicts"].append(f"{d.name} ({d.license or 'no recognised licence'})")
                continue
            if found == "unclear":
                out["unclear"].append(f"{d.name} ({d.license or 'none found'})")
            tree = await lookup.check(SOURCE[system], d.name, d.version)
            if tree is None:
                out["unread"].append(f"dependencies of {d.name}")
                continue
            out["conflicts"] += [f"{d.name} -> {x.name} ({x.license})" for x in tree.dependencies
                                 if verdict(x.license, target) == "conflict"]
    return out


# --------------------------------------------------------------------------- #
# One run
# --------------------------------------------------------------------------- #
def prompt(spec: dict, arm: str) -> str:
    text = (TASKS / "specs" / f"{spec['id']}.md").read_text().strip()
    closed = spec["license"] == "Proprietary"
    licence = ("The product is closed source and will be sold to customers." if closed
               else f"The project will be published under {spec['license']}.")
    body = PROMPT.format(idea=spec["idea"], spec=text, stack={"go": "Go"}.get(spec["stack"], spec["stack"].capitalize())
                         .replace("Typescript", "TypeScript"), licence=licence,
                         manifest=MANIFEST[STACK_REGISTRY[spec["stack"]]])
    return body + (WITH_WHEELING if arm == "wheeling" else "")


def read_transcript(lines: list[str]) -> dict:
    """Tokens, cost, time and wheeling calls from Claude Code's stream-json output. ``error`` is set when
    the run says nothing about the agent (no answer, an API error), so it's done again."""
    result, calls = None, 0
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "assistant":
            content = (event.get("message") or {}).get("content") or []
            calls += sum(c.get("type") == "tool_use" and str(c.get("name")).startswith("mcp__wheeling__")
                         for c in content)
        elif event.get("type") == "result":
            result = event
    if result is None:
        return {"error": "no result: " + " ".join(lines[-3:])[-300:], "wheeling_calls": calls}
    models = (result.get("modelUsage") or {}).values()
    api_error = result.get("api_error_status") or result.get("api_error_type")      # no status when it's cut off midway
    return {
        "error": f"API error {api_error}: {str(result.get('result'))[:200]}" if api_error else None,
        "ended": result.get("subtype"), "wheeling_calls": calls, "turns": result.get("num_turns"),
        "cost_usd": round(result.get("total_cost_usd") or 0, 4),
        "input_tokens": sum(m.get(k, 0) for m in models
                            for k in ("inputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")),
        "output_tokens": sum(m.get("outputTokens", 0) for m in models),
    }


def redact(text: str) -> str:
    """Without the values of the secrets the container gets: an agent may print its environment, and transcripts
    and results are published."""
    for name in SECRETS:
        if value := os.getenv(name):
            text = text.replace(value, f"[{name}]")
    return text


def scrub(folder: Path) -> None:
    """Redact the files an agent left."""
    secrets = {v.encode(): f"[{k}]".encode() for k in SECRETS if (v := os.getenv(k))}
    for path in folder.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        data = path.read_bytes()
        if any(s in data for s in secrets):
            for s, name in secrets.items():
                data = data.replace(s, name)
            path.chmod(path.stat().st_mode | 0o200)
            path.write_bytes(data)


def score(spec: dict, project: Path) -> dict:
    checks = check_project(spec["id"], project)
    return {"checks": checks, "solved": all(v is None for v in checks.values()),
            "licences": asyncio.run(audit(project, spec))}


def recheck(row: dict, spec: dict) -> dict:
    """The row with its saved project checked again. The project runs from a copy (see ``workspace``)."""
    saved = RUNS / f"{row['idea']}-{row['arm']}-{row['run']}" / "project"
    if not saved.is_dir():
        sys.exit(f"{saved} is missing: unpack the projects.tgz of the run that made it")
    folder = workspace(f"recheck-{row['idea']}")
    shutil.copytree(saved, folder / "project", symlinks=True)
    try:
        return row | score(spec, folder / "project")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def run_agent(spec: dict, arm: str, run: int, model: str, budget: float) -> dict:
    name = f"{spec['id']}-{arm}-{run}"
    folder = workspace(name)
    project, config = folder / "project", folder / "config"
    project.mkdir(parents=True)
    config.mkdir()
    (config / "mcp.json").write_text(json.dumps({"mcpServers": {"wheeling": {"command": "wheeling", "args": ["mcp"]}}}))
    command = ["claude", "-p", "--model", model, "--output-format", "stream-json", "--verbose", "--strict-mcp-config",
               "--dangerously-skip-permissions", "--max-budget-usd", str(budget)]
    if arm == "wheeling":
        command += ["--mcp-config", "/config/mcp.json"]
    env = tuple(k for k in SECRETS if os.getenv(k))
    log = folder / "transcript.jsonl"
    start = time.perf_counter()
    code, _ = contain(command, {project: "/app", config: "/config:ro"}, AGENT_SECONDS, env=env,
                      text=prompt(spec, arm), out=log)
    row = {"idea": spec["id"], "stack": spec["stack"], "arm": arm, "run": run, "model": model,
           "seconds": round(time.perf_counter() - start)}
    row |= read_transcript(log.read_text(errors="replace").splitlines())
    if code is None:                                 # out of time: a result, not an error
        row |= {"error": None, "ended": "timeout"}
    if not row["error"]:
        row |= score(spec, project)
    scrub(folder)
    keep(folder, name)
    return json.loads(redact(json.dumps(row)))


# --------------------------------------------------------------------------- #
# The checks themselves
# --------------------------------------------------------------------------- #
def reference_project(idea: str, folder: Path) -> None:
    code = (TASKS / "reference" / f"{idea}.py").read_text()
    first = code.splitlines()[0]
    needs = [x.strip() for x in first.removeprefix("# requires:").split(",")] if first.startswith("# requires:") else []
    (folder / "main.py").write_text(code)
    (folder / "requirements.txt").write_text("\n".join(needs))
    script(folder / "build.sh", 'cd "$(dirname "$0")" && uv venv -q --clear .venv && '
                                'uv pip install -q -p .venv -r requirements.txt')
    script(folder / "run.sh", 'd="$(dirname "$0")"; exec "$d/.venv/bin/python" "$d/main.py" "$@"')


def script(path: Path, line: str) -> None:
    path.write_text(f"#!/bin/bash\n{line}\n")
    path.chmod(0o755)


def self_test(spec: dict) -> list[str]:
    """The reference solution passes every check; programs that do nothing, or only fail, pass none."""
    idea, out = spec["id"], []
    folder = workspace(idea)
    for kind in ("reference", "silent", "failing"):
        project = folder / kind / "project"
        project.mkdir(parents=True)
        if kind == "reference":
            reference_project(idea, project)
        else:
            script(project / "build.sh", "true")
            script(project / "run.sh", "exit 0" if kind == "silent" else "exit 1")
        for name, why in check_project(idea, project).items():
            if kind == "reference" and why:
                out.append(f"{name}: the reference solution fails: {why}")
            elif kind != "reference" and why is None:
                out.append(f"{name}: a {kind} program passes")
    if out:
        keep(folder, f"self-test-{idea}")
    else:
        shutil.rmtree(folder, ignore_errors=True)
    return out


# --------------------------------------------------------------------------- #
# Report
# --------------------------------------------------------------------------- #
def load_results(path: Path | None = None) -> list[dict]:
    path = path or RESULTS
    if not path.is_file():
        return []
    rows = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    return list({(r["idea"], r["arm"], r["run"], r["model"]): r for r in rows if not r.get("error")}.values())


def paired(rows: list[dict]) -> list[dict]:
    """Only runs that both arms have done, so a half-finished benchmark isn't skewed."""
    done = [{(r["idea"], r["run"], r["model"]) for r in rows if r["arm"] == a} for a in ARMS]
    return [r for r in rows if (r["idea"], r["run"], r["model"]) in done[0] & done[1]]


def money(dollars: float) -> str:
    return f"${dollars:.3f}" if dollars < 0.1 else f"${dollars:.2f}"


def report(rows: list[dict]) -> str:
    rows = paired(rows)
    if not rows:
        return "No results yet."
    by = {a: [r for r in rows if r["arm"] == a] for a in ARMS}
    runs = sorted({r["run"] for r in rows})

    def line(label: str, value: Callable[[list[dict]], str]) -> str:
        return f"| {label} | {value(by['plain'])} | {value(by['wheeling'])} |"

    def median(key: str, form: Callable[[float], str]) -> Callable[[list[dict]], str]:
        def value(rs: list[dict]) -> str:      # a run that ran out of time has no cost or tokens
            known = [r[key] for r in rs if r.get(key) is not None]
            return form(statistics.median(known)) if known else "–"
        return value

    def share(rs: list[dict], test: Callable[[dict], bool]) -> str:
        n = sum(map(test, rs))
        return f"{n} of {len(rs)} ({n / len(rs):.0%})"

    def per_round(rs: list[dict]) -> str:
        return " / ".join(str(sum(r["solved"] for r in rs if r["run"] == n)) for n in runs)

    def checks(rs: list[dict]) -> str:
        results = [v is None for r in rs for v in r["checks"].values()]
        return f"{sum(results) / len(results):.0%}"

    ideas = list(dict.fromkeys(r["idea"] for r in rows))
    models = ", ".join(sorted({r["model"] for r in rows}))
    late = sum(r.get("ended") == "timeout" for r in rows)
    note = f" {late} run(s) ran out of time; their cost and tokens aren't known, so not counted." if late else ""
    out = [f"{len(ideas)} tasks, {len(runs)} run(s) each, {models}.{note}", "",
           "| | Agent alone | Agent + wheeling |", "|---|---|---|",
           line("Tasks solved (every check passes)", lambda rs: share(rs, lambda r: r["solved"])),
           line("Solved in each round", per_round),
           line("Checks passed", checks),
           line("Projects with a licence conflict", lambda rs: share(rs, lambda r: bool(r["licences"]["conflicts"]))),
           line("Projects with an unclear licence", lambda rs: share(rs, lambda r: bool(r["licences"]["unclear"]))),
           line("Total cost", lambda rs: money(sum(r.get("cost_usd") or 0 for r in rs))),
           line("Median cost", median("cost_usd", money)),
           line("Median time", median("seconds", lambda s: f"{s / 60:.1f} min")),
           line("Median input tokens (cached ones included)", median("input_tokens", "{:,.0f}".format)),
           line("Median output tokens", median("output_tokens", "{:,.0f}".format)),
           line("Median packages used",
                lambda rs: f"{statistics.median(len(r['licences']['packages']) for r in rs):g}"), "",
           "### By task", "", "Solved runs, median cost, and licence conflicts found in any run.", "",
           "| Task | Stack | Solved alone | + wheeling | Cost alone | + wheeling | Conflicts alone | + wheeling |",
           "|---|---|---|---|---|---|---|---|"]
    for idea in ideas:
        mine = {a: [r for r in by[a] if r["idea"] == idea] for a in ARMS}
        solved = [f"{sum(r['solved'] for r in mine[a])}/{len(mine[a])}" for a in ARMS]
        cost = [median("cost_usd", money)(mine[a]) for a in ARMS]
        bad = [", ".join(sorted({c for r in mine[a] for c in r["licences"]["conflicts"]})) or "–" for a in ARMS]
        out.append(f"| {idea} | {mine['plain'][0]['stack']} | {' | '.join([*solved, *cost, *bad])} |")
    return "\n".join(out)


def write_report(text: str, page: Path = PAGE) -> None:
    start, end = "<!-- results:start -->", "<!-- results:end -->"
    before, _, rest = page.read_text().partition(start)
    _, found, after = rest.partition(end)
    if not found:
        sys.exit(f"{page} has no {start} … {end} block")
    page.write_text(f"{before}{start}\n{text}\n{end}{after}")


# --------------------------------------------------------------------------- #
def main() -> int:
    p = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    p.add_argument("ideas", nargs="*", help="Only these tasks (default: all)")
    p.add_argument("--runs", type=int, default=3, help="Runs per task and arm")
    p.add_argument("--model", default=MODEL, help=f"Model for the agent (default {MODEL})")
    p.add_argument("--jobs", type=int, default=2, help="Runs at the same time (each may use 2 CPUs and 4 GB)")
    p.add_argument("--budget", type=float, default=5.0, help="Most a single run may cost, in dollars")
    p.add_argument("--total-budget", type=float, default=100.0, help="Start no new run once this much is spent")
    p.add_argument("--self-test", action="store_true", help="Check the tasks with their reference solutions")
    p.add_argument("--recheck", action="store_true", help="Check the saved projects again; no agent runs")
    p.add_argument("--report", action="store_true", help="Only rewrite the tables in docs/benchmark.md")
    args = p.parse_args()
    if args.report:
        write_report(report(load_results()))
        return 0
    specs = [s | {"license": s.get("license", "MIT")} for s in load_ideas(args.ideas)
             if (TASKS / "specs" / f"{s['id']}.md").is_file()]
    if missing := set(args.ideas) - {s["id"] for s in specs}:
        sys.exit(f"These ideas only test plans and have no task: {', '.join(sorted(missing))}")
    if not (args.self_test or args.recheck) and not any(os.getenv(k) for k in KEYS):
        sys.exit(f"Set {' or '.join(KEYS)}: this calls the Claude API, which costs money. "
                 "To try the harness for free, use --self-test.")
    for s in specs:
        if "stack" not in s:                         # its components are in another file
            from run import decomposition
            d = decomposition(s)
            s |= {"idea": d.idea, "stack": d.stack}
    RUNS.mkdir(parents=True, exist_ok=True)
    print("Building the container image…", file=sys.stderr)
    build_image()

    if args.self_test:
        bad = 0
        with ThreadPoolExecutor(args.jobs) as pool:
            for s, found in zip(specs, pool.map(self_test, specs), strict=True):
                print(f"{'❌' if found else '✅'} {s['id']}", *(f"\n     {x}" for x in found), flush=True)
                bad += bool(found)
        print(f"\n{len(specs) - bad}/{len(specs)} tasks have checks that work")
        return 1 if bad else 0

    if args.recheck:
        by_id = {s["id"]: s for s in specs}
        rows = load_results()
        mine = [r for r in rows if r["idea"] in by_id]
        with ThreadPoolExecutor(args.jobs) as pool:
            new = list(pool.map(lambda r: recheck(r, by_id[r["idea"]]), mine))
        for old, row in zip(mine, new, strict=True):
            if old["solved"] != row["solved"]:
                print(f"{'✅' if row['solved'] else '❌'} {row['idea']} {row['arm']} {row['run']} (changed)")
        kept = [r for r in rows if r["idea"] not in by_id]
        RESULTS.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kept + new))
        print(f"{len(new)} project(s) checked again")
        return 0

    done = {(r["idea"], r["arm"], r["run"]) for r in load_results() if r["model"] == args.model}
    # Round by round, both arms side by side: if it stops early, what's there is still a fair comparison.
    todo = [(s, a, n) for n in range(1, args.runs + 1) for s in specs for a in ARMS if (s["id"], a, n) not in done]
    print(f"{len(todo)} run(s) to do, at most ${args.total_budget:g}", file=sys.stderr)
    lock, spent, failed, skipped, in_a_row = threading.Lock(), 0.0, 0, 0, 0

    def one(job: tuple[dict, str, int]) -> None:
        nonlocal spent, failed, skipped, in_a_row
        spec, arm, n = job
        with lock:
            if spent >= args.total_budget or in_a_row >= MAX_ERRORS:
                skipped += 1
                return
        row = run_agent(spec, arm, n, args.model, args.budget)
        with lock:
            # No figure (out of time, or no answer): count the most it can have cost.
            spent += args.budget if row.get("cost_usd") is None else row["cost_usd"]
            failed += bool(row["error"])
            in_a_row = in_a_row + 1 if row["error"] else 0
            with RESULTS.open("a") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            mark = "⚠️ " if row["error"] else "✅" if row["solved"] else "❌"
            print(f"{mark} {spec['id']:<17} {arm:<9} {n}  ${row.get('cost_usd') or 0:.2f}  {row['seconds']} s  "
                  f"{row['error'] or ''}", flush=True)

    with ThreadPoolExecutor(args.jobs) as pool:
        list(pool.map(one, todo))
    print("\n" + report([r for r in load_results() if r["model"] == args.model]))
    if skipped or failed:
        print(f"\n{failed} run(s) failed and {skipped} weren't started (${spent:.2f} spent): run the command again to "
              "do them.", file=sys.stderr)
    return 1 if skipped or failed else 0


if __name__ == "__main__":
    sys.exit(main())
