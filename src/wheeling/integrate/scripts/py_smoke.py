"""Runs INSIDE the sandbox (network off), with the venv's Python: run each pick's smoke test.

    /work/.venv/bin/python py_smoke.py spec.json result.json [timeout]

spec: {"tests": {"<name>": "/work/.wheeling/smoke/test_smoke_<name>.py", ...}}
result: {"<name>": {"ok": bool, "seconds": float, "output": str}, ...}

A test file is a plain pytest file. pytest isn't installed (the sandbox holds only the picks), so
each file runs in its own process that calls its ``test*`` functions, from a fresh folder in /tmp,
with a timeout. Standard library only.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TAIL = 4000
RUN = """
import runpy, sys
ns = runpy.run_path(sys.argv[1], run_name="smoke")
tests = [f for k, f in ns.items() if k.startswith("test") and callable(f)]
if not tests:
    sys.exit("The smoke test file defines no test function.")
for f in tests:
    f()
"""


ENV = {k: v for k, v in os.environ.items() if k != "FORCE_COLOR"} | {"NO_COLOR": "1", "PYTHON_COLORS": "0"}


def main() -> None:
    spec, out = sys.argv[1], sys.argv[2]
    timeout = float(sys.argv[3]) if len(sys.argv) > 3 else 30.0
    results: dict[str, dict] = {}
    for name, path in json.loads(Path(spec).read_text())["tests"].items():
        start = time.monotonic()
        try:
            p = subprocess.run([sys.executable, "-c", RUN, path], capture_output=True, text=True,
                               timeout=timeout, cwd=tempfile.mkdtemp(prefix="smoke-"), env=ENV)
            ok, output = p.returncode == 0, (p.stdout + p.stderr)[-TAIL:]
        except subprocess.TimeoutExpired:
            ok, output = False, f"The smoke test took longer than {timeout:g} s."
        results[name] = {"ok": ok, "seconds": round(time.monotonic() - start, 2), "output": "" if ok else output}
    Path(out).write_text(json.dumps(results))


if __name__ == "__main__":
    main()
