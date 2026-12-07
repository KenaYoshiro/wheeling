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
| Permissive | MIT, BSD-2/3, ISC, Apache-2.0, Zlib | ✅ | ✅ | Keep notices; Apache-2.0 also needs NOTICE + change marks. Apache-2.0 can't go into GPL-2.0-only. |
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
[benchmark/licenses/README.md](../benchmark/licenses/README.md). The normalisation rules:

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

## Combination check

After picks are chosen, wheeling checks:

- known incompatible pairs (Apache-2.0 + GPL-2.0-only, GPL-2.0-only + GPL-3.0, EPL + GPL,
  CDDL + GPL, …), including against your own licence;
- whether any copyleft pick forces a licence that differs from yours.

Errors make `wheeling plan` exit with code 2.

## Known limits (help wanted)

- Licence data comes from metadata, not from scanning the files. Repos with mixed licences or
  per-file headers can be misreported. *Roadmap: scan files with ScanCode.*
- Transitive dependencies aren't checked yet. *Roadmap: resolve the dependency tree.*
- Jurisdiction-specific questions (e.g. whether linking creates a derivative work) are out of
  scope. Rules assume the common FSF/OSI readings.
