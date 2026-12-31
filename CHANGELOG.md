# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/). Before 1.0, minor versions may contain breaking
changes; each one is called out below.

## [Unreleased]

## [0.5.0] - 2026-12-31

First beta. In 132 benchmark runs with Claude Haiku 5.5, an agent alone put a GPL package into a project that can't use one in 4 of
66 runs; with wheeling, in none. Both solved every task at the same total cost. [Method and limits](docs/benchmark.md).

### Added
- The plan format is versioned and published (task 5.4): plans have a `schema_version` (1), and
  [`schema/v1/plan.json`](schema/v1/plan.json) is their JSON Schema, also printed by `wheeling schema`. Plans from
  earlier releases are version 1 and still load; a plan in a newer format is refused with advice to upgrade.
  [docs/formats.md](docs/formats.md) says what may change, and has the deprecation policy.
- The benchmark has 24 ideas in five languages (task 5.1), with GPL, AGPL, commercial and unlicensed traps, copyleft
  hidden in a dependency, a GPL project that may use GPL code, and parts nothing published covers.
- `benchmark/compare.py` (task 5.2) compares a coding agent with and without wheeling on 22 tasks: hidden checks,
  licence conflicts, cost, tokens and time. `--recheck` scores saved projects again.
- A docs site (task 5.5): quick start, MCP setup for Claude Code, Cursor, Codex, Copilot and Gemini CLI, configuration,
  licence policy, benchmark, FAQ.

### Changed
- `status`, `step` and `severity` in a plan only accept their documented values.

### Fixed
- npm search results that have nothing to do with a component are dropped. npm always answers with something: a scoring
  engine for an invented card game got a Lightning Network client as its pick. Found by the new benchmark ideas.
- Usable packages suggested for a component rank before search hits, and ruled-out ones no longer push the next ones
  down. Before, a repository to copy code from could beat them: `chart.js` lost because the two charting packages
  suggested before it are commercial, and the `commons-csv` package lost to its own repository.
- A repository found by searching is only picked to copy code from if its name and description have most of the words of
  the component's name. Agents asking for "SQLite persistence" got a database browser. The others are still listed to read.
- When PyPI's licence field only says "GPL", the version comes from the classifier if there's one (`Unidecode` is
  GPL-2.0-or-later, not GPL-3.0-only).
- The Zope Public License 2.0 and 2.1 (`waitress`, `zope.interface`) is known: permissive.

## [0.4.0] - 2026-12-30

From plan to working project (milestone M4): wheeling tests the picks in a sandbox, replaces the ones
that fail, copies vendored code with its notices, and creates the project. Coding agents can drive the
whole loop over MCP. Also GitLab and Codeberg search. Plans from 0.3 still load; `source` gains the
values `gitlab` and `codeberg`, and components an optional `integration` field.

Benchmark: 7 of 7 ideas pass with no licence errors, 15 of 15 Python and TypeScript picks install and
import, and 15 of 15 have a passing smoke test (measured on 2026-12-29).

### Breaking
- MCP: `third_party_notices` takes `plan` (a path, or the JSON as before) instead of `plan_json`. It writes
  the notices to a file next to the plan and returns that file's path and what needs attention, not the
  whole text.
- Repositories with fewer than 20 stars are now reference only, so some components may change to "write".
  Set `[health] min_stars` to keep them.

### Added
- GitLab (gitlab.com) and Codeberg repository search, next to GitHub's. Their repositories are
  vendor or reference picks, like GitHub's; forks, mirrors and archived repositories are left out.
  GitLab's licence comes from its own licence detection; set `GITLAB_TOKEN` to raise its anonymous
  limit. Codeberg's API reports no licence, so wheeling reads the LICENSE file.
- Licence files are recognised from their text (`wheeling.licenses.detect`): GPL, LGPL, AGPL,
  Apache, MPL, MIT, BSD, ISC and other common licences. Unsure means unknown.
- Vendored GitLab and Codeberg repositories get the same checks as GitHub ones: the dependencies in
  their manifest, and their licence and NOTICE files in `wheeling notices`.
- `wheeling integrate plan.json` (preview, task 4.2): installs each `depend` pick of a Python
  (uv) or TypeScript/JavaScript (npm) plan in a hardened Docker or Podman container, checks that
  it imports with the network off, and records the result in the plan's new optional
  `integration` field. Nothing from a pick runs on the host (ADR 002).
