"""Smoke-test benchmark (task 4.3): how many picks get a passing generated call test?

    python benchmark/smoke.py              # writes benchmark/smoke_results.json

Plans every Python and TypeScript idea in ideas.yaml, then runs `wheeling integrate` on each plan
with an LLM writing the tests. Needs Docker (or Podman) and an LLM: ANTHROPIC_API_KEY, or
WHEELING_PROVIDER=openai with its settings. The release plan's bar: >= 80% of the picks pass.
The CI workflow "Smoke benchmark" runs this on demand.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time

import yaml
from run import HERE, decomposition

from wheeling.decompose import DecomposerError, make_model
from wheeling.integrate import KITS, DockerSandbox, SandboxUnavailable, SmokeWriter, integrate_plan
from wheeling.pipeline import build_plan, make_client

BAR = 0.8


async def run_one(spec: dict, writer: SmokeWriter, runtime: str) -> list[dict]:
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


async def main() -> int:
    ideas = [s for s in yaml.safe_load((HERE / "ideas.yaml").read_text())["ideas"]
             if decomposition(s).stack.lower() in KITS]
    try:
        runtime = await DockerSandbox.check()
        model = make_model()
    except (SandboxUnavailable, DecomposerError) as e:
        print(f"Can't run the smoke benchmark: {e}", file=sys.stderr)
        return 2
    start = time.perf_counter()
    rows: list[dict] = []
    async with make_client() as client:
        writer = SmokeWriter(model, client)
        for spec in ideas:
            rows += await run_one(spec, writer, runtime)
    (HERE / "smoke_results.json").write_text(json.dumps(rows, indent=2))
    for r in rows:
        mark = "✅" if r["passed"] else ("➖" if r["ok"] else "❌")
        why = "" if r["passed"] else f"  {r['step']}: {r['reason']}"
        print(f"{mark} {r['idea']:<15} {r['pick']:<20}{why}")
    passed = sum(r["passed"] for r in rows)
    rate = passed / len(rows) if rows else 0.0
    print(f"\n{passed}/{len(rows)} picks have a passing smoke test ({rate:.0%}; bar {BAR:.0%}) "
          f"in {time.perf_counter() - start:.0f} s")
    return 0 if rate >= BAR else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
