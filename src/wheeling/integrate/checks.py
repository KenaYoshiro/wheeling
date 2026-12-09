"""Install the picks in a sandbox, check they import, and run a smoke test of each (tasks 4.2, 4.3).

Containers share only the sandbox folder: phase 1 installs every pick with the network on; phase 2
imports each one with the network off; phase 3, when an LLM is available, runs one generated call
test per pick, also with the network off. The scripts that drive the phases (``scripts/``) are
wheeling's own; they write JSON results into the folder, read back here.
"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from wheeling.integrate.sandbox import RunResult, Sandbox
from wheeling.integrate.smoke import SmokeWriter, file_name
from wheeling.models import BuildPlan, Integration, IntegrationAttempt, ReuseMode

SCRIPTS = Path(__file__).parent / "scripts"
TOOLS = ".wheeling"                   # folder in the sandbox for the scripts and their results
IMPORT_SLACK = 30.0                   # seconds on top of the per-check limits for the import and call containers
REASON_CHARS = 300
_KEY_LINE = re.compile(r"(error|Error:|ERR!|╰─▶|No matching|not found|took longer than)", re.I)


@dataclass(frozen=True)
class Kit:
    """How one ecosystem installs and imports in the sandbox."""

    source: str
    image: str
    install: tuple[str, ...]
    imports: tuple[str, ...]
    smoke: tuple[str, ...]
    scripts: tuple[str, ...]


PYTHON = Kit(
    source="pypi",
    image="ghcr.io/astral-sh/uv:python3.12-bookworm-slim"
          "@sha256:e5b65587bce7de595f299855d7385fe7fca39b8a74baa261ba1b7147afa78e58",
    install=("python3", f"/work/{TOOLS}/py_install.py"),
    imports=("/work/.venv/bin/python", f"/work/{TOOLS}/py_imports.py"),
    smoke=("/work/.venv/bin/python", f"/work/{TOOLS}/py_smoke.py"),
    scripts=("py_install.py", "py_imports.py", "py_smoke.py"),
)
NODE = Kit(
    source="npm",
    image="node:22-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb",
    install=("node", f"/work/{TOOLS}/node_install.mjs"),
    imports=("node", f"/work/{TOOLS}/node_imports.mjs"),
    smoke=("node", f"/work/{TOOLS}/node_smoke.mjs"),
    scripts=("node_install.mjs", "node_imports.mjs", "node_smoke.mjs"),
)
KITS = {"python": PYTHON, "typescript": NODE, "javascript": NODE, "node": NODE}


class UnsupportedStack(Exception):
    pass


def kit_for(stack: str) -> Kit:
    if (kit := KITS.get(stack.lower())) is None:
        raise UnsupportedStack(f"Integration supports Python and TypeScript/JavaScript projects for now, not "
                               f"'{stack}'. The plan itself is still valid.")
    return kit


def key_line(output: str) -> str | None:
    """The line of a failed command's output that says what went wrong."""
    lines = [ln.strip(" │×") for ln in output.splitlines() if ln.strip(" │×")]
    if not lines:
        return None
    hits = [ln for ln in lines if _KEY_LINE.search(ln)]
    line = (hits or lines)[-1]
    return line[:REASON_CHARS]


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _phase_failure(result: RunResult, what: str, limit: float) -> str:
    if result.timed_out:
        return f"{what} took longer than {limit:g} s and was stopped."
    return key_line(result.output) or f"{what} failed (exit code {result.exit_code})."


