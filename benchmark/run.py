"""Run every benchmark idea through the plan stage and record metrics.

    python benchmark/run.py                  # writes benchmark/results.json
    python benchmark/run.py gpl-trap go-api  # only these ideas

This measures plan quality: reuse rate, licence correctness and the expectations in ideas.yaml.
benchmark/compare.py compares coding agents with and without wheeling (pass rate, tokens, time).
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

import yaml

from wheeling.decompose import load_components
from wheeling.models import BuildPlan, Component, Decomposition
from wheeling.pipeline import build_plan

HERE = Path(__file__).parent


def decomposition(spec: dict) -> Decomposition:
    if "components_file" in spec:
        return load_components(HERE / spec["components_file"])
    return Decomposition(idea=spec["idea"], stack=spec["stack"],
                         components=[Component(**c) for c in spec["components"]])


def load_ideas(only: list[str] | None = None) -> list[dict]:
    ideas = yaml.safe_load((HERE / "ideas.yaml").read_text())["ideas"]
    if unknown := set(only or ()) - {i["id"] for i in ideas}:
        sys.exit(f"No such idea: {', '.join(sorted(unknown))}")
    return [i for i in ideas if not only or i["id"] in only]


def problems(plan: BuildPlan, expect: dict) -> list[str]:
    """What in the plan breaks the idea's expectations; empty = passed."""
    picks = {cp.component.id: cp.pick.candidate.name for cp in plan.components if cp.pick}
    names = {n.lower() for n in picks.values()}
    out = []
    if len(plan.reused) < expect.get("min_reused", 0):
        out.append(f"{len(plan.reused)} reused, expected at least {expect['min_reused']}")
    out += [f"picked {n}" for n in expect.get("must_not_pick", []) if n.lower() in names]
    out += [f"didn't pick {n}" for n in expect.get("must_pick", []) if n.lower() not in names]
    out += [f"picked {picks[c]} for {c}, which has to be written" for c in expect.get("must_write", []) if c in picks]
    out += [f"licence conflict: {i.message}" for i in plan.compatibility if i.severity == "error"]
    return out


async def run_one(spec: dict) -> dict:
    t0 = time.perf_counter()
    plan = await build_plan(decomposition(spec), target_license=spec.get("license", "MIT"))
    found = problems(plan, spec.get("expect", {}))
    return {
        "id": spec["id"], "passed": not found, "problems": found, "seconds": round(time.perf_counter() - t0, 2),
        "components": len(plan.components), "reused": len(plan.reused),
        "licence_errors": sum(i.severity == "error" for i in plan.compatibility),
        "picks": {cp.component.id: cp.pick.candidate.name for cp in plan.components if cp.pick},
        "warnings": plan.warnings,
    }


async def main(only: list[str]) -> int:
    results = [await run_one(s) for s in load_ideas(only)]  # sequential: be kind to rate limits
    (HERE / "results.json").write_text(json.dumps(results, indent=2))
    for r in results:
        print(f"{'✅' if r['passed'] else '❌'} {r['id']:<17} {r['reused']}/{r['components']} reused  "
              f"{r['licence_errors']} licence errors  {r['seconds']}s" + (" ⚠️ incomplete" if r["warnings"] else ""))
        for p in r["problems"]:
            print(f"     {p}")
    print(f"\n{sum(r['passed'] for r in results)}/{len(results)} passed")
    return 0 if all(r["passed"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
