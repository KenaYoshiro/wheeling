# ADR 002: Integration loop: sandbox, smoke tests, limits and security

- **Status:** proposed (feedback welcome in the linked issue)
- **Date:** 2026-12-08
- **Task:** [4.1] in the [release plan](https://github.com/KenaYoshiro/wheeling/blob/main/docs/RELEASE_PLAN.md); shapes 4.2–4.8

## Context

Up to v0.3, wheeling only *reads*: registries, repositories, licence files. M4 goes from "here's a
plan" to "here's a working project skeleton using the picks". That means installing the picks
and running code that uses them, so wheeling starts executing **code nobody has reviewed**:

- the picks themselves and their dependencies (hundreds of packages for one plan);
- install-time code: npm `postinstall` scripts, Python build backends for packages without wheels;
- the smoke tests, which an LLM writes from each package's README.

Any of these can be malicious (typosquats, hijacked maintainer accounts) or just badly behaved
(fork bombs, filling the disk, phoning home). A developer running `wheeling integrate` has
credentials on their machine: SSH keys, cloud tokens, `GITHUB_TOKEN`. The design has to make
"wheeling ran a bad package" a non-event.

Scope for 1.0, per the release plan: **Python and TypeScript/JavaScript** projects. Other stacks
keep getting plans; integrating them says it isn't supported yet.

## Decision

### 1. Security model: nothing runs on the host

The rule everything else follows: **wheeling never executes a pick, its install scripts or a
generated test on the host.** On the host, wheeling only runs the container CLI and reads and
writes files in a fresh working folder.

- **No container runtime, no integration.** If Docker (or Podman, see 2) isn't available,
  `wheeling integrate` stops with a clear message saying how to install one. There is no
  "run on the host anyway" flag: an escape hatch would become the default in CI scripts.
- **No secrets in the sandbox.** The container gets a fixed, minimal environment. Host variables
  (`GITHUB_TOKEN`, `ANTHROPIC_API_KEY`, `AWS_*`, …) are never passed in. The LLM that writes
  smoke tests runs on the host side and only its *output* (a test file) goes in.
- **Mounted: one fresh folder, nothing else.** A new temporary directory per run holds the project
  and the tests. No home directory, no Docker socket, no SSH agent, no host caches.
- **Network only while installing.** Installing needs the registries; running tests doesn't. The
  test phase runs with networking off (`--network none`), so a package that phones home or
  downloads a second stage fails the smoke test, which is the right result.
- **Hardened containers.** Every container runs with: a non-root user, `--cap-drop ALL`,
  `--security-opt no-new-privileges`, a read-only root filesystem (writable `/work` mount and a
  small `/tmp` tmpfs), and limits on memory, CPU and processes (section 4). Containers carry a
  `wheeling=1` label so leftovers can always be found and removed (4.8).
- **Install scripts off where possible.** npm installs with `--ignore-scripts`. Python installs
  prefer wheels (`uv pip install --no-build` first); a pick that only ships an sdist is retried
  with builds allowed, still inside the sandbox, and the plan notes that it ran build code. A pick
  that needs its install script to work then fails the import test and is replaced (section 5),
  rather than getting scripts enabled.

What this does *not* protect against, stated so nobody assumes it does: container escapes through
kernel or runtime vulnerabilities (keep Docker updated; a VM-based sandbox such as E2B or gVisor
can come later), and a malicious package that behaves during the smoke test and does harm later
in the user's own project. wheeling lowers the chance of picking such a package (health, licence,
advisory checks); it can't prove a package is safe.

### 2. Sandbox: Docker first, behind a small interface

- **Docker first,** because it's what most developers and every GitHub Actions Linux runner have.
  wheeling calls the `docker` CLI (no Python SDK dependency). **Podman** works through the same
  commands: `WHEELING_CONTAINER=podman` picks it.
- **Images:** official slim images, pinned by digest in the code and updated with releases:
  Python with uv preinstalled (`ghcr.io/astral-sh/uv:python3.12-bookworm-slim`) and Node LTS
  (`node:22-bookworm-slim`). No custom image to build or host.
- **Interface:** a `Sandbox` protocol with `prepare(project)`, `install(...)`, `run(command,
  timeout)` and `close()`, returning exit code, output tail and duration. `DockerSandbox` is the
  only implementation in 0.4. A remote sandbox (E2B, or a microVM) can implement the same
  protocol later without touching the loop.
- **One sandbox per plan, two phases.** Phase 1 (network on) installs all picks into `/work`.
  Phase 2 (network off) runs the import checks and smoke tests against what phase 1 installed.
  Both are fresh `docker run --rm` containers sharing only the working folder.

### 3. What a smoke test is

A pick passes when three steps succeed in order. Each failure is recorded with its step.

| Step | Python | TypeScript / JavaScript |
|---|---|---|
| **install** | `uv pip install <name>==<version>` into a venv in `/work` | `npm install --ignore-scripts <name>@<version>` in `/work` |
| **import** | import every top-level module the distribution provides (found inside the sandbox with `importlib.metadata.packages_distributions()`, so no guessing names) | `node --input-type=module -e "await import('<name>')"` (works for ESM and CommonJS) |
| **call** | one generated test (`pytest`, ≤ 30 lines) making one documented call and checking its result | the same as an `.mjs` file run with `node --test` |