- Smoke tests in `wheeling integrate` (task 4.3): the LLM writes one small test of each pick's
  main use from its README; it runs in the sandbox with the network off and is rewritten once if
  it fails. Passing tests are saved in the plan (`smoke_test`). `--no-llm` skips them, and so
  does a missing API key. `benchmark/smoke.py` measures how many picks get a passing test.
  Measured on 2026-12-29: 15 of 15 final picks (weasyprint failed to import and was replaced
  by reportlab).
- Fallback loop in `wheeling integrate` (task 4.4): a pick that fails to install, import or pass
  its smoke test is replaced by the component's next `depend` alternative, verified first like a
  pick (repository licence, advisories, dependency licences, policy). Up to 3 alternatives per
  component and 15 minutes per run; replacements are installed next to the picks that already
  passed, so conflicts show. Every attempt stays in the plan. A component with nothing working
  becomes "write", and the plan's compatibility and obligations are recomputed.
  `wheeling integrate` gains `--policy` and `--no-policy`.
- `wheeling init plan.json <folder>` (task 4.5): a project skeleton from the plan. It writes
  `pyproject.toml` (hatchling) or `package.json` with the picks that passed integration, a stub
  module per component, the passing smoke tests in `tests/smoke/`, `THIRD_PARTY_NOTICES.md`, the
  plan, and a README of what's reused, what to vendor and what's still to write. It runs
  `wheeling integrate` first when the plan hasn't been through it (`--no-integrate` skips that).
- Vendoring (task 4.6): `wheeling vendor add plan.json` copies each `vendor` pick's source files
  (the stack's sources, without tests, docs, examples or build scripts; or `--include` globs) into
  `third_party/<name>/`, from the archive of a pinned commit on GitHub, GitLab or Codeberg, with
  the repository's LICENSE, COPYING and NOTICE files. The archive is read in memory, and links,
  absolute paths and `..` are refused. `third_party/vendor.lock.json` records the repository,
  commit, licence, and each file's SHA-256 and licence header lines. `wheeling vendor check` (for
  CI) fails when a vendored file lost its header or a package lost its licence file.
  `wheeling init` vendors too (`--no-vendor` skips it).
- MCP tools for the integration loop (task 4.7): `integrate_plan` (the sandbox loop, with smoke
  tests the agent writes itself, so no API key is needed) and `find_alternative` (swaps a pick
  that doesn't fit for the next suitable candidate, verified like a pick and searched again when
  the plan's alternatives run out; earlier attempts stay in the plan). The same swap on the
  command line: `wheeling alternative plan.json <component>`.
- MCP tools keep the plan in a file: `build_reuse_plan` returns its path with the report, and the
  other tools take that path, update the file and return a short summary. A whole plan was too long
  for agents to read or to send back.
- Hardening (task 4.8):
  - Ctrl-C, or an agent cancelling a tool call, stops and removes the running container.
  - Containers are labelled with their sandbox, host and process. Every integration run first
    removes what runs that died left behind (containers and temporary folders); `wheeling cleanup`
    does it by hand, and `--all` removes everything.
  - Sandbox limits can be set in `wheeling.toml` under `[integration]`.
  - Rootless Podman keeps sandbox files owned by the user (`--userns=keep-id`).
  - Clearer errors: Docker permission denied, base image download failing, missing or invalid
    plan files.
  - Docker or Podman is found in its usual macOS folders (such as `~/.docker/bin`) when it isn't on
    the PATH, as in an MCP server started by a desktop app.
  - CI runs the unit tests on macOS too. A new on-demand "Integration benchmark" workflow runs
    the benchmark's integration 10 times in a row and checks nothing is left behind.

### Changed
- Repositories with fewer than 20 stars are reference only: hardly anyone has vetted the code you'd
  copy. `[health] min_stars` in the policy file replaces this minimum, up or down.
- A repository found on more than one forge (usually a mirror) is listed once, and so is one a
  package in the results comes from, wherever it is hosted.
- The README is now a guide: setup for coding agents, a terminal walkthrough, how to read a plan, choosing
  an LLM, and troubleshooting.

### Security
- Hardly used projects whose description sends people to a download elsewhere (a common malware
  lure) are "do not use" and left out of the report.

### Fixed
- Stack names are recognised however they're written ("TypeScript (Node.js)", "Python 3.12",
  "golang"). They used to skip the package registry silently and return repositories in any language.
  A name wheeling doesn't know, or several languages at once, now gives a warning in the plan.
- npm repository links open in a browser (no more `git+https://…`).
- Without `ANTHROPIC_API_KEY`, `wheeling plan` and `wheeling decompose` say what to set instead of
  failing with a traceback.
- `integrate_plan` runs the smoke tests that passed before again, so the agent passes only new ones.
  A second run with one new test used to drop the other picks' smoke-test results.
