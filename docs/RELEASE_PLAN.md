# Release plan: v0.1 → v1.0

This document explains **what we have to do from now until the 1.0 release**, in what order,
and how we know each step is done. [`ROADMAP.md`](../ROADMAP.md) is the short checklist; this is
the detailed version.

**Assumptions:** one maintainer working part-time (about 8–10 hours a week). Effort is given in
*part-time weeks*. With more contributors, the milestones after M1 can overlap.

| Milestone | Version | Theme | Effort | Cumulative |
|---|---|---|---|---|
| ✅ M0 | v0.1.0 | Plan pipeline, licence engine, CLI, MCP | done | — |
| ✅ M1 | v0.1.1–v0.1.2 | Go public | done | 2 wk |
| ✅ M2 | v0.2.0 | Trust & licence depth | done | 8 wk |
| ✅ M3 | v0.3.0 | More ecosystems | done (3.4 in v0.4.0) | 11 wk |
| ✅ M4 | v0.4.0 | Integration loop | done | 19 wk |
| M5 | v0.5 (beta) | Benchmark, stable formats, docs | 4 wk | 23 wk |
| M6 | v1.0 | Release candidate & launch | 3 wk | 26 wk |

About **6 months part-time**. Add 20–30% buffer for real life.

---

## What "1.0" means

We release 1.0 when **all** of these are true:

1. **Stable interfaces.** The JSON plan format has a published JSON Schema (`schema/v1`). The CLI
   commands and flags and the MCP tool names and parameters are frozen. Breaking changes after
   1.0 need a major version.
2. **Licence engine accuracy.** On a labelled set of at least 300 real licence strings from
   GitHub, PyPI, npm, crates.io and Maven, wheeling gets **≥ 98%** right, and **0** cases where a
   copyleft or no-licence project is marked *depend* or *vendor* for an incompatible target.
3. **Dependency licences.** Every pick's dependency tree (direct and transitive) is checked.
4. **Security.** Every pick is checked for known vulnerabilities.
5. **Ecosystems.** At least 5 sources work: GitHub, PyPI, npm, crates.io, plus Go or Maven.
6. **Integration.** For Python and TypeScript, wheeling can install the picks in a sandbox,
   smoke-test them, and fall back to the next candidate on failure.
7. **Proven value.** A published benchmark of 20+ ideas shows agent + wheeling against a plain
   agent on pass rate, tokens, time and licence errors.
8. **Docs.** There is a docs site with quick start, MCP setup for the main agents, the licence
   policy, and the configuration reference.
9. **Hygiene.** CI is green on Python 3.11–3.13, test coverage is at least 85%, every release has
   a changelog entry, and SECURITY.md is in place.

---

## M1 · v0.1.x: Go public (2 weeks)

Goal: a real, installable project that other people can try.

> **Status: done** (v0.1.1 and v0.1.2, 2026-12-07). Notes from doing it:
> - The live GitHub test (1.2) found that a rate-limited run still reported every component as
>   covered. Plans now carry `warnings` and show a "Search incomplete" section.
> - Smithery was dropped from 1.7: it was acquired by Arcade.dev in August 2026 and its future
>   as an open directory is unclear. Revisit later; wheeling runs locally, so Smithery's hosting
>   isn't needed. Glama and mcpservers.org submissions are awaiting review.
> - For the MCP Registry, `mcp` became a core dependency so `uvx wheeling mcp` works as the
>   registry launches it. Releases publish to the registry automatically after PyPI.

