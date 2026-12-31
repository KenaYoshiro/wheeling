# Licence policy

`wheeling` answers two questions for every plan:

1. **Per candidate:** given *your* project's licence, may you **depend** on this code, **vendor**
   (copy) it, or only **reference** (read) it?
2. **Across picks:** can all the licences you chose coexist in one distributed project?

> This is a conservative screening tool, **not legal advice**.

## Categories

| Category | Examples | Depend | Vendor | Notes |
|---|---|---|---|---|
| Public domain | CC0-1.0, Unlicense, 0BSD | ✅ | ✅ | |
| Permissive | MIT, BSD-2/3, ISC, Apache-2.0, Zlib, ZPL-2.1 | ✅ | ✅ | Keep notices; Apache-2.0 also needs NOTICE + change marks. Apache-2.0 can't go into GPL-2.0-only. |
| Weak copyleft | LGPL, MPL-2.0, EPL, CDDL | ✅ | MPL: ✅ (separate files)<br>LGPL/EPL: only if your licence is compatible | Changes to the library itself must be released. |
| Strong copyleft | GPL-2.0, GPL-3.0, CC-BY-SA, EUPL | only if your licence is compatible | only if your licence is compatible | Otherwise reference only. |
| Network copyleft | AGPL-3.0 | only for AGPL (or GPL-3.0 via §13) | same | Network users must be offered the source. |
| Source-available | BUSL, SSPL, Elastic, Commons Clause, CC-BY-NC | ❌ | ❌ | Not open source. |
| No licence | missing / NOASSERTION / UNLICENSED | ❌ | ❌ | "All rights reserved" by default. |
| Unknown | anything unrecognised | ❌ | ❌ | Review manually. |

Your project's licence is passed with `--license` (SPDX id). Use `Proprietary` for closed-source
projects.

## Normalisation

