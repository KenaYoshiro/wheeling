# Roadmap

Short checklist. For the detailed plan to 1.0 (tasks, acceptance criteria, effort, risks), see
[docs/RELEASE_PLAN.md](docs/RELEASE_PLAN.md).

## v0.1: Plan ✅
- [x] Decompose an idea (Claude, or a hand-written YAML file)
- [x] Search GitHub, npm; verify PyPI suggestions against the registry
- [x] Licence engine: SPDX normalisation, per-candidate verdicts, cross-pick compatibility
- [x] Health signals: archived, stale, adoption
- [x] Reuse mode: depend / vendor / reference
- [x] Markdown + JSON report, CLI, MCP server
- [x] Offline test suite

## v0.1.x: Go public ✅ (v0.1.1 and v0.1.2, December 2026)
- [x] On PyPI (`pip install wheeling`), released automatically from tags with Trusted Publishing
- [x] Listed in the official MCP Registry (`io.github.KenaYoshiro/wheeling`); runs with `uvx wheeling mcp`
- [x] Provider tests with recorded responses; coverage floor of 80% in CI
- [x] HTTP cache (24 h) and clear GitHub rate-limit handling
- [x] Plans flag failed searches ("Search incomplete") instead of hiding them
- [x] Demo GIF, CHANGELOG, SECURITY, Code of Conduct, issue and PR templates

## v0.2: Trust & licence depth ✅ (v0.2.0, December 2026)
- [x] Security advisories via OSV.dev (known vulnerabilities in the latest version)
- [x] Transitive licence check (each pick's dependency tree, via deps.dev)
- [x] Licence normaliser measured on 408 labelled strings plus two holdout reviews (100% / ~94% on unseen strings, 0 dangerous)
- [x] Handle `WITH` exceptions properly (Classpath, LLVM, GCC runtime)
- [x] Compare each pick's registry licence with its repository's LICENSE file
- [x] Generate `THIRD_PARTY_NOTICES.md` for picks and their dependencies
- [x] Tell "finished" packages (stable, rarely updated) apart from abandoned ones
- [x] Configurable policy file (`wheeling.toml`: allowed and banned licences, internal-only use, minimum stars and downloads, max age)
- [x] More decomposers (OpenAI-compatible, local models via Ollama)

## v0.3: More ecosystems ✅ (v0.3.0, December 2026)
- [x] crates.io (Rust)
- [x] Go modules
- [x] Maven Central (Java, Kotlin)
- [x] Contract tests every search provider must pass

## v0.4: Integrate ✅ (v0.4.0, December 2026)
- [x] GitLab and Codeberg repository search
- [x] Sandbox (container) to install picks and run smoke tests
- [x] On failure, try the next candidate (`find_alternative` loop)
- [x] Generate a project skeleton with chosen dependencies
- [x] Copy vendored code with licence headers and NOTICE files
- [x] Drive the whole loop from a coding agent (MCP)

## Later
- [ ] File-level licence scan of vendored code (ScanCode toolkit)

## v0.5 (beta) → v1.0
- [x] Frozen plan format: JSON Schema, `schema_version`, deprecation policy
- [x] Agent-vs-agent harness (`benchmark/compare.py`)
- [x] Agent-vs-agent results published (Claude Haiku 5.5)
- [x] Docs site live: https://kenayoshiro.github.io/wheeling/
- [ ] Harder benchmark tasks, and a stronger model: both arms solve all of today's
- [ ] Beta feedback
- [ ] External licence review

## Benchmark (ongoing)
- [x] Grow `benchmark/ideas.yaml` to 20+ ideas across stacks
- [x] Baseline: plain agent vs agent + wheeling (pass rate, tokens, time, licence errors)
- [ ] Publish results in the README at every release
