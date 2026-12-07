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