| # | Task | Details | Done when | Depends on | Effort |
|---|---|---|---|---|---|
| 1.1 | Claim the name | Name chosen: **wheeling** (free on PyPI as of Dec 2026; npm has an unrelated inactive package, so use the `@wheeling` scope there later). Create the GitHub repo/org, reserve the PyPI name with the first release, optionally get a domain. Replace `YOUR_USER` / `YOUR NAME` placeholders. | GitHub repo exists; PyPI name claimed; no placeholders left. | — | 0.5 d |
| 1.2 | Live-test GitHub search | It couldn't be tested from the build sandbox. Run with and without `GITHUB_TOKEN`; handle 403, 422 and rate-limit headers (`X-RateLimit-Remaining`, `Retry-After`). | `examples/invoicing-saas.yaml` returns GitHub results; rate-limit errors give a clear message. | 1.1 | 1 d |
| 1.3 | Provider tests with mocks | Use `respx` with recorded responses for GitHub, PyPI and npm, including 404, 403, timeouts and odd licence fields. | Each provider has ≥ 5 tests; coverage ≥ 80%. | 1.2 | 1.5 d |
| 1.4 | HTTP cache | Use a SQLite cache (e.g. `hishel`) with a TTL of about 24 h. It cuts rate-limit problems and speeds up benchmark runs. | A second run of the same plan makes almost no network calls. | — | 1 d |
| 1.5 | Repo hygiene | Add CHANGELOG.md (Keep a Changelog), SECURITY.md, CODE_OF_CONDUCT.md (link to Contributor Covenant), and PR and issue templates. | Files present; GitHub "community standards" page is all green. | — | 0.5 d |
| 1.6 | Release automation | Add a GitHub Actions workflow that builds on tag `v*` and publishes to PyPI with **Trusted Publishing** (no tokens stored). | Pushing tag `v0.1.1` publishes to PyPI automatically. | 1.1 | 0.5 d |
| 1.7 | MCP listings | Publish to the official MCP Registry, then Glama and mcpservers.org. (Smithery dropped, see status note.) | Listed, with an install snippet that works. | 1.6 | 0.5 d |
| 1.8 | README demo | Record a 30–60 s terminal GIF (`vhs` or asciinema): idea in, plan out, licence conflict caught. | GIF at the top of the README. | 1.2 | 0.5 d |

**Release:** tag `v0.1.1` and post a short "early preview" note (see Launch plan).

---

## M2 · v0.2: Trust & licence depth (6 weeks)

Goal: make the licence and safety checks good enough that people rely on them. This is the core
of what makes the project stand out, so it comes before integration.

> **Status: done** (v0.2.0, 2026-12-07). Notes from doing it:
> - deps.dev (2.1, ADR 001) was adopted for dependency trees only. Its trees lag releases by about
>   four weeks, so 2.6 searches back for the newest resolved release and marks it approximate.
> - OSV's batch endpoint returns ids only; 2.5 uses `/v1/query`, which returns full records.
> - The licence normaliser went from 48% to 100% on the dataset and ~94% on unseen strings, with
>   no dangerous errors (2.2, 2.3).
> - 2.9 found that PyPI packages with archived repositories were never caught; the repository
>   check now reads `/repos/{owner}/{repo}`, which gives the licence and activity in one request.
> - Repositories picked to vendor are checked through their manifest (pyproject.toml,
>   requirements.txt, package.json). Open: repositories with only `setup.py` aren't.

| # | Task | Details | Done when | Depends on | Effort |
|---|---|---|---|---|---|
| 2.1 | **Spike: deps.dev API** | Google's deps.dev gives licences, advisories and dependency graphs for npm, PyPI, Go, Maven, Cargo and NuGet in one API. It could replace several items below. Spend 2 days evaluating its coverage and accuracy. | Written decision in `docs/adr/001-deps-dev.md`: adopt, partial or no. | — | 2 d |
| 2.2 | Labelled licence dataset | Collect 300+ real licence strings from all sources. Label each by hand with the correct SPDX id and category. This becomes the accuracy benchmark for the 1.0 criteria. | `tests/data/licenses.csv` plus a test that reports accuracy; baseline recorded. | — | 3 d |
| 2.3 | Fix normaliser gaps | Use 2.2 to find misreads; add aliases; handle `WITH` exceptions properly (Classpath, LLVM, GCC runtime, Autoconf). | ≥ 98% accuracy on the dataset; 0 dangerous errors. | 2.2 | 3 d |
| 2.4 | Registry vs repo licence check | Packages sometimes declare a different licence than their repo's LICENSE file. Fetch both and flag mismatches. | Mismatch shows as a warning in the plan; tested. | 1.2 | 1.5 d |
| 2.5 | Security advisories | Check each pick's latest version against OSV.dev (or deps.dev from 2.1). Flag known vulnerabilities by severity; mark critical, unfixed ones `do-not-use`. | Plan shows advisories; a deliberately vulnerable old version is caught in tests. | 2.1 | 2 d |
| 2.6 | **Transitive licence check** | Resolve each pick's dependency tree: deps.dev if adopted; otherwise read `requires_dist` (PyPI) and `dependencies` (npm) recursively, with a depth limit. Run every dependency through the licence engine and the combination check. | A pick with a GPL dependency is flagged for an MIT project; test fixtures cover it. | 2.1, 2.3 | 5 d |
| 2.7 | THIRD_PARTY_NOTICES generator | `wheeling notices` writes a notices file with each pick's (and dependency's) licence text and copyright. | File generated for the invoicing example; includes Apache NOTICE content where present. | 2.6 | 2 d |
| 2.8 | Policy file | Add `wheeling.toml` for banned or allowed licences, minimum stars and downloads, maximum age, and an "allow internal-only GPL use" switch, documented. | Policy changes the plan; invalid config gives a clear error. | — | 2 d |
| 2.9 | Finished vs abandoned | Small, stable libraries (e.g. `qrcode`) look "stale". Use issue/PR activity, open-issue ratio and downloads to tell them apart. | Benchmark libraries known to be stable aren't downgraded; archived ones still are. | 1.2 | 2 d |
| 2.10 | More AI providers | Add an OpenAI-compatible decomposer (which also covers Ollama and local models) behind the `Decomposer` interface. | `--provider openai` works; documented. | — | 1 d |