- MCP tool errors the agent can act on (no Docker, unsupported stack, broken policy file, unknown
  component, invalid plan JSON) now reach the agent with their message instead of a generic
  "Error executing tool".
- A generated project's README no longer says to run smoke tests when it has none.

## [0.3.0] - 2026-12-08

More ecosystems (milestone M3): Rust (crates.io), Go modules and Java/Kotlin (Maven Central), each
with licences, advisories, dependency licences and notices, plus contract tests every search
provider must pass. Plans and the JSON format stay compatible; `source` gains the values
`crates`, `go` and `maven`. GitLab and Codeberg search moves to 0.3.1.

### Added
- crates.io provider for Rust projects (`--stack rust`): searches crates.io, verifies suggested
  crates, reads each crate's SPDX licence and recent downloads. Crates are `depend` picks in a Rust
  stack. Their known vulnerabilities come from OSV.dev (`crates.io` ecosystem) and their
  dependencies from crates.io's own list (normal, non-optional, direct only; deps.dev's cargo
  trees include dev-dependencies). GitHub repositories vendored into a Rust project are checked
  from their `Cargo.toml`. `wheeling notices` covers crates too.
- Rust benchmark idea (`rust-downloader`).
- Provider contract tests (`tests/test_provider_contract.py`): every search provider must return
  nothing (and say why in its issues) rather than crash when a request is refused, times out, gets
  a server error or rate limit, or isn't JSON; treat 404 as "doesn't exist"; skip stacks it doesn't
  serve without a request; and fill the fields the pipeline relies on.
- Go modules (`--stack go`). Go has no registry search, so GitHub's `language:Go` results whose
  `go.mod` names a module that proxy.golang.org serves become Go modules (`depend`); suggested
  module paths (`github.com/spf13/cobra`, `go.uber.org/zap`) are verified on the proxy. Licences
  come from deps.dev, else the repository; stars stand in for downloads, which Go doesn't publish.
  Dependencies are the modules the release's `go.mod` requires (since Go 1.17 that includes the
  indirect ones; older files are marked as possibly incomplete), with licences from deps.dev.
  Advisories use OSV's `Go` ecosystem. Go benchmark idea (`go-api`).