async def check_picks(sandbox: Sandbox, kit: Kit, picks: list[tuple[str, str | None]]) -> dict[str, IntegrationAttempt]:
    """Install, then import, each (name, version). One attempt per name, keyed by name."""
    tools = sandbox.workdir / TOOLS
    tools.mkdir(parents=True, exist_ok=True)
    for script in kit.scripts:
        shutil.copy(SCRIPTS / script, tools / script)
    limits = sandbox.limits
    names = list(dict.fromkeys(n for n, _ in picks))
    versions = dict(picks)
    attempts: dict[str, IntegrationAttempt] = {}

    (tools / "install-spec.json").write_text(json.dumps({"packages": [[n, versions[n]] for n in names]}))
    installed = await sandbox.run(kit.image, [*kit.install, f"/work/{TOOLS}/install-spec.json",
                                              f"/work/{TOOLS}/install.json"],
                                  network=True, timeout=limits.install_seconds)
    results = _read(tools / "install.json")
    for n in names:
        r = results.get(n)
        if not isinstance(r, dict):
            reason = _phase_failure(installed, "Installing", limits.install_seconds)
            attempts[n] = IntegrationAttempt(candidate=f"{kit.source}:{n}", version=versions[n], step="install",
                                             ok=False, reason=reason, seconds=installed.seconds)
        elif not r.get("ok"):
            attempts[n] = IntegrationAttempt(candidate=f"{kit.source}:{n}", version=versions[n], step="install",
                                             ok=False, reason=key_line(str(r.get("output", ""))),
                                             seconds=float(r.get("seconds") or 0))
    good = [n for n in names if n not in attempts]
    if not good:
        return attempts

    (tools / "import-spec.json").write_text(json.dumps({"packages": good}))
    timeout = limits.import_seconds * len(good) + IMPORT_SLACK
    imported = await sandbox.run(kit.image, [*kit.imports, f"/work/{TOOLS}/import-spec.json",
                                             f"/work/{TOOLS}/import.json", f"{limits.import_seconds:g}"],
                                 network=False, timeout=timeout)
    checks = _read(tools / "import.json")
    for n in good:
        built = bool(results[n].get("built"))
        seconds = float(results[n].get("seconds") or 0)
        r = checks.get(n)
        if not isinstance(r, dict):
            reason = _phase_failure(imported, "Importing", timeout)
            ok = False
        else:
            ok = bool(r.get("ok"))
            reason = None if ok else key_line(str(r.get("output", "")))
            seconds += float(r.get("seconds") or 0)
        attempts[n] = IntegrationAttempt(candidate=f"{kit.source}:{n}", version=versions[n], step="import", ok=ok,
                                         reason=reason, seconds=round(seconds, 2), built_from_source=built)
    return attempts


@dataclass
class CallOutcome:
    """The call step of one pick. ``test`` is None when no test could be written (``reason`` says why)."""

    test: str | None
    ok: bool = False
    reason: str | None = None
    seconds: float = 0.0


async def _run_tests(sandbox: Sandbox, kit: Kit, tests: dict[str, str], round_: int) -> dict[str, CallOutcome]:
    smoke = sandbox.workdir / TOOLS / "smoke"
    smoke.mkdir(parents=True, exist_ok=True)
    paths = {}
    for n, code in tests.items():
        (smoke / file_name(n, kit.source)).write_text(code)
        paths[n] = f"/work/{TOOLS}/smoke/{file_name(n, kit.source)}"
    spec, out = f"smoke-spec-{round_}.json", f"smoke-{round_}.json"
    (sandbox.workdir / TOOLS / spec).write_text(json.dumps({"tests": paths}))
    limit = sandbox.limits.call_seconds
    timeout = limit * len(tests) + IMPORT_SLACK
    ran = await sandbox.run(kit.image, [*kit.smoke, f"/work/{TOOLS}/{spec}", f"/work/{TOOLS}/{out}", f"{limit:g}"],
                            network=False, timeout=timeout)
    results = _read(sandbox.workdir / TOOLS / out)
    outcomes = {}
    for n, code in tests.items():
        r = results.get(n)
        if not isinstance(r, dict):
            outcomes[n] = CallOutcome(code, False, _phase_failure(ran, "Running the smoke tests", timeout), ran.seconds)
        else:
            output = str(r.get("output", ""))
            outcomes[n] = CallOutcome(code, bool(r.get("ok")), None if r.get("ok") else output,
                                      float(r.get("seconds") or 0))
    return outcomes


