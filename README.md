# wheeling

<!-- mcp-name: io.github.KenaYoshiro/wheeling -->

> **Stop reinventing the wheel. Start wheeling.**

**Find maintained, licence-compatible open source to reuse before your AI agent writes it from scratch.**

Coding agents tend to write everything themselves. `wheeling` takes a project idea, breaks it
into components, searches GitHub, GitLab, Codeberg, PyPI, npm, crates.io, Go modules and Maven Central for each one, **checks licences and project
health**, and tells you what to reuse (and *how*) and what you actually have to write.

![wheeling demo: a reuse plan for an invoicing SaaS, then a licence conflict caught](https://raw.githubusercontent.com/KenaYoshiro/wheeling/main/docs/demo.gif)

```
Your idea ─► Decompose ─► Search ─► Licence + health check ─► Reuse mode ─► Build plan
                                                                           (+ integrate, v0.4)
```

> Status: **pre-alpha (v0.3)**, [on PyPI](https://pypi.org/project/wheeling/). The plan stage works; automatic integration is on the [roadmap](ROADMAP.md).
> The full path to 1.0 is in the [release plan](docs/RELEASE_PLAN.md).

### Not to be confused with Python wheels

`wheeling` has nothing to do with Python's `.whl` package format. It's about not reinventing the
wheel: reusing existing open source instead of generating it again.

## Why it's different

| | |
|---|---|
| 🧩 **Whole-idea decomposition** | Give it a full idea, not one feature at a time. You get a list of components and what's left to write. |
| ⚖️ **Licence checks built in** | Every candidate is checked against *your* project's licence and your own policy (allowed and banned licences), and every pick is checked against the others (e.g. Apache-2.0 + GPL-2.0-only conflict). Each pick's registry licence is compared with the LICENSE file in its repository, and the licences of its dependencies are checked too. See [licence policy](docs/license-policy.md). |
| 🩺 **Health and security** | Archived, stale and low-adoption projects are flagged and downgraded, with your own minimums if you set them. A library that's simply finished (widely used, few open issues) or still getting commits isn't mistaken for abandoned. Each pick's latest version is checked for known vulnerabilities (OSV.dev); a critical one with no fix rules it out. |
| 📦 **Reuse mode** | Each pick is labelled **depend** (add as a package), **vendor** (copy, keeping notices) or **reference** (read only, don't copy). |
| 🛡️ **No invented packages** | Package names suggested by an LLM are checked against the registry; names that don't exist are dropped. |
| 🔌 **MCP + CLI** | Use it inside Claude Code, Cursor, Codex, etc., or from the terminal and CI. |

## Quick start

```bash
pip install "wheeling[all]"       # or just `wheeling`: no Claude SDK, the OpenAI-compatible provider still works
export GITHUB_TOKEN=github_pat_...  # optional: raises GitHub search limits (no permissions needed)
export GITLAB_TOKEN=glpat-...       # optional: raises GitLab's limit (read_api scope)

# No LLM needed: use a hand-written component list
# (examples/invoicing-saas.yaml is in this repo)
wheeling plan --components examples/invoicing-saas.yaml --license MIT
# -> a table of picks in the terminal, plus wheeling-plan.md (report) and wheeling-plan.json

# Let Claude decompose the idea (needs ANTHROPIC_API_KEY)
wheeling plan "A Discord bot that summarises long threads" --stack python --license Apache-2.0

# …or any OpenAI-compatible model: OpenAI (OPENAI_API_KEY), or a local one with Ollama
wheeling plan "A Discord bot that summarises long threads" --provider openai --model qwen3 \
  --base-url http://localhost:11434/v1
```

`--provider`, `--model` and `--base-url` can also be set with `WHEELING_PROVIDER`, `WHEELING_MODEL`
and `OPENAI_BASE_URL`. LM Studio, vLLM, LiteLLM and other servers with an OpenAI-compatible
`/chat/completions` endpoint work the same way as Ollama.

`wheeling plan` exits with code **2** when it finds a licence conflict, so you can use it in CI.
If a search fails (for example GitHub's rate limit), the plan says so in a *Search incomplete*
section instead of quietly showing fewer results.

API responses are cached on disk for 24 hours, so a second run of the same plan is fast and
doesn't eat into GitHub's rate limit. Use `--no-cache` (or `WHEELING_NO_CACHE=1`) to skip it,
`wheeling cache clear` to empty it, and `WHEELING_CACHE_DIR` to move it.

### Your organisation's rules (`wheeling.toml`)

Put a `wheeling.toml` in your project (or a `[tool.wheeling]` table in `pyproject.toml`) and
`wheeling plan` applies it:

```toml
[project]
license = "MIT"           # used when you don't pass --license
internal_only = false     # true = never distributed: GPL may be used (AGPL still may not)

[licenses]
allow = ["MIT", "BSD-*", "Apache-2.0"]   # optional: anything else is reference only
deny = ["AGPL-*", "SSPL-1.0"]            # never depend on or copy these

[health]
min_stars = 50                 # GitHub candidates below this are reference only
min_monthly_downloads = 5000   # registry candidates below this are reference only
max_age_days = 540             # inactive for longer: reference only

[integration]                  # sandbox limits for `wheeling integrate` / `init`
install_seconds = 600
memory = "4g"
```

The rules apply to dependencies too, and the plan records which policy it used.
`wheeling policy check` validates the file: a typo or an unknown licence gives a clear error
rather than being ignored. Use `--policy FILE` for another file and `--no-policy` to ignore it.
See [examples/wheeling.toml](examples/wheeling.toml).

### Third-party notices

```bash
wheeling notices wheeling-plan.json   # -> THIRD_PARTY_NOTICES.md
```

Most open-source licences ask you to ship their licence text and copyright notice, and
Apache-2.0 also asks for the project's NOTICE file. `wheeling notices` collects these for every
pick and every dependency in a plan, from the files in each repository. Where no licence file
is found it uses the standard SPDX text and lists the package under *Needs attention*, so you
know whose copyright line to add. `--no-dependencies` lists the picks only.

### Try the picks in a sandbox (preview)

```bash
wheeling integrate wheeling-plan.json   # needs Docker or Podman
```

Installs every `depend` pick of a Python or TypeScript plan in a container, checks that it
imports, then runs a small test of its main use and records the results in the plan. Nothing
from a pick runs on your machine: the container gets no environment variables or files of yours,
is offline while the picks are imported and tested, and runs as a non-root user with memory, CPU
and process limits (see [ADR 002](docs/adr/002-integration.md)). `WHEELING_CONTAINER=podman`
uses Podman.

Limits (install 5 min, import and smoke test 30 s each, 2 GiB memory, 2 CPUs, 3 fallbacks per
component, 15 min per run) can be changed in `wheeling.toml` under `[integration]`. Ctrl-C stops
the running container. Containers and temporary folders left by a run that was killed are removed
by the next run, or by `wheeling cleanup`.

The test (one pytest function, or a `node:test` file) is written by the same LLM as `wheeling
plan` (`--provider`, `--model`, `--base-url`), from the package's README. If it fails, it's
rewritten once using the error, since the test may be what's wrong. Passing tests are kept in
the plan. Without an LLM, or with `--no-llm`, the picks are only installed and imported;
`--keep` keeps the sandbox folder, including every prompt and answer.

A pick that fails any step is replaced by the component's next `depend` alternative, after the
checks a pick gets (repository licence, advisories, dependency licences, your policy file), up to
3 alternatives per component. Every attempt is recorded in the plan with the reason it failed. A
component with nothing that works moves to "write it yourself", and the plan's licence summary is
updated to match the final picks.

### Start the project from the plan (preview)

```bash
wheeling init wheeling-plan.json my-app   # runs `wheeling integrate` first if needed
```

Creates the project:
- `pyproject.toml` or `package.json` with the picks that passed in the sandbox
- a stub module per component saying what it reuses or what's still to write
- the passing smoke tests in `tests/smoke/`, so your CI keeps checking the picks
- `THIRD_PARTY_NOTICES.md`
- a README listing what's reused and what's left to write

`--no-integrate` skips the sandbox (no Docker needed) and uses the picks as planned, without smoke
tests. `--no-notices` works offline.

### Vendor code with its notices

```bash
wheeling vendor add wheeling-plan.json    # `wheeling init` does this too
wheeling vendor check                     # in CI: vendored files keep their licence headers
```

Copies each `vendor` pick's source files into `third_party/<name>/`, pinned to a commit, along
with the repository's LICENSE, COPYING and NOTICE files. Tests, docs, examples and build scripts
are left out; `--only <component> --include 'src/pkg/*.py'` picks exact files. Files are copied
byte for byte from the downloaded archive and nothing in it is run.
`third_party/vendor.lock.json` records the repository, the commit, and each file's hash and
licence header. `wheeling vendor check` fails if a file has lost its header or a package has lost
its licence file.

### Licence checks on their own

```bash
wheeling license check "GPL-3.0" --target MIT
wheeling license check "MIT OR Apache-2.0" --target GPL-2.0-only
wheeling license compat Apache-2.0 GPL-2.0-only --target GPL-2.0-only
```

### Use from a coding agent (MCP)

wheeling is listed in the [official MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.KenaYoshiro/wheeling)
as `io.github.KenaYoshiro/wheeling`. With [uv](https://docs.astral.sh/uv/) installed, no separate
install step is needed:

```bash
claude mcp add wheeling -e GITHUB_TOKEN=$GITHUB_TOKEN -- uvx wheeling mcp
```

Or in any MCP client config (Cursor, Windsurf, Claude Desktop…):

```json
{
  "mcpServers": {
    "wheeling": {
      "command": "uvx",
      "args": ["wheeling", "mcp"],
      "env": { "GITHUB_TOKEN": "optional, raises GitHub search limits" }
    }
  }
}
```

Already installed with pip? Use `"command": "wheeling", "args": ["mcp"]` instead.

The plan stays in a file (in `~/.cache/wheeling/plans`): `build_reuse_plan` returns a report and the
file's path, and the agent passes that path to the other tools, which update the file and return a
short summary. `third_party_notices` writes its file next to the plan. A plan written by
`wheeling plan` works too.

Tools: `build_reuse_plan`, `integrate_plan`, `find_alternative`, `third_party_notices`,
`check_license`, `check_license_compatibility`. The agent handles the decomposition itself, so the
MCP server needs no API key.

With `integrate_plan`, the agent passes a short smoke test for each pick, written by itself.
wheeling installs, imports and tests the picks in a container (Docker or Podman) and replaces any
that fail. `find_alternative` swaps a pick that doesn't fit the job, checked like any pick; then
`integrate_plan` runs again. On the command line, the same swap is
`wheeling alternative plan.json <component> --reason "..."`.

## Example output

```
$ wheeling plan --components examples/invoicing-saas.yaml --license MIT
COMPONENT              PICK          HOW     LICENCE
Web API framework      fastapi       depend  MIT
User authentication    PyJWT         depend  MIT
PDF invoice rendering  weasyprint    depend  BSD-3-Clause
Transactional email    fastapi-mail  depend  MIT
Background jobs        rq            depend  BSD-2-Clause
Payment links          stripe        depend  MIT

6/6 components reusable · 0 licence conflict(s) · wrote wheeling-plan.md and wheeling-plan.json
```

The Markdown report adds health signals (downloads, stars, last activity), security advisories,
the licences of each pick's dependencies, alternatives, projects to read but not copy, and the licence obligations you take on.

## How it works

See [docs/architecture.md](docs/architecture.md). Each stage is a separate module that passes
JSON (Pydantic models in `src/wheeling/models.py`) to the next. You can swap in your own
decomposer, search provider or licence policy.

## ⚠️ Not legal advice

The licence checks are a conservative screening tool. When a licence string is ambiguous, they
assume the stricter reading. Always confirm licences in the source repository, and talk to a
lawyer about anything you ship commercially.

## Contributing

PRs welcome. See [CONTRIBUTING.md](CONTRIBUTING.md). Good first issues: licence aliases,
new search providers (crates.io, Go, Maven), and benchmark ideas.

## Licence

[Apache-2.0](LICENSE)
