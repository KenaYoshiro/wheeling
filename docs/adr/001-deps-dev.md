# ADR 001: Use deps.dev for dependency graphs, not as the main licence source

- **Status:** accepted
- **Date:** 2026-12-07
- **Task:** [2.1] in the [release plan](https://github.com/KenaYoshiro/wheeling/blob/main/docs/RELEASE_PLAN.md)
- **Evidence:** [`benchmark/spikes/deps_dev_eval.py`](https://github.com/KenaYoshiro/wheeling/blob/main/benchmark/spikes/deps_dev_eval.py) and its
  output [`deps_dev_results.json`](https://github.com/KenaYoshiro/wheeling/blob/main/benchmark/spikes/deps_dev_results.json)

## Context

[deps.dev](https://deps.dev) (Google) offers one free API, with no key, for licences, security
advisories, dependency graphs and project data across npm, PyPI, Go, Maven, Cargo, NuGet and
RubyGems. If it were good enough, it could replace several M2 and M3 tasks: registry-vs-repo
licence checks (2.4), advisories (2.5), the transitive licence check (2.6), and parts of the
Go and Maven providers (3.2, 3.3).

## What we measured

70 packages (40 PyPI, 30 npm): popular ones plus licence traps (dual licences, LGPL, GPL,
AGPL, CC-BY, custom and proprietary). For each, we compared what wheeling reads from the
registry today with deps.dev's v3 API, running both through wheeling's licence normaliser.
We also checked 11 package versions with known vulnerabilities against OSV.dev, and the
project data for 3 repositories.

| Question | Result |
|---|---|
| Package found | 70/70 |
| Licence present | registry 70/70, deps.dev 69/70 |
| Same reuse modes for an MIT project | 63/70. **All 7 differences are deps.dev being worse.** |
| deps.dev says `non-standard` | 10/70, including jinja2, weasyprint, matplotlib, reportlab, qrcode. These packages declare their licence through PyPI classifiers, which deps.dev ignores and wheeling already reads. |
| "Default" version is the latest release | 65/70. The 3 formatting differences (`70.0.0` vs `70.0`) are harmless. **2 are pre-releases** (`httpx 1.0.0.dev6`, `langchain 1.5.3.dev1`). |
| Advisories match OSV.dev | 11/11 versions match, apart from one entry missing for pillow 8.0.0 (126 vs 127). deps.dev's advisory data comes from OSV, slightly behind it. |
| Dependency graph available | 39/70. **All 31 missing graphs are for releases from the last 3–4 weeks.** For 23 of them the previous release has a graph. |
| Graph contents | Direct and transitive nodes with requirement edges. Median 1 transitive dependency, max 67 (express). No resolution errors seen. |
| Linked source repository | 66/70 |
| Project data | Stars and open issues present. OpenSSF Scorecard missing for fastapi, about 3 months old where present, and scores the stable `qrcode` as "Maintained: 0". |
| Latency | median 54 ms, p95 125 ms (210 calls). No authentication, `Cache-Control: max-age=3600`. |

## Decision

**Partial adoption.**

1. **Licences:** keep registry metadata as the primary source. Use deps.dev licences only as
   a second opinion, and as the source for ecosystems where it reads the licence file itself
   (Go, via licensecheck). Never let a deps.dev `non-standard` or empty result override a
   recognised registry licence.
2. **Advisories (2.5):** query **OSV.dev directly** (`/v1/querybatch`). It's the same data,
   fresher, and the authoritative source. deps.dev adds nothing here.
3. **Dependency graphs (2.6):** use deps.dev `:dependencies` for npm, PyPI, Cargo and Maven.
   When the chosen version has no graph yet (common for recent releases), fall back to the
   newest earlier release that has one, and mark the result *approximate* in the plan. If no
   graph exists at all, fall back to reading the registry's declared dependencies (direct
   only) and say so.
4. **Dependency licences (2.6):** look up the licences of graph nodes with deps.dev
   (`v3alpha/versionbatch`, up to 5000 per call). For any node where deps.dev says
   `non-standard` or nothing, fall back to the registry (PyPI JSON / npm metadata). This is
   the classifier gap measured above.
5. **Versions:** always take the version from the registry (latest non-pre-release). Never use
   deps.dev's `isDefault`, because it can point at a pre-release.
6. **Go and Maven providers (3.2, 3.3):** use deps.dev to verify that packages exist and to
   read their licences.
7. **Finished vs abandoned (2.9):** don't rely on Scorecard's "Maintained" check. Stars and
   open issues from deps.dev can supplement GitHub data without using GitHub's rate limit.

## Consequences

- 2.5 becomes an OSV client (smaller than planned). 2.6 becomes "deps.dev graph + licence
  batch + registry fallback" instead of writing a resolver. That's a large saving, but the
  "approximate graph" case must be visible to users, in the same way as the "Search incomplete"
  warnings.
- One more external service. It's free and needs no key, but it's covered by the Google APIs
  Terms of Service and has no published rate limit. Calls go through wheeling's HTTP cache,
  and failures must become plan warnings, never crashes.
- Batch and `licenseDetails` are in **v3alpha**, which may change without notice. Keep v3alpha
  use behind one small client module with recorded-response tests, so a change breaks tests,
  not users.

## Side findings for 2.2 / 2.3 (licence dataset and normaliser)

Licence strings from this sample that wheeling's normaliser doesn't recognise. They're good
seeds for the labelled dataset:

- `GPL v3` (pyqt5) → should be `GPL-3.0-only` (conservative reading)
- `GNU GPLv2 (with FOSS License Exception)` (mysql-connector-python) → `GPL-2.0-only` plus an
  exception note. The parser also strips the closing bracket from this string (bug).
- `LGPL with exceptions` (psycopg2) → currently read as `LGPL-3.0-only`. psycopg2 is
  LGPL-3.0-or-later with an OpenSSL exception, so the reading is conservative but the exception
  is lost
- `SEE LICENSE IN LICENSE.txt` (mapbox-gl): npm's convention for a custom licence file. It
  should mean "custom licence, read the file", not "unrecognised".
- A URL as the licence (highcharts) → custom or proprietary
- `BSD` (qrcode) and `BSD license (see license.txt for details), Copyright (c) …` (reportlab)
  currently map to `BSD-3-Clause`. Consider
  whether `BSD-3-Clause` is the right conservative default, and add a warning.