**Release:** tag `v0.2.0`. This is the "licence-aware reuse" story worth announcing properly.

---

## M3 · v0.3: More ecosystems (3 weeks)

> **Status: done** (v0.3.0, 2026-12-08; 3.4 in v0.4.0). Notes from doing it:
> - deps.dev covers each ecosystem differently: full trees for Maven; cargo trees that include
>   dev-dependencies (so crates.io's own list is used); nothing for Go (so the release's go.mod is
>   read). Licences and source repositories come from it for all three.
> - Neither Go nor Maven Central publishes download counts; stars stand in for adoption.
> - Maven Central's search matches names only, lags the repository and has servers that hang, so
>   suggested coordinates carry most of the weight and central.sonatype.com is tried first.
> - Fixes that apply everywhere: a GitHub repository is dropped when a package in the results
>   comes from it, and GPL with a linking exception (Classpath) no longer conflicts with Apache-2.0.

| # | Task | Details | Done when | Depends on | Effort |
|---|---|---|---|---|---|
| ✅ 3.1 | crates.io provider | Has a search API; licence is an SPDX expression. | Rust benchmark idea passes. Done: `rust-downloader` passes 5/5; dependencies come from crates.io's own list, because deps.dev's cargo trees include dev-dependencies. | — | 2 d |
| ✅ 3.2 | Go provider | No official search: use GitHub search with `language:Go` plus proxy.golang.org / deps.dev for verification. | Go benchmark idea passes. Done: `go-api` passes 5/5. deps.dev has no Go dependency graphs, so the release's go.mod is read (it also lists modules only the module's own tests use). | 2.1 | 2 d |
| ✅ 3.3 | Maven Central provider | Use the `search.maven.org` API; licences come from the POM. | Java benchmark idea passes. Done: `java-reports` passes 5/5 and avoids AGPL iText. Maven's search matches names only and knows nothing about popularity, so suggested coordinates carry most of the weight; deps.dev supplies versions, licences and repositories. | — | 2 d |
| ✅ 3.4 | GitLab + Codeberg (v0.4.0) | Repo search on both forges. | Results appear alongside GitHub; deduplicated. Done: both providers pass the contract tests; a repository found on two forges, or that a package in the results comes from, is kept once. GitLab names most licences itself; Codeberg's API names none, so wheeling recognises the LICENSE file's text (22 common licences, checked against the SPDX texts). Manifests and licence files of vendored GitLab and Codeberg repositories are read too. Codeberg's API turned every search away while this was built (its website search worked), so its live results are still unseen. | — | 2 d |
| ✅ 3.5 | Provider contract tests | One shared test suite every provider must pass (never raises, fills required fields, handles 404). | All providers pass. Done: `tests/test_provider_contract.py` runs all six providers through a working scenario and five failure modes (refused, timeout, 500, 429, not JSON) plus 404; deliberately broken providers fail it. GitLab and Codeberg joined it with 3.4. | 3.1–3.4 | 1 d |

**Release:** tag `v0.3.0`.

---

## M4 · v0.4: Integration loop (8 weeks)

Goal: go from "here's a plan" to "here's a working project skeleton using the picks". This is
the hardest milestone; keep the scope to **Python and TypeScript** for 1.0.