async def call_picks(sandbox: Sandbox, kit: Kit, picks: list[tuple[str, str | None]],
                     writer: SmokeWriter) -> dict[str, CallOutcome]:
    """Write a smoke test for each (name, version), run them, regenerate the failures once and rerun.

    The returned ``reason`` of a failure is the key line of its output."""
    logs = sandbox.workdir / TOOLS / "smoke"
    versions = dict(picks)

    async def write(n: str, previous: str | None = None, output: str | None = None):
        return n, await writer.write(kit.source, n, versions[n], log=logs / f"{file_name(n, kit.source)}.log",
                                     previous=previous, output=output)

    outcomes: dict[str, CallOutcome] = {}
    tests: dict[str, str] = {}
    for n, (code, why) in await asyncio.gather(*(write(n) for n in versions)):
        if code is None:
            outcomes[n] = CallOutcome(None, reason=why)
        else:
            tests[n] = code
    if tests:
        first = await _run_tests(sandbox, kit, tests, 1)
        outcomes.update(first)
        failed = [n for n, o in first.items() if not o.ok]
        retried = {}
        for n, (code, _) in await asyncio.gather(*(write(n, first[n].test, first[n].reason) for n in failed)):
            if code is not None:
                retried[n] = code
        if retried:
            second = await _run_tests(sandbox, kit, retried, 2)
            for n, o in second.items():
                o.seconds += first[n].seconds
                outcomes[n] = o
    for o in outcomes.values():
        if o.test is not None and not o.ok:
            o.reason = key_line(o.reason or "") or "The smoke test failed with no output."
    return outcomes


NO_LLM = "Call test skipped: no LLM (install and import only)."


async def integrate_plan(plan: BuildPlan, sandbox: Sandbox, writer: SmokeWriter | None = None) -> BuildPlan:
    """Each `depend` pick installed, imported and (with a ``writer``) smoke-tested in the sandbox;
    results go into the plan.

    `vendor` picks are copied rather than installed (task 4.6), and `reference` picks are links, so
    they're marked skipped. A failed pick isn't replaced yet: that's the fallback loop (task 4.4).
    """
    kit = kit_for(plan.stack)
    targets = [cp for cp in plan.components if cp.pick and cp.pick.reuse_mode == ReuseMode.DEPEND]
    for cp in plan.components:
        if cp.pick and cp not in targets:
            cp.integration = Integration(status="skipped",
                                         note=f"{cp.pick.reuse_mode.value} picks aren't installed.")
    if not targets:
        return plan
    ensure = getattr(sandbox, "ensure_image", None)
    if ensure is not None:
        await ensure(kit.image)
    picks = [(cp.pick.candidate.name, cp.pick.candidate.latest_version) for cp in targets]  # type: ignore[union-attr]
    attempts = await check_picks(sandbox, kit, picks)
    calls: dict[str, CallOutcome] = {}
    if writer is not None:
        imported = [(n, v) for n, v in picks if attempts[n].ok]
        if imported:
            calls = await call_picks(sandbox, kit, imported, writer)
    for cp in targets:
        name = cp.pick.candidate.name  # type: ignore[union-attr]
        attempt = attempts[name]
        note = None
        if attempt.ok and writer is None:
            note = NO_LLM
        elif (call := calls.get(name)) is not None:
            if call.test is None:
                note = f"Call test skipped: {call.reason}"
            else:
                attempt = attempt.model_copy(update={
                    "step": "call", "ok": call.ok, "reason": None if call.ok else call.reason,
                    "seconds": round(attempt.seconds + call.seconds, 2), "smoke_test": call.test})
        cp.integration = Integration(status="passed" if attempt.ok else "failed", attempts=[attempt], note=note)
    return plan
