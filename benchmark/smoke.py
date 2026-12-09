"""Integration benchmark (tasks 4.3 and 4.8).

    python benchmark/smoke.py                      # 4.3: how many picks get a passing smoke test
    python benchmark/smoke.py --no-llm --runs 10   # 4.8: ten runs in a row, nothing left behind

Writes benchmark/smoke_results.json (the last run).

Plans every Python and TypeScript idea in ideas.yaml, then runs `wheeling integrate` on each plan
with an LLM writing the tests. Needs Docker (or Podman) and an LLM: ANTHROPIC_API_KEY, or
WHEELING_PROVIDER=openai with its settings. The release plan's bar: >= 80% of the picks pass.
The CI workflow "Smoke benchmark" runs this on demand. With --no-llm (install and import only, no
API key needed), each run must also leave no container and no sandbox folder behind; the CI
workflow "Integration benchmark" runs that ten times.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import yaml
from run import HERE, decomposition

from wheeling.decompose import DecomposerError, make_model
from wheeling.integrate import KITS, DockerSandbox, SandboxUnavailable, SmokeWriter, integrate_plan
from wheeling.integrate.sandbox import LABEL
from wheeling.pipeline import build_plan, make_client

BAR = 0.8


async def run_one(spec: dict, writer: SmokeWriter | None, runtime: str) -> list[dict]:
    plan = await build_plan(decomposition(spec), target_license=spec.get("license", "MIT"))
    sandbox = DockerSandbox(runtime=runtime)
    try:
        plan = await integrate_plan(plan, sandbox, writer)
    finally:
        sandbox.close()
    rows = []
    for cp in plan.components:
        i = cp.integration
        if not cp.pick or not i or i.status == "skipped":
            continue
        last = i.attempts[-1]
        rows.append({"idea": spec["id"], "pick": cp.pick.candidate.name, "version": last.version,
                     "step": last.step, "ok": last.ok, "passed": last.ok and last.step == "call",
                     "reason": last.reason or i.note, "seconds": last.seconds, "test": last.smoke_test})
    return rows


def leftovers(runtime: str) -> list[str]:
    """Containers and sandbox folders still around after a run (there should be none)."""
    out = subprocess.run([runtime, "ps", "-aq", "--filter", f"label={LABEL.split('=')[0]}"],
                         capture_output=True, text=True).stdout.split()
    folders = [str(f) for f in Path(tempfile.gettempdir()).glob("wheeling-*") if f.is_dir()]
    return [f"container {c}" for c in out] + [f"folder {f}" for f in folders]


async def main(llm: bool = True, runs: int = 1) -> int:
    ideas = [s for s in yaml.safe_load((HERE / "ideas.yaml").read_text())["ideas"]
             if decomposition(s).stack.lower() in KITS]
    try:
        runtime = await DockerSandbox.check()
        model = make_model() if llm else None
    except (SandboxUnavailable, DecomposerError) as e:
        print(f"Can't run the benchmark: {e}", file=sys.stderr)
        return 2
    failures = 0
    for n in range(1, runs + 1):
        start = time.perf_counter()
        rows: list[dict] = []
        async with make_client() as client:
            writer = SmokeWriter(model, client) if model is not None else None
            for spec in ideas:
                rows += await run_one(spec, writer, runtime)
        (HERE / "smoke_results.json").write_text(json.dumps(rows, indent=2))
        took = time.perf_counter() - start
        if llm:
            for r in rows:
                mark = "✅" if r["passed"] else ("➖" if r["ok"] else "❌")
                why = "" if r["passed"] else f"  {r['step']}: {r['reason']}"
                print(f"{mark} {r['idea']:<15} {r['pick']:<20}{why}")
            passed = sum(r["passed"] for r in rows)
            rate = passed / len(rows) if rows else 0.0
            print(f"\n{passed}/{len(rows)} picks have a passing smoke test ({rate:.0%}; bar {BAR:.0%}) in {took:.0f} s")
            failures += rate < BAR
        else:
            ok = sum(r["ok"] for r in rows)
            left = leftovers(runtime)
            print(f"run {n}/{runs}: {ok}/{len(rows)} picks install and import, {took:.0f} s, "
                  f"{'nothing left behind' if not left else 'LEFT BEHIND: ' + ', '.join(left)}")
            for r in rows:
                if not r["ok"]:
                    print(f"   ❌ {r['idea']} {r['pick']}: {r['step']}: {r['reason']}")
            failures += bool(left) or not rows
    return 1 if failures else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-llm", action="store_true", help="Install and import only (no API key needed)")
    parser.add_argument("--runs", type=int, default=1, help="Runs in a row")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(llm=not args.no_llm, runs=args.runs)))
