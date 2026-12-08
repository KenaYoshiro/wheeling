"""Runs INSIDE the sandbox (network off), with the venv's Python: import every pick.

    /work/.venv/bin/python py_imports.py spec.json result.json [timeout]

spec: {"packages": ["fastapi", "PyJWT", ...]}
result: {"<name>": {"ok": bool, "modules": [...], "seconds": float, "output": str}, ...}

The modules a distribution provides come from its metadata (``packages_distributions``), so
PyJWT's ``jwt`` is found without guessing. The module named like the distribution is imported
when there is one, otherwise every public top-level module. Each import runs in its own process
with a timeout, so a crash or a hang only fails that pick. Standard library only.
"""

import importlib.metadata as md
import json
import re
import subprocess
import sys
import time
from pathlib import Path

TAIL = 4000
SKIP = {"test", "tests", "testing", "docs", "doc", "examples", "example", "benchmarks", "scripts"}


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "_", name).lower()


def modules_of(dist: str, provided: dict[str, list[str]]) -> list[str]:
    mods = sorted({m for m, dists in provided.items() if any(norm(d) == norm(dist) for d in dists)
                   and m.isidentifier() and not m.startswith("__") and m.lower() not in SKIP})
    public = [m for m in mods if not m.startswith("_")] or mods
    named = [m for m in public if norm(m) == norm(dist)]
    return named or public


def main() -> None:
    spec, out = sys.argv[1], sys.argv[2]
    timeout = float(sys.argv[3]) if len(sys.argv) > 3 else 30.0
    provided = md.packages_distributions()
    results: dict[str, dict] = {}
    for dist in json.loads(Path(spec).read_text())["packages"]:
        mods = modules_of(dist, provided)
        if not mods:
            results[dist] = {"ok": False, "modules": [], "seconds": 0.0,
                             "output": f"{dist} installs no importable top-level module."}
            continue
        start = time.monotonic()
        code = f"import {', '.join(mods)}"
        try:
            p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=timeout)
            ok, output = p.returncode == 0, (p.stdout + p.stderr)[-TAIL:]
        except subprocess.TimeoutExpired:
            ok, output = False, f"Importing {', '.join(mods)} took longer than {timeout:g} s."
        results[dist] = {"ok": ok, "modules": mods, "seconds": round(time.monotonic() - start, 2),
                         "output": "" if ok else output}
    Path(out).write_text(json.dumps(results))


if __name__ == "__main__":
    main()
