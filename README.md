# wheeling

<!-- mcp-name: io.github.KenaYoshiro/wheeling -->

> **Stop reinventing the wheel. Start wheeling.**

**Find maintained, licence-compatible open source to reuse before your AI agent writes it from scratch.**

Coding agents tend to write everything themselves. `wheeling` takes a project idea, breaks it into
components, searches GitHub, GitLab, Codeberg, PyPI, npm, crates.io, Go modules and Maven Central for
each one, and **checks licences and project health**. You get a plan of what to reuse, and *how*, and
what you really have to write. Then it **tests the picks in a sandbox** and starts the project for you.

![wheeling demo: a reuse plan for an invoicing SaaS, then a licence conflict caught](https://raw.githubusercontent.com/KenaYoshiro/wheeling/main/docs/demo.gif)

```
Your idea ─► Components ─► Search ─► Licence + health check ─► Plan ─► Sandbox test ─► New project
```

> Status: **beta (v0.5)**, [on PyPI](https://pypi.org/project/wheeling/), with a [docs site](https://kenayoshiro.github.io/wheeling/).
> Commands may still change before 1.0; see the [release plan](https://github.com/KenaYoshiro/wheeling/blob/main/docs/RELEASE_PLAN.md).
> The plan's JSON format is [stable and has a schema](https://github.com/KenaYoshiro/wheeling/blob/main/docs/formats.md).

**Contents:** [What you need](#what-you-need) · [With a coding agent](#use-it-with-a-coding-agent) ·
[In the terminal](#use-it-in-the-terminal) · [Reading a plan](#reading-a-plan) ·
[Choosing an LLM](#choosing-an-llm) · [Commands](#commands) · [More features](#more-features) ·
[Troubleshooting](#troubleshooting)

## Does it help?

We gave a coding agent 22 small projects, three times each, with and without wheeling:

| | Agent alone | Agent + wheeling |
|---|---|---|
| Projects with a licence conflict | 4 of 66 | **0 of 66** |
| Projects that work | 66 of 66 | 66 of 66 |
| Total cost | $1.17 | $1.17 |

So it kept GPL code out of projects that can't use it, at no extra cost, but didn't make the agent finish more of them. That's with
one small model (Claude Haiku 5.5) and easy tasks. [Method, limits and raw data](https://kenayoshiro.github.io/wheeling/benchmark/).

## What you need

| To… | You need |
|---|---|
| Make a plan | Python 3.11+. Nothing else if you list the components yourself. |
| Let wheeling split the idea for you | An LLM: [Claude, OpenAI or a local model](#choosing-an-llm). Not needed with a coding agent, which does this itself. |
| Test the picks (`integrate`, `init`) | [Docker](https://docs.docker.com/get-docker/) or Podman, running. |
| Avoid search limits (recommended) | A free [GitHub token](https://github.com/settings/personal-access-tokens) with no permissions, in `GITHUB_TOKEN`. |

| Stack | Plan | Test picks and start a project |
|---|---|---|
| Python, TypeScript, JavaScript | ✅ | ✅ |
| Rust, Go, Java, Kotlin | ✅ | not yet |
| Ruby, PHP, C#, Swift | repositories only | not yet |

## Use it with a coding agent

This is the easiest way: you describe the project, and the agent runs wheeling. No LLM key needed.

**1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then add wheeling to your agent.**

Claude Code:

```bash
claude mcp add wheeling -e GITHUB_TOKEN=$GITHUB_TOKEN -- uvx wheeling mcp
```

Cursor, Windsurf, Claude Desktop and most others, in their MCP settings file:

```json
{
  "mcpServers": {
    "wheeling": {
      "command": "uvx",
      "args": ["wheeling", "mcp"]
    }
  }
}
```

To raise GitHub's search limit there, add `"env": { "GITHUB_TOKEN": "your token" }` after `args`. If
you installed wheeling with pip, use `"command": "wheeling", "args": ["mcp"]`. Codex, Copilot and Gemini CLI need slightly
different settings (Codex also a longer tool timeout): see
[docs/agents.md](https://github.com/KenaYoshiro/wheeling/blob/main/docs/agents.md).

**2. Start Docker**, so the agent can test the picks. Without it you still get the plan.

**3. Ask for a project.** For example:

> Use wheeling to plan a self-hosted URL shortener with click analytics and QR codes, in Python. Then
> run integrate_plan with a smoke test you write for each pick, and show me the results.

**4. Change what you don't like**, in your own words:

> The QR code library doesn't fit. Use find_alternative to replace it, then integrate the plan again.

**5. Start the project.** The agent's answers name the plan's file. Create a project from it in the terminal:

```bash
uvx wheeling init ~/.cache/wheeling/plans/<plan>.json my-app
```

<details>
<summary>The tools the agent gets</summary>

| Tool | What it does |
|---|---|
| `build_reuse_plan` | Searches and checks candidates for each component. Returns a report and the path of the saved plan. |
| `integrate_plan` | Installs, imports and tests the picks in a container, and replaces the ones that fail. |
| `find_alternative` | Swaps a pick that doesn't fit for the next good candidate. |
| `third_party_notices` | Writes the licence notices file next to the plan. |
| `check_license`, `check_license_compatibility` | Answer licence questions on their own. |

The plan stays in a file (in `~/.cache/wheeling/plans`), and the agent passes its path from tool to tool.
A plan made with `wheeling plan` works too. wheeling is also in the
[official MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.KenaYoshiro/wheeling)
as `io.github.KenaYoshiro/wheeling`.

</details>

## Use it in the terminal

```bash
pip install "wheeling[all]"
export GITHUB_TOKEN=github_pat_...   # optional, raises GitHub's search limit
```

This walkthrough needs no LLM. It takes a few minutes the first time, mostly to download the sandbox image.

**1. Describe the project.** Save this as `parts.yaml`:

```yaml
idea: "A URL shortener with QR codes"
stack: python
components:
  - id: web
    name: Web API
    description: HTTP API that creates links and redirects visitors
    keywords: [web framework, rest api]
    suggested_packages: [fastapi, flask]
  - id: storage
    name: Database
    description: Store links and clicks
    keywords: [orm, database]
    suggested_packages: [sqlalchemy, peewee]
  - id: qr
    name: QR codes
    description: Make a QR code image for a link
    keywords: [qr code]
    suggested_packages: [qrcode, segno]
```

`suggested_packages` is optional but matters for Python: PyPI has no search, so wheeling checks the names
you suggest. With [an LLM](#choosing-an-llm) you can skip this file: `wheeling plan "A URL shortener with QR codes"`.

**2. Make the plan.** `--license` is the licence of *your* project:

```
$ wheeling plan --components parts.yaml --license MIT
COMPONENT  PICK        HOW     LICENCE
Web API    fastapi     depend  MIT
Database   SQLAlchemy  depend  MIT
QR codes   qrcode      depend  BSD-3-Clause

3/3 components reusable · 0 licence conflict(s) · wrote wheeling-plan.md and wheeling-plan.json
```

Read `wheeling-plan.md` for the reasons, alternatives and licence obligations. The other commands use
`wheeling-plan.json`.

**3. Test the picks** in a container (start Docker first). Nothing from a pick runs on your machine:

```
$ wheeling integrate wheeling-plan.json --no-llm
| Component | Pick | Result | Seconds |
|---|---|---|---|
| Web API | fastapi | ✅ installs and imports | 4.53 |
| Database | SQLAlchemy | ✅ installs and imports | 4.51 |
| QR codes | qrcode | ✅ installs and imports | 4.11 |
3 passed, 0 failed · wrote wheeling-plan.json
```

A pick that fails is replaced by the next good candidate. With an LLM, leave out `--no-llm`: each pick
also gets a small test of its main use.

**4. Swap a pick you don't like** (optional), using the component's `id`, then test again:

```
$ wheeling alternative wheeling-plan.json qr --reason "need SVG output without Pillow"
qr: segno (depend, BSD-3-Clause) instead of qrcode · wrote wheeling-plan.json. Run `wheeling integrate` to try it.

$ wheeling integrate wheeling-plan.json --no-llm
```

**5. Create the project:**

```
$ wheeling init wheeling-plan.json my-app --no-llm
Created my-app: 3 dependencies, 0 smoke test(s), 0 component(s) still to write (see its README.md).
```

`my-app` has a `pyproject.toml` (or `package.json`) with the picks, a stub file per component, the
`THIRD_PARTY_NOTICES.md` your licences ask for, the smoke tests if there are any, and a README with what's
left to write. Start there.

## Reading a plan

Each pick says **how** you may reuse it:

| How | Meaning |
|---|---|
| 📦 `depend` | Install it as a package. |
| 📁 `vendor` | Copy its source into your project, keeping its notices (`wheeling vendor add` does it). |
| 👀 `reference` | Read it for ideas only. Don't copy it: its licence, or its health, rules that out. |
| ⛔ `do-not-use` | Has a critical vulnerability with no fix, forbids this use, or looks like malware. |
| ✍️ write it | Nothing suitable was found. This part is yours to build. |

Also look for:
- **Licence compatibility:** a ❌ means two picks, or a pick and your licence, can't be combined. Resolve it before you ship.
- **Your licence obligations:** what you must do when you distribute the project, such as keeping copyright notices.
- **Search incomplete:** a site was busy or rate-limited, so better candidates may be missing. Run the plan again later.

## Choosing an LLM

Only the terminal needs one, to split an idea into components and to write smoke tests.

| LLM | What to set |
|---|---|
| Claude (default) | `export ANTHROPIC_API_KEY=...` |
| OpenAI | `export OPENAI_API_KEY=...`, then `--provider openai --model <name>` |
| Local or other servers (Ollama, LM Studio, vLLM, LiteLLM) | `--provider openai --model <name> --base-url <address>` |

```bash
wheeling plan "A Discord bot that summarises long threads" --stack python --license Apache-2.0

wheeling plan "A Discord bot that summarises long threads" --provider openai --model qwen3 \
  --base-url http://localhost:11434/v1        # Ollama
```

To avoid repeating the options, set `WHEELING_PROVIDER`, `WHEELING_MODEL` and `OPENAI_BASE_URL`.
To check or edit the components before searching, run `wheeling decompose "your idea" -o parts.json`, then
`wheeling plan --components parts.json`.

## Commands

| Command | What it does |
|---|---|
| `wheeling plan "idea"` | Find and check what to reuse |
| `wheeling integrate plan.json` | Test the picks in a container |
| `wheeling alternative plan.json <id>` | Swap one pick |
| `wheeling init plan.json <folder>` | Create a project from the plan |
| `wheeling notices plan.json` | Write `THIRD_PARTY_NOTICES.md` |
| `wheeling vendor add plan.json` / `vendor check` | Copy `vendor` picks with their notices / check them in CI |
| `wheeling license check` / `license compat` | Check one licence / several together |
| `wheeling policy check` | Check your `wheeling.toml` |
| `wheeling decompose "idea"` | Only split the idea into components |
| `wheeling cache clear` | Empty the 24-hour cache of search results |
| `wheeling cleanup` | Remove containers left by interrupted runs |
| `wheeling schema` | Print the JSON Schema of the plan format |
| `wheeling mcp` | Run the MCP server (your agent starts it) |

Add `--help` to any command for its options.

**In CI:** `wheeling plan` exits with code 2 on a licence conflict, and `wheeling vendor check` fails when a
vendored file has lost its licence header.

## More features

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
min_stars = 50                 # repositories below this are reference only (default 20)
min_monthly_downloads = 5000   # registry candidates below this are reference only
max_age_days = 540             # inactive for longer: reference only

[integration]                  # sandbox limits for `wheeling integrate` / `init`
install_seconds = 600
memory = "4g"
```

The rules apply to dependencies too, and the plan records which policy it used.
`wheeling policy check` validates the file: a typo or an unknown licence gives a clear error
rather than being ignored. Use `--policy FILE` for another file and `--no-policy` to ignore it.
See [examples/wheeling.toml](https://github.com/KenaYoshiro/wheeling/blob/main/examples/wheeling.toml).

### Third-party notices

```bash
wheeling notices wheeling-plan.json   # -> THIRD_PARTY_NOTICES.md
```

Most open-source licences ask you to ship their licence text and copyright notice, and
Apache-2.0 also asks for the project's NOTICE file. `wheeling notices` collects these for every
pick and every dependency in a plan, from the files in each repository. Where no licence file
is found it uses the standard SPDX text and lists the package under *Needs attention*, so you
know whose copyright line to add. `--no-dependencies` lists the picks only.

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

### How the sandbox works

Each container gets no environment variables or files of yours. It's offline while the picks are
imported and tested, and runs as a non-root user with memory, CPU and process limits (see
[ADR 002](https://github.com/KenaYoshiro/wheeling/blob/main/docs/adr/002-integration.md)). `WHEELING_CONTAINER=podman` uses Podman.

- **Smoke tests:** your LLM writes one short test per pick from the package's README, and rewrites it once
  if it fails. Passing tests are kept in the plan. `--keep` keeps the sandbox folder, including every
  prompt and answer.
- **Replacements:** a pick that fails any step is replaced by the next `depend` alternative, after the
  checks a pick gets, up to 3 per component. The plan records every attempt and why it failed. A
  component with nothing that works moves to "write it yourself".
- **Limits:** install 5 min, import and smoke test 30 s each, 2 GiB memory, 2 CPUs, 15 min per run. Change
  them in `wheeling.toml` under `[integration]`.
- **`wheeling init`** runs `wheeling integrate` first if needed. `--no-integrate` skips it (no Docker needed),
  and `--no-notices` skips fetching licence texts.

## Troubleshooting

| Problem | What to do |
|---|---|
| "'docker' isn't installed" or "not running" | Install [Docker](https://docs.docker.com/get-docker/) and start it. To skip the sandbox, use `wheeling init --no-integrate`. |
| "Set ANTHROPIC_API_KEY…" | [Choose an LLM](#choosing-an-llm), or list the components yourself with `--components`. |
| "Search incomplete" | Set `GITHUB_TOKEN` (and `GITLAB_TOKEN`, with the `read_api` scope, for GitLab) and run again later. Successful searches are cached for 24 hours. |
| "isn't a stack wheeling knows" | Use a name from [this table](#what-you-need), such as `--stack typescript`. |
| A Python component has no good picks | Add package names you know to `suggested_packages`. |
| Results look old | Add `--no-cache`, or run `wheeling cache clear`. |
| Your agent doesn't have the newest tools | `uvx` may be using an older copy: use `uvx wheeling@latest mcp` in its settings, then restart the agent. |

Something else? [Open an issue](https://github.com/KenaYoshiro/wheeling/issues).

## Why it's different

| | |
|---|---|
| 🧩 **Whole-idea decomposition** | Give it a full idea, not one feature at a time. You get a list of components and what's left to write. |
| ⚖️ **Licence checks built in** | Every candidate is checked against *your* project's licence and your own policy (allowed and banned licences), and every pick is checked against the others (e.g. Apache-2.0 + GPL-2.0-only conflict). Each pick's registry licence is compared with the LICENSE file in its repository, and the licences of its dependencies are checked too. See [licence policy](https://github.com/KenaYoshiro/wheeling/blob/main/docs/license-policy.md). |
| 🩺 **Health and security** | Archived, stale and low-adoption projects are flagged and downgraded, with your own minimums if you set them. A library that's simply finished (widely used, few open issues) or still getting commits isn't mistaken for abandoned. Each pick's latest version is checked for known vulnerabilities (OSV.dev); a critical one with no fix rules it out. |
| 📦 **Reuse mode** | Each pick is labelled **depend** (add as a package), **vendor** (copy, keeping notices) or **reference** (read only, don't copy). |
| 🛡️ **No invented packages** | Package names suggested by an LLM are checked against the registry; names that don't exist are dropped. |
| 🔌 **MCP + CLI** | Use it inside Claude Code, Cursor, Codex, etc., or from the terminal and CI. |

## Not to be confused with Python wheels

`wheeling` has nothing to do with Python's `.whl` package format. It's about not reinventing the
wheel: reusing existing open source instead of generating it again.

## How it works

See [docs/architecture.md](https://github.com/KenaYoshiro/wheeling/blob/main/docs/architecture.md). Each stage is a separate module that passes
JSON (Pydantic models in `src/wheeling/models.py`) to the next. You can swap in your own
decomposer, search provider or licence policy.

## ⚠️ Not legal advice

The licence checks are a conservative screening tool. When a licence string is ambiguous, they
assume the stricter reading. Always confirm licences in the source repository, and talk to a
lawyer about anything you ship commercially.

## Contributing

PRs welcome. See [CONTRIBUTING.md](https://github.com/KenaYoshiro/wheeling/blob/main/CONTRIBUTING.md). Good first issues: licence aliases,
new search providers, and benchmark ideas.

## Licence

[Apache-2.0](https://github.com/KenaYoshiro/wheeling/blob/main/LICENSE)
