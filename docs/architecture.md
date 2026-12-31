# Architecture

```
┌────────────┐   Decomposition   ┌──────────┐  Candidate[]  ┌──────────────────────┐  Evaluation[]  ┌────────┐
│ decompose  │ ────────────────► │  search  │ ────────────► │ licence + trust +    │ ─────────────► │ plan   │──► BuildPlan
│ (LLM/file) │                   │ (GH/PyPI/│               │ reuse-mode scoring   │                │ +cross │    (.json/.md)
└────────────┘                   │npm/crate)│               └──────────────────────┘                │ licence│
                                 └──────────┘                                                       └────────┘
```

| Stage | Module | Input → Output |
|---|---|---|
| 0. Policy | `policy.py` | `wheeling.toml` → `Policy` (licence rules for stage 3a and 5, health minimums for 3b) |
| 1. Decompose | `decompose.py` | idea + stack → `Decomposition` (list of `Component`), via Claude, an OpenAI-compatible API, or a YAML file |
| 2. Search | `search/` | `Component` → `Candidate[]` (one provider per source: GitHub, GitLab, Codeberg, PyPI, npm, crates.io, Go modules via GitHub + proxy.golang.org, Maven Central) |
| 3a. Licence | `licenses/` | licence string + your licence → `LicenseVerdict` (allowed modes, obligations, warnings) |
| 3b. Trust | `trust.py` | `Candidate` (+ its repository's data, when looked up) → `TrustReport` (score 0–1, status: active / slow / finished / stale / archived, flags) |
| 4. Reuse mode | `reuse.py` | candidate + verdicts → `Evaluation` (mode + score) |
| 4b. Verify | `licenses/repo.py`, `advisories.py`, `dependencies.py` | would-be pick → re-evaluated with its repository's LICENSE file (GitHub), known vulnerabilities in its latest version (OSV.dev) and the licences of its dependency tree (deps.dev; crates.io's dependency list for Rust; the release's go.mod for Go) |
| 5. Plan | `pipeline.py` | evaluations → `ComponentPlan` per component, cross-licence check → `BuildPlan` |
| Output | `report.py`, `cli.py`, `mcp_server.py` | `BuildPlan` → Markdown / JSON / MCP (plans saved by `planfile.py`) |
| Notices | `notices.py` | `BuildPlan` → THIRD_PARTY_NOTICES.md (licence, copyright and NOTICE files of picks and dependencies) |

All contracts live in `models.py`. Every model serialises to JSON, so stages can run as separate
processes or be replaced.

## Design rules

1. **Providers never raise on network errors.** They log and return `[]`, so one failing source
   doesn't sink the plan.
2. **Licence first.** A candidate's reuse mode is capped by its licence *before* it is scored, so
   a popular GPL library can't win in an MIT project.
3. **Conservative normalisation.** Ambiguous licence strings take the stricter reading and record
   a warning (e.g. `GPL-3.0` → `GPL-3.0-only`).
4. **Verify LLM output.** Suggested package names are checked against the registry before use.
5. **No hidden LLM calls** after decomposition, so search and scoring are deterministic and
   testable offline.

## Scoring

```
score = 0.35 × relevance (1 / (1 + search rank))
      + 0.45 × trust     (0.55 × maintenance + 0.45 × popularity)
      + mode bonus       (depend +0.20, vendor +0.12, reference 0)
      − advisories       (0.10 per high/critical vulnerability, at most 0.30)
```

Usable packages suggested for the component rank first, in the order given, and search hits after them. A suggested
package that's ruled out (by its licence, say) doesn't push the next one down.

The pick is the highest-scoring candidate whose mode is `depend` or `vendor`. Before it's
accepted, it's verified (stage 4b), up to 3 candidates per component. A licence mismatch, a
critical unfixed vulnerability or a dependency your licence can't depend on can lower it, and then the next candidate is verified. If no
candidate qualifies, the component is marked **write** and any reference-only candidates are
listed as reading material.

## Extending

- **New search source**: implement `SearchProvider.search()` (see `search/base.py`) and add it to
  `default_providers()`.
- **New decomposer**: implement `Decomposer.decompose()` and add it to `make_decomposer()`. Most
  hosted and local models already work through `OpenAIDecomposer` (OpenAI-compatible API).
- **Licence rules**: edit `CATEGORIES` / aliases in `licenses/spdx.py` and the tables in
  `licenses/compatibility.py`. Add a test for every rule change.