| # | Task | Details | Done when | Depends on | Effort |
|---|---|---|---|---|---|
| ✅ 4.1 | Design doc | Write [`docs/adr/002-integration.md`](adr/002-integration.md): sandbox choice (Docker first; e.g. E2B later), what a "smoke test" is, time and resource limits, and the security model (never run untrusted code on the host). | Doc reviewed (ask for feedback in an issue). | — | 2 d |
| ✅ 4.2 | Sandbox runner (`wheeling integrate`) | Start a container per plan, install dependencies (`uv` / `npm`), run a command, capture output, enforce timeouts, block network after install. | Can install and import every pick from the invoicing example in < 2 min. | 4.1 | 5 d |
| ✅ 4.3 | Smoke-test generation | For each pick, generate a tiny usage test (import plus one documented call). Use the LLM, guided by the package's README and examples. | ≥ 80% of benchmark picks get a passing smoke test. | 4.2 | 5 d |
| ✅ 4.4 | Fallback loop | If install or smoke test fails, try the next candidate allowed by its licence; record why in the plan. | A broken pick (fixture) is replaced automatically. | 4.3 | 3 d |
| ✅ 4.5 | Skeleton generation | `wheeling init` creates a project from the plan: `pyproject.toml` / `package.json` with the picks, folder layout, notices file, and a README listing what's still to write. | Generated skeleton installs and its smoke tests pass in CI. | 4.4, 2.7 | 5 d |
| ✅ 4.6 | Vendoring with notices | For `vendor` picks, copy only the needed files into `third_party/<name>/`, keep licence headers, add the LICENSE and NOTICE files, and record the source commit. | Vendored files pass a header check; provenance in a lock file. | 4.5 | 3 d |
| ✅ 4.7 | MCP: integration tools | Add `integrate_plan` and `find_alternative` tools so agents can drive the loop. | Works end to end from Claude Code on the benchmark ideas. | 4.4 | 2 d |
| ✅ 4.8 | Hardening | Add timeouts, cleanup, clear errors, and test on macOS and Linux. | 10 consecutive benchmark runs finish without manual cleanup. | 4.2–4.7 | 3 d |

**Release:** tag `v0.4.0`.

---

## M5 · v0.5 (beta): Benchmark, stable formats, docs (4 weeks)

| # | Task | Details | Done when | Depends on | Effort |
|---|---|---|---|---|---|
| ✅ 5.1 | Grow the benchmark | 20+ ideas across Python, TypeScript, Rust, Go and Java, including licence traps (AGPL, no-licence, GPL dependency) and "nothing exists" cases. | `benchmark/ideas.yaml` ≥ 20 ideas, each with expectations. Done: 24 ideas, all passing. They found that npm search hits unrelated to a component could become picks. | M3 | 3 d |
| ✅ 5.2 | Agent-vs-agent harness | Run the same ideas with a plain coding agent and with agent + wheeling (MCP), headless. Measure pass rate (tests), tokens, wall time and licence errors. Run each 3× to account for randomness. | `benchmark/compare.py` produces a results table. Done: 22 tasks, 132 runs with Claude Haiku 5.5. | M4, 5.1 | 5 d |
| ✅ 5.3 | Publish results | Add results to the README and a `docs/benchmark.md` page with method and raw data. Be honest about where wheeling doesn't help. | Published; reproducible with one command. Done: no licence conflicts with wheeling (4 of 66 without), same pass rate and cost. The tasks are too easy to compare pass rates. | 5.2 | 1 d |
| ✅ 5.4 | Freeze formats | Export JSON Schema from the models (`schema/v1/plan.json`); add a `schema_version` field; write a deprecation policy. | Schema is published and tested against generated plans. Done: `schema/v1/plan.json`, `wheeling schema`, `docs/formats.md`; a plan written by 0.4.0 is a test fixture. | — | 2 d |
| ✅ 5.5 | Docs site | MkDocs Material on GitHub Pages: quick start, MCP setup per agent (Claude Code, Cursor, Codex, Copilot, Gemini CLI), licence policy, configuration, architecture, FAQ. | Site live; linked from README and PyPI. Done: https://kenayoshiro.github.io/wheeling/. | — | 3 d |
| 5.6 | Beta feedback | Announce the beta; collect issues from real users for 2 weeks; fix the top problems. | All "bug" issues labelled `beta-blocker` closed. | 5.3, 5.5 | ongoing |

**Release:** tag `v0.5.0` (beta).

---

## M6 · v1.0: Release candidate & launch (3 weeks)

