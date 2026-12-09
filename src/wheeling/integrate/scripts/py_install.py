"""Runs INSIDE the sandbox (network on): install the picks into /work/.venv with uv.

    python3 py_install.py spec.json result.json

spec: {"packages": [["fastapi", "0.115.0"], ["rq", null], ...]}
result: {"<name>": {"ok": bool, "built": bool, "seconds": float, "output": str}, ...}

Wheels only first (``--no-build``: no build code runs). A pick that fails is retried alone, then
with builds allowed, and marked ``built``. Finally the picks that installed alone are installed
together, so a version conflict between them shows up here. Standard library only.
"""

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

VENV = "/work/.venv"
PYTHON = f"{VENV}/bin/python"
TAIL = 4000


def uv(*args: str) -> tuple[int, str]:
    p = subprocess.run(["uv", *args], capture_output=True, text=True)
    return p.returncode, (p.stdout + p.stderr)[-TAIL:]


def install(pins: list[str], build: bool) -> tuple[int, str]:
    return uv("pip", "install", "--python", PYTHON, *([] if build else ["--no-build"]), *pins)


def main() -> None:
    spec, out = sys.argv[1], sys.argv[2]
    packages = json.loads(Path(spec).read_text())["packages"]
    pins = {name: f"{name}=={version}" if version else name for name, version in packages}
    results: dict[str, dict] = {}

    shutil.rmtree(VENV, ignore_errors=True)            # a fresh venv each run (the fallback loop reruns)
    code, output = uv("venv", VENV, "--python", sys.executable)
    if code != 0:
        results = {n: {"ok": False, "built": False, "seconds": 0.0, "output": output} for n in pins}
        Path(out).write_text(json.dumps(results))
        return

    start = time.monotonic()
    code, output = install(list(pins.values()), build=False)
    if code == 0:
        each = round((time.monotonic() - start) / max(1, len(pins)), 2)
        results = {n: {"ok": True, "built": False, "seconds": each, "output": ""} for n in pins}
    else:
        for name, pin in pins.items():
            start = time.monotonic()
            code, output = install([pin], build=False)
            built = False
            if code != 0:
                code, output = install([pin], build=True)
                built = code == 0
            results[name] = {"ok": code == 0, "built": built, "seconds": round(time.monotonic() - start, 2),
                             "output": "" if code == 0 else output}
        good = [n for n in pins if results[n]["ok"]]
        if len(good) > 1:
            code, output = install([pins[n] for n in good], build=any(results[n]["built"] for n in good))
            if code != 0:
                for n in good:
                    results[n].update(ok=False, output="The picks can't be installed together:\n" + output)
    Path(out).write_text(json.dumps(results))


if __name__ == "__main__":
    main()