- **Generating the call test (4.3):** the LLM gets the package's name, version and README (and
  its examples folder when small), and is asked for one test of the main documented use, with no
  network access and no files outside `/tmp`. The prompt and output are logged in the run folder.
- **Without an LLM** (no API key, `--no-llm`, or a local model unavailable): install + import
  only, and the plan says the call step was skipped. This keeps integration usable offline and
  benchmarks reproducible.
- **A failing call test isn't automatically the package's fault**: the test may be wrong. The
  test is regenerated once with the failure output; if it fails again, the pick counts as failed
  at the call step. Install and import failures are never retried by regenerating.
- **Passing tests are kept** in the skeleton (`tests/smoke/`), so the user's CI keeps checking
  that the picks still work.

### 4. Limits

Defaults, all configurable in `wheeling.toml` under `[integration]`:

| Limit | Default | Why |
|---|---|---|
| Install phase, whole plan | 5 min | a cold `uv`/`npm` install of a 6-pick plan takes well under 1 min |
| One import check | 30 s | heavy imports (torch, pandas) take a few seconds |
| One call test | 30 s | a smoke test, not a test suite |
| Whole integration run | 15 min | includes fallbacks |
| Memory per container | 2 GiB | enough for scientific packages, small enough to stop runaways |
| CPUs | 2 | |
| Processes | 256 | stops fork bombs |
| Fallback attempts per component | 3 | then the component becomes "write it yourself" |

A timeout kills the container (`docker kill`), records the step as `timeout` and moves on.

### 5. Fallback loop (4.4)

When a pick fails any step, the next alternative from the plan whose licence allows the needed
reuse mode is tried, up to the attempt limit. Every attempt is recorded in the plan, so the user
sees why the final pick isn't the first one:

```json
"integration": {
  "status": "passed",
  "attempts": [
    {"candidate": "pypi:foo", "version": "2.1.0", "step": "import", "ok": false,
     "reason": "ModuleNotFoundError: No module named '_foo_native'", "seconds": 4.2},
    {"candidate": "pypi:bar", "version": "1.4.0", "step": "call", "ok": true, "seconds": 9.8}
  ]
}
```

This is a new optional field on each component plan; plans without it stay valid, so the JSON
format remains compatible. Only `depend` picks go through the loop in 0.4: `vendor` picks are
copied, not installed (4.6), and `reference` picks are links.

### 6. Commands and tools

- `wheeling integrate plan.json` runs the loop and writes the plan back with `integration` results.
- `wheeling init plan.json <dir>` (4.5) writes the skeleton: `pyproject.toml` or `package.json`
  with the passing picks, `tests/smoke/`, `THIRD_PARTY_NOTICES.md`, and a README listing what's
  still to write. It only runs integration if the plan hasn't been integrated yet.
- MCP (4.7): `integrate_plan` and `find_alternative`, which write the same JSON to the plan's file and return a
  summary (a whole plan is too long for an agent to read or send back).

### 7. Testing wheeling itself

- The loop is tested with a fake `Sandbox` that returns scripted results: no Docker needed, runs
  everywhere, covers fallbacks, timeouts and errors.
- Real-container tests are marked `@pytest.mark.docker` and skipped when no runtime is found. CI
  runs them on `ubuntu-latest`, which has Docker. They install and import every pick of the
  invoicing benchmark idea (the 4.2 "done when").
- 4.8 adds macOS runs (Docker Desktop or colima) and the "10 runs in a row, nothing left
  behind" check.

## Options considered

| Option | Why not (for now) |
|---|---|
| Run on the host in a virtualenv / temp `node_modules` | Install scripts and tests would run with the user's credentials and network. Fails the core rule. |
| E2B or another hosted sandbox first | Needs an account and API key, sends the project to a third party, and costs money per run. Good later option for users without Docker; the `Sandbox` protocol keeps the door open. |
| gVisor / Firecracker microVMs | Stronger isolation than containers, but Linux-only and much harder to install. Revisit if a container-escape risk becomes concrete. |
| Docker SDK for Python | A heavy dependency for a handful of commands; the CLI also gives Podman support for free. |
| One long-lived container per plan with network toggled | Possible (`docker network disconnect`), but a process started during install could keep running into the test phase. Two short containers sharing a folder give a clean boundary: nothing from phase 1 is alive in phase 2. |
| Custom wheeling image with tools preinstalled | One more artefact to build, sign and host; official images plus uv are enough. |

## Consequences

- Integration needs Docker or Podman. That's the price of the security rule, and it's said up
  front in the README and in the error message.
- First runs pull two base images (a few hundred MB together); later runs reuse them.
- Smoke-test quality depends on the LLM. The import step catches most broken picks without it;
  the benchmark (4.3) measures how often the call step adds something.
- The plan JSON grows an optional `integration` field per component. M5 freezes the schema, so
  this shape should settle during 0.4.

## Open questions for review

1. **sdist builds:** retry with builds allowed (proposed), or treat "no wheel" as a failure and
   move to the next candidate?
2. **Default limits:** are 2 GiB / 15 min sensible for a laptop? Too generous for CI?
3. **Kept smoke tests:** useful in the user's project, or noise they'll delete?
4. **Podman rootless** quirks (user namespaces and the mounted folder's ownership): worth
   supporting in 0.4, or Docker only until 4.8?