Licence strings come in many shapes: SPDX expressions, PyPI classifiers, free text, Cargo's
`MIT/Apache-2.0`, npm's `SEE LICENSE IN …`, URLs, whole pasted licences. wheeling turns them into
SPDX expressions. The method and its measured accuracy are in
[benchmark/licenses/README.md](https://github.com/KenaYoshiro/wheeling/blob/main/benchmark/licenses/README.md). The normalisation rules:

- Ambiguous ids get the stricter reading, with a warning: `GPL-3.0` and `GPL` → `GPL-3.0-only`,
  `BSD` → `BSD-3-Clause`.
- `A OR B`: the licensee may choose, so wheeling evaluates each option and keeps the one that
  allows the most. `/`, `|` and `-or-` are read as OR.
- `A AND B`: every licence must allow the mode. A comma-separated list is read as AND.
- Anything unrecognised becomes a `LicenseRef-…` custom licence: reference only, review it manually.

### `WITH` exceptions

| Exception | Effect |
|---|---|
| Classpath, GCC Runtime Library (3.1), GCC linking (2.0) | You may **depend** on the library unchanged from a project under any licence. Copying (vendoring) it is still only for compatible licences. |
| Universal FOSS 1.0 | The same, but only for open-source projects. |
| LLVM (on Apache-2.0) | Removes the Apache-2.0 / GPL-2.0-only conflict. |
| Any other (Autoconf, Bison, font…) | Noted, not credited: the rules for the base licence apply. That is stricter than the real terms. |

`WITH Commons-Clause` isn't an exception but an extra restriction, so it's read as
`AND Commons-Clause` (source-available: reference only).

## Registry vs repository licence

Registry metadata (PyPI, npm) is written by hand and can be wrong or out of date; the LICENSE file
in the repository is the actual grant. For each package that would become a pick, wheeling asks
GitHub which licence it detects in the repository (up to 3 checks per component; one GitHub API
request each, cached for 24 h; `--no-repo-check` turns it off).

| Registry | Repository | What wheeling does |
|---|---|---|
| A licence | The same family (`GPL-3.0-or-later` vs GitHub's `GPL-3.0`), or one option of a dual licence | Nothing |
| A licence | A different licence | ⚠️ "Licence mismatch". Both apply (`registry AND repository`) until you check, so the pick may change. |
| Nothing, or only "SEE LICENSE IN …" | A licence | The repository's licence is used, with a note. |
| A licence | No licence file, or one GitHub can't identify | A note; the registry licence is used. |

GitHub reads the repository root. For a package in a monorepo subfolder the note says so.

## Dependencies

Installing a package installs its dependencies, so their licences apply to your project too.
For each package pick, wheeling reads the resolved dependency tree from
[deps.dev](https://deps.dev) and checks every dependency's licence against yours:

| Dependency licence | What wheeling does |
|---|---|
| Allows depending on it (permissive, LGPL, MPL, GPL with a linking exception, …) | Nothing |
| Doesn't (GPL, AGPL or source-available in an MIT project, …) | The pick becomes reference only, and the next candidate is picked |
| None found, or not recognised | A note naming the dependencies to check |

Where the tree comes from matters, so the plan says which:

- deps.dev resolves releases a few weeks after they ship. When the pick's latest release has no
  tree yet, the newest release that has one is used, and the result is marked approximate.
- When deps.dev has no tree at all, the registry's declared dependencies are read instead
  (direct ones only, at their latest version).
- deps.dev doesn't read PyPI licence classifiers. For a dependency it can't classify, the
  licence comes from the registry.

A GitHub repository picked to vendor is read from its manifest (pyproject.toml or
requirements.txt; package.json). If that names a published package linking back to the same
repository, the package's tree is checked; otherwise the manifest's direct dependencies are.
Repositories with only `setup.py` aren't checked yet.

Dependency licences also join the combination check below.

## Combination check

After picks are chosen, wheeling checks:

- known incompatible pairs (Apache-2.0 + GPL-2.0-only, GPL-2.0-only + GPL-3.0, EPL + GPL,
  CDDL + GPL, …), including against your own licence;
- whether any copyleft pick forces a licence that differs from yours.

Errors make `wheeling plan` exit with code 2.

## Your own policy (`wheeling.toml`)

Organisations often have rules stricter or looser than the defaults above. A policy file
(`wheeling.toml`, or `[tool.wheeling]` in `pyproject.toml`; see the
[example](https://github.com/KenaYoshiro/wheeling/blob/main/examples/wheeling.toml)) adjusts them:

| Setting | Effect |
|---|---|
| `[licenses] deny` | Licences matching these SPDX ids or patterns (`AGPL-*`) are reference only. For `A OR B`, the other option can still be used. Applies to dependencies too. |
| `[licenses] allow` | If set, every licence that doesn't match is reference only. Deny wins over allow. |
| `[project] internal_only` | The project is never distributed, so the GPL family may be depended on or copied, with a warning that distributing it later changes that. Distribution-only conflicts in the combination check become warnings. AGPL is unchanged: its obligations are triggered by network use. |
| `[project] license` | The default for `--license`. |
| `[health] min_stars`, `min_monthly_downloads` | Candidates below the minimum are reference only. Each source is judged on what it reports: stars for repositories, downloads for packages. Without `min_stars`, repositories with fewer than 20 stars are reference only. |
| `[health] max_age_days` | Candidates inactive for longer are reference only (default 730). |

Patterns are matched case-insensitively against the licence id without its `WITH` exception.
Every pattern must match a real SPDX id, so a typo such as `MTI` is an error rather than a rule
that silently matches nothing.

## Known limits (help wanted)

- Licence data comes from metadata, not from scanning the files. Repos with mixed licences or
  per-file headers can be misreported. *Roadmap: scan files with ScanCode.*
- Dependency trees are deps.dev's resolution for a default install. Optional extras,
  platform-specific dependencies and your own lock file can differ.
- Jurisdiction-specific questions (e.g. whether linking creates a derivative work) are out of
  scope. Rules assume the common FSF/OSI readings.