- Maven Central for Java and Kotlin projects (`--stack java`, `--stack kotlin`). Artifacts are
  found with Maven Central's search API (central.sonatype.com, falling back to search.maven.org)
  and suggested `groupId:artifactId` coordinates are verified. The latest stable release, licence
  and source repository come from deps.dev, else from Maven Central's `maven-metadata.xml` and
  the POM (following up to three parent POMs). Several POM licences are read as a choice (OR), as
  Maven's POM reference defines them. Maven publishes no download counts, so a search hit is kept
  only if its repository has at least 20 stars. Dependencies come from deps.dev's resolved tree;
  Maven projects vendored from GitHub are read from their `pom.xml` (Gradle builds aren't).
  Advisories use OSV's `Maven` ecosystem. Java benchmark idea (`java-reports`), with an AGPL trap
  (iText).

### Changed
- A GitHub repository is no longer listed alongside a package from the same search that comes
  from it (for example `clap-rs/clap` next to the `clap` crate): you'd install the package rather
  than copy its source.
- The GitHub and Go providers share one GitHub search request per component.

### Fixed
- A GPL licence with a linking exception (`GPL-2.0-only WITH Classpath-exception-2.0`, the JDK's
  own licence) no longer conflicts with Apache-2.0 in the combination check; you depend on it
  unchanged, so it leaves the other licences alone.
- Licence names: "GNU General Public License, version 2 (GPL2), with the classpath exception" keeps
  its exception, and the Bouncy Castle Licence is read as MIT (it is the MIT text).
- A deps.dev answer with no nodes and an error (an unresolved version) is no longer read as
  "no dependencies".
- Versions with build metadata containing a hyphen (`1.2.3+spec-1.1.0`) are no longer treated as
  pre-releases.

## [0.2.0] - 2026-12-07

Trust and licence depth (milestone M2): dependency licences, security advisories, repository
licence checks, third-party notices, a policy file, finished-vs-abandoned detection and an
OpenAI-compatible decomposer.

### Breaking (Python API only; the CLI, JSON output and MCP tools stay compatible)
- `build_plan(policy=…)` and `evaluate_candidate(policy=…)` take a `wheeling.policy.Policy`
  instead of a `TrustPolicy` (build one with `policy_from_dict` or `load_policy`).
- `wheeling.search.github.RepoLicenseLookup` is now `RepoLookup` (`license()` still exists).
- `plan_component()` takes `checks: Verifiers` instead of `repo_lookup` and `osv`.

### Added
- Licence dataset: 408 real licence strings from PyPI, npm, Maven, GitHub and crates.io with
  hand labels (`tests/data/licenses.csv`, see `benchmark/licenses/README.md`). A test reports
  the normaliser's accuracy and fails on regressions. Baseline: 48.3% acceptable, 1 dangerous
  error (`Apache-2.0 WITH Commons-Clause` read as plain Apache-2.0).
- ADR 001: deps.dev for dependency graphs, OSV.dev for advisories (`docs/adr/001-deps-dev.md`).
- `WITH` exceptions now count. Classpath and GCC Runtime exceptions allow depending on a GPL
  library; the Universal FOSS exception allows it for open-source projects; the LLVM exception
  removes the Apache-2.0 / GPL-2.0-only conflict.
- Holdout reviews of 533 more licence strings (`benchmark/licenses/holdout_*.csv`).
- Registry vs repository licence check (task 2.4). Each package pick's registry licence is compared
  with the LICENSE file GitHub detects in its repository:
  - A mismatch is a warning, and both licences apply until you check, so the pick may change.
  - A package with no licence metadata gets its repository's licence.
  - `--no-repo-check` turns the check off.
  - Plans show the result as `repo_license`.
- Security advisories (task 2.5). Each package pick's latest version is checked on OSV.dev:
  - A critical vulnerability with no fixed release makes it do-not-use, and the next candidate is picked.
  - Other high or critical ones lower its score and are listed.
  - The report gets a "Security advisories" section with severity, CVSS score and fixed versions.
  - Duplicate GHSA / PYSEC / CVE records are merged.
  - `--no-advisories` turns the check off.
  - Plans record `advisories` for each checked pick.
- Transitive licence check (task 2.6). Each package pick's dependency tree is read from deps.dev
  and every dependency's licence is checked against your project's licence:
  - A dependency your project can't depend on (GPL in an MIT project, say) makes the pick
    reference only, and the next candidate is picked.
  - Dependencies with no recognised licence are listed for you to check.
  - Recent releases often have no tree on deps.dev yet; the newest release that has one is used,
    and the plan says the result is approximate. With no tree at all, the registry's direct
    dependencies are checked instead.
  - Licences deps.dev can't classify (PyPI classifiers) are read from the registry.
  - Dependency licences join the combination check.
  - `--no-dependency-check` turns the check off. Plans record `dependencies` for each checked pick.
- `CNRI-Python` is classified as permissive.
- Policy file (task 2.8). `wheeling.toml`, or `[tool.wheeling]` in `pyproject.toml`, is found
  in the current folder (or given with `--policy`). It can:
  - allow or ban licences by SPDX id or pattern (`AGPL-*`), for picks and their dependencies
  - mark the project internal-only, which allows the GPL family (not AGPL)
  - set the default licence
  - enforce minimum stars, minimum downloads and a maximum age
  - `wheeling policy check` validates the file; mistakes give a clear error naming the setting,
    with a "did you mean" hint.
  - Plans record the policy they used (`policy`), and the report shows it. The MCP server
    applies a policy found in its working folder.
- Finished vs abandoned (task 2.9). A package with no release for two years is no longer
  automatically stale:
  - if its repository still gets commits, it's active;
  - if it's widely used and has few open issues, it's finished and can be picked;
  - otherwise it's stale, as before.
  - Packages whose repository is archived are now caught even when their last release is recent.
  - Plans record each candidate's `trust.status`.
  - On a benchmark of 31 labelled libraries (`benchmark/stability/`), correct verdicts go from
    22 to 31; a holdout of 12 scored 11.
- OpenAI-compatible decomposer (task 2.10). `--provider openai` uses OpenAI or any server with
  an OpenAI-compatible `/chat/completions` endpoint, including Ollama, LM Studio and vLLM
  (`--base-url` / `OPENAI_BASE_URL`), with no extra dependency. `--model` (or
  `WHEELING_MODEL`) names the model; `WHEELING_PROVIDER` sets the default provider. Unreachable
  servers, rejected keys and unusable answers give a clear error.
- GitHub repositories picked to vendor get the dependency check too. wheeling reads their
  manifest (pyproject.toml or requirements.txt; package.json). If the manifest names a published
  package that links back to the repository, that package's full tree is checked; otherwise the
  manifest's direct dependencies are. Repositories with only `setup.py` aren't checked yet.
- Third-party notices (task 2.7). `wheeling notices wheeling-plan.json` writes
  `THIRD_PARTY_NOTICES.md`, and the MCP server has a `third_party_notices` tool:
  - Includes the licence files, copyright lines and NOTICE files of every pick and dependency,
    read from each GitHub repository (one API request per repository).
  - If no licence file is found, the standard SPDX text is used and the package is listed under
    "Needs attention".
  - When GitHub's API limit is reached, common file names are tried directly.
  - Dependencies now record their source repository.
- Candidates have a `repository` field. PyPI repository links are found under any label (`Code`,
  `repository`, `Source`…) or taken from an issues/changelog link.

### Changed
- The repository check now uses GitHub's `/repos/{owner}/{repo}` instead of `/license`: the
  same single request also gives the archived flag, last push, stars and open issues. Each
  repository is fetched once per run.
- `wheeling plan --license` defaults to the policy file's licence, then MIT. The MCP tool's
  `target_license` works the same way.
- Licence normaliser rewritten (task 2.3). It now:
  - reads full SPDX expressions with nesting
  - reads Cargo's `MIT/Apache-2.0` and similar separators
  - recognises every SPDX id and licence name (bundled list, v3.29.0)
  - reads versions however they're spelled (`GPLv3+`, `Apache2`, `MPLv2.0`)
  - reads `SEE LICENSE IN …`, URLs and pasted licence texts

  Results:
  - Dataset accuracy: 48.3% → 100% acceptable. Dangerous errors: 1 → 0.
  - On strings it had never seen: about 94% acceptable, 0 dangerous.
- Unrecognised licences are reported as `LicenseRef-…` custom licences (still reference only)
  instead of the raw string.
- Licence exceptions are kept in the output (`GPL-2.0-only WITH Classpath-exception-2.0`) instead
  of being dropped. `WITH Commons-Clause` is read as `AND Commons-Clause`.

## [0.1.2] - 2026-12-07

### Added
- Plans now say when a search failed. A new `warnings` field in the JSON plan, a
  "Search incomplete" section in the Markdown report, and a note in the CLI summary list
  rate limits, timeouts and server errors, so an empty result is no longer mistaken for
  "nothing exists". MCP agents see the same section.
- `wheeling plan` prints a compact table of picks in the terminal.
- Demo GIF in the README (`docs/demo.tape` re-records it with vhs).
- Listed in the official MCP Registry as `io.github.KenaYoshiro/wheeling` (`server.json`).
  Releases now publish there automatically after PyPI.
- The MCP server reports its version to clients.

### Changed
- After GitHub reports a rate limit, the rest of the run skips GitHub until the limit resets
  instead of sending requests that would also fail.
- README quick start installs from PyPI.
- `mcp` is now a core dependency, so `uvx wheeling mcp` starts the MCP server with no extras.
  The `[mcp]` extra still works and installs nothing more.

## [0.1.1] - 2026-12-07

First public release on PyPI.

### Added
- On-disk HTTP cache (SQLite, 24 h). A second run of the same plan makes almost no network
  calls. New `--no-cache` flag, `WHEELING_NO_CACHE` and `WHEELING_CACHE_DIR` variables, and
  `wheeling cache clear` / `wheeling cache path` commands.
- Release workflow: pushing a `v*` tag runs the tests and publishes to PyPI with Trusted
  Publishing.
- Tests for the GitHub, PyPI and npm providers using recorded responses, plus CLI tests.
  CI now fails below 80% test coverage.
- CHANGELOG, SECURITY policy, Code of Conduct, and issue and pull request templates.

### Changed
- GitHub rate limits (403 and 429) now give a clear message with the wait time from
  `Retry-After` or `X-RateLimit-Reset`, and a hint to set `GITHUB_TOKEN`.
- Providers no longer crash on invalid JSON or unexpected response shapes; they skip the bad
  result and carry on.
- The User-Agent now includes the real package version.

## [0.1.0] - 2026-12-07

### Added
- Plan pipeline: decompose an idea (Claude, or a hand-written YAML file), search GitHub,
  PyPI and npm, check licences and project health, choose a reuse mode, write a Markdown and
  JSON plan.
- Licence engine: SPDX normalisation, per-candidate verdicts, cross-pick compatibility.
- `wheeling` CLI and MCP server.

[Unreleased]: https://github.com/KenaYoshiro/wheeling/compare/v0.5.0...HEAD
[0.5.0]: https://github.com/KenaYoshiro/wheeling/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/KenaYoshiro/wheeling/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/KenaYoshiro/wheeling/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/KenaYoshiro/wheeling/compare/v0.1.2...v0.2.0
[0.1.2]: https://github.com/KenaYoshiro/wheeling/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/KenaYoshiro/wheeling/releases/tag/v0.1.1
[0.1.0]: https://github.com/KenaYoshiro/wheeling/commit/6b827b4
