"""Run every benchmark idea through the plan stage and record metrics.

    python benchmark/run.py            # writes benchmark/results.json

v0.1 measures plan quality (reuse rate, licence correctness, expectations met).
The agent-vs-agent comparison (pass rate, tokens, time) arrives with v0.3.
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import yaml

from wheeling.decompose import load_components
from wheeling.models import Component, Decomposition
from wheeling.pipeline import build_plan

HERE = Path(__file__).parent


def decomposition(spec: dict) -> Decomposition:
    if "components_file" in spec:
        return load_components(HERE / spec["components_file"])
    return Decomposition(idea=spec["idea"], stack=spec["stack"],
                         components=[Component(**c) for c in spec["components"]])


async def run_one(spec: dict) -> dict:
    t0 = time.perf_counter()
    plan = await build_plan(decomposition(spec), target_license=spec.get("license", "MIT"))
    elapsed = time.perf_counter() - t0

    picks = [p.pick.candidate.name for p in plan.components if p.pick]
    exp = spec.get("expect", {})
    passed = (len(plan.reused) >= exp.get("min_reused", 0)
              and not any(n.lower() in {x.lower() for x in exp.get("must_not_pick", [])} for n in picks)
              and not any(i.severity == "error" for i in plan.compatibility))
    return {
        "id": spec["id"], "passed": passed, "seconds": round(elapsed, 2),
        "components": len(plan.components), "reused": len(plan.reused),
        "licence_errors": sum(i.severity == "error" for i in plan.compatibility), "picks": picks,
    }


async def main() -> None:
    ideas = yaml.safe_load((HERE / "ideas.yaml").read_text())["ideas"]
    results = [await run_one(s) for s in ideas]  # sequential: be kind to rate limits
    (HERE / "results.json").write_text(json.dumps(results, indent=2))
    for r in results:
        print(f"{'✅' if r['passed'] else '❌'} {r['id']:<15} {r['reused']}/{r['components']} reused  "
              f"{r['licence_errors']} licence errors  {r['seconds']}s")
    print(f"\n{sum(r['passed'] for r in results)}/{len(results)} passed")


if __name__ == "__main__":
    asyncio.run(main())
