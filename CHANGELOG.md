# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/). Before 1.0, minor versions may contain breaking
changes; each one is called out below.

## [Unreleased]

### Added
- Licence dataset: 408 real licence strings from PyPI, npm, Maven, GitHub and crates.io with
  hand labels (`tests/data/licenses.csv`, see `benchmark/licenses/README.md`). A test reports
  the normaliser's accuracy and fails on regressions. Baseline: 48.3% acceptable, 1 dangerous
  error (`Apache-2.0 WITH Commons-Clause` read as plain Apache-2.0).
- ADR 001: deps.dev for dependency graphs, OSV.dev for advisories (`docs/adr/001-deps-dev.md`).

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

[Unreleased]: https://github.com/KenaYoshiro/wheeling/compare/v0.1.2...HEAD
[0.1.2]: https://github.com/KenaYoshiro/wheeling/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/KenaYoshiro/wheeling/releases/tag/v0.1.1
[0.1.0]: https://github.com/KenaYoshiro/wheeling/commit/6b827b4