| # | Task | Details | Done when | Depends on | Effort |
|---|---|---|---|---|---|
| 6.1 | Check every 1.0 criterion | Go through "What 1.0 means" above, one by one. | All 9 criteria met, with evidence linked in a tracking issue. | M1–M5 | 1 d |
| 6.2 | External licence review | Ask someone with open-source licensing experience (an OSPO member, a licensing-focused maintainer, or a lawyer) to review `docs/license-policy.md` and the rule tables. | Review comments addressed; reviewer credited if they agree. | 2.3 | 1–2 wk wait |
| 6.3 | Security review | Review sandbox isolation, input handling (idea text, YAML) and dependency pinning; run `pip-audit` and a secrets scan. | No open high-severity findings. | M4 | 2 d |
| 6.4 | Release candidates | Tag `v1.0.0rc1` and invite beta users to test; fix; repeat until a week passes with no blocking issues. | One RC survives a week without blockers. | 6.1–6.3 | 1 wk |
| 6.5 | Launch | Tag `v1.0.0`; write a blog post with benchmark results; run the launch plan below. | Released and announced. | 6.4 | 2 d |

---

## Release process (every version)

1. Make sure CI is green on `main`.
2. Update `CHANGELOG.md` (move items from *Unreleased* to the new version).
3. Bump `version` in `pyproject.toml` and `src/<pkg>/__init__.py`.
4. Run the benchmark; paste the summary into the changelog entry.
5. Commit with the message `Release vX.Y.Z`, then tag it `vX.Y.Z` and push the tag. The workflow publishes to PyPI.
6. Create the GitHub Release from the changelog entry.
7. Update the MCP registry entry if tool names or parameters changed.

**Versioning:** SemVer. Before 1.0, minor versions (0.x) may break things, but every break gets
a note in the changelog. After 1.0, breaking changes to the CLI, MCP tools or JSON schema
require 2.0.

---

## Launch plan

| When | Where | What |
|---|---|---|
| v0.1.1 | MCP directories, r/ClaudeAI, r/LocalLLaMA, dev.to | "Early preview": the problem, the GIF, ask for feedback. |
| v0.2 | Show HN, r/programming, r/opensource, Lobsters | Main story: *"agents that reuse open source, licence-aware"*, with the GPL-trap demo. |
| v0.5 | Newsletters (e.g. Python Weekly, JavaScript Weekly), X/Bluesky/LinkedIn | Benchmark results: "X% fewer tokens, Y% higher pass rate". |
| v1.0 | Blog post, Show HN again (if v0.2 did well), conference CFPs (PyCon, FOSDEM, local meetups) | Full story plus results. |

**Finding contributors:** label 10+ `good first issue`s before each announcement (licence
aliases, providers and benchmark ideas are good candidates), respond to new issues within 48 h,
and thank contributors in release notes.

---

## Risks

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| A wrong licence verdict causes someone legal trouble | Medium | High | Conservative defaults; disclaimer in every report; labelled dataset (2.2); external review (6.2); never say "safe", only "no conflicts found". |
| GitHub API rate limits make plans slow or incomplete | High | Medium | Token support, HTTP cache (1.4), deps.dev as an alternative source (2.1), backoff on `Retry-After`. |
| Major agent vendors build "check for existing libraries" in | Medium | High | Depth is the defence: transitive licence checks, notices, integration loop, and benchmark evidence. Being an MCP server means wheeling works *with* them, not against them. |
| Integration loop (M4) takes much longer than planned | High | Medium | Limit to Python and TypeScript; ship M4 behind an `--experimental` flag if needed; 1.0 can ship "plan + notices" if integration slips, with integration in 1.1. |
| An existing project (e.g. reuse-before-generate, Implementation Intelligence MCP) gains traction first | Medium | Medium | Watch them; differentiate on licence depth and whole-idea decomposition; consider collaborating or sharing the licence dataset. |
| Maintainer burnout | Medium | High | Part-time pace; strict scope per milestone; recruit at least one co-maintainer by v0.5. |
| LLM suggests malicious or typo-squatted packages | Low | High | Registry verification already in place; add minimum-age and minimum-download thresholds (2.8); flag names one letter away from popular packages. |

---

## Tracking

- Create one **GitHub Milestone** per row in the table at the top, and one issue per task (use the
  task number in the title, e.g. `[2.6] Transitive licence check`).
- Use a GitHub Project board with columns: *Backlog → Next → In progress → Review → Done*.
- Review this document at the end of each milestone: move dates, cut scope, and record decisions
  in `docs/adr/`.
