# Licence dataset

408 real licence strings with hand labels, used to measure wheeling's licence normaliser
([tests/data/licenses.csv](../../tests/data/licenses.csv),
[tests/test_license_dataset.py](../../tests/test_license_dataset.py)). It's the accuracy
benchmark behind the 1.0 criterion "≥ 98% right and 0 dangerous errors" in the
[release plan](../../docs/RELEASE_PLAN.md).

## What's in it

Each row is one distinct string, exactly as a wheeling provider passes it to the normaliser.

| Source | Strings | How they were collected |
|---|---|---|
| PyPI | 244 | the 4,000 most-downloaded projects ([top-pypi-packages](https://hugovk.github.io/top-pypi-packages/)), read as `PyPISearch` reads them |
| npm | 150 | search results for 60 common topics |
| Maven Central | 60 | about 120 well-known artifacts; POM licence names via deps.dev |
| GitHub | 23 | repository licences from 8 searches |
| crates.io | 21 | the 200 most-downloaded crates |

Some strings appear in more than one source. Collected on 2026-12-07. 14 whole MIT licence texts
pasted into PyPI's licence field were cut to a sample of 5, plus one BSD-2-Clause text, so they
don't dominate the numbers.

Columns: `raw`, `expected`, `accept` (other acceptable readings, `;`-separated), `note`,
`sources`, `count` (how often it was seen), `example` (one package using it).

## How labels work

The labelling rules are at the top of [labels.py](labels.py). In short:

- **SPDX meaning first**: deprecated ids keep their SPDX meaning (`GPL-2.0` = `GPL-2.0-only`).
- **Ambiguous strings** get the cautious reading as `expected` and the alternatives in
  `accept`: unversioned `GPL` accepts every GPL version, and unqualified `BSD` accepts 2- or 3-clause.
- **Special values**: `NONE` (no licence information), `Proprietary`, and `LicenseRef-custom`
  (a licence exists but isn't an SPDX licence: custom text, "SEE LICENSE IN …", a URL).
- **Exceptions** (`WITH Classpath-exception-2.0`) are labelled when they're in the SPDX exception
  list. Ignoring an exception is accepted, because it's the stricter reading.

Every id in every label is checked against the official
[SPDX licence and exception lists](https://github.com/spdx/license-list-data) when the dataset is built.

## Scoring

```bash
python tests/test_license_dataset.py     # full report
```

- **exact**: the normaliser's reading equals the label.
- **acceptable**: it equals the label or an accepted alternative.
- **dangerous**: for an MIT, Apache-2.0 or closed-source project, the normaliser allows
  *depend* or *vendor* where **no** acceptable reading does.

## Results

| | Strings | Acceptable | Exact | Dangerous |
|---|---|---|---|---|
| Before task 2.3 | 408 | 48.3% | 45.6% | 1 |
| After task 2.3 | 408 | **100%** | 97.3% | **0** |

The old dangerous error was `Apache-2.0 WITH Commons-Clause` read as plain Apache-2.0. The test
fails if accuracy drops below 98% or any dangerous error appears.

**That 100% flatters the normaliser**: its rules were written while looking at these strings. To
measure how it does on strings it has never seen, two holdout sets were collected and every
reading was reviewed by hand, using the same labelling rules, *before* any rule was changed
because of them:

| Holdout | Strings | Source | Acceptable on first sight | Dangerous |
|---|---|---|---|---|
| [A](holdout_a.csv) | 271 | PyPI ranks 4,001–8,000, 100 more npm topics, ~120 more Maven artifacts, crates 201–400, 12 GitHub searches | **93.0%** (252) | 0 |
| [B](holdout_b.csv) | 262 | PyPI ranks 8,001–12,000, 90 more npm topics, crates 401–500 | **93.9%** (246) | 0 |

B was reviewed after the fixes prompted by A, so B is the fairer estimate for the current rules
on new data: **about 94%**, with no dangerous errors. Every miss was on the safe side (a stricter
reading than the truth, usually "custom licence → reference only"). The misses showed general
gaps, which were then fixed (A 98.9% and B 98.1% after that, but those numbers are no longer
unseen):

- unversioned names with a single SPDX version (`UPL`, `SSPLv1`), and families such as OFL and ZPL
- licence notice wording ("or any later version", "either version 3"), dates such as "29 June 2007"
- long SPDX expressions mistaken for pasted licence text
- `SPDX-License-Identifier:` inside a notice, ScanCode keys (`gpl-2.0-plus`), file names (`gpl-3.0.txt`)

What's left is mostly typos (`APGL3`, `GLP`, `UNLISENCED`) and strings no rule should guess
(`GPL-3 LGPL-3 MIT`, `Not yet`). They're read as custom licences: reference only.

`test_holdout_readings_never_get_looser` keeps the review useful: a reading judged acceptable may
change, but it may never allow more reuse than the reviewed one did. Before 1.0, collect and review
a third holdout to check the figure again.

### How the normaliser reads a string

The rules are in [spdx.py](../../src/wheeling/licenses/spdx.py). In order:

1. **Whole-string forms**: no licence, a pasted licence text (MIT, BSD-2/3/4, Apache-2.0, GPL
   family, ISC, Unlicense), `SPDX-License-Identifier:`, "SEE LICENSE IN …", a URL.
2. **One licence name**: an SPDX id from the bundled
   [SPDX list](../../src/wheeling/licenses/spdx_data.json) (deprecated ids updated), an SPDX
   licence name in any punctuation, a short alias table, or a family rule that reads the version
   however it's spelled (`GPLv3+`, `GNU LGPL v2.1`, `Apache2`, `BSD 3-Clause`, `MPLv2.0`).
3. **An expression**: AND / OR / WITH with parentheses, plus `/`, `|`, `-or-`, ` + ` (OR) and
   `,`, `;` (AND). Lower-case "and"/"or" split only when every side is a licence on its own, so
   "Terms and Conditions" stays whole.
4. **Otherwise** a `LicenseRef-…` custom licence (proprietary words such as EULA or "licence
   agreement" give `Proprietary`). Both are reference only.

`WITH` exceptions are kept. Classpath and GCC Runtime exceptions allow *depend*, the Universal FOSS
exception allows it for open-source projects only, and the LLVM exception removes the Apache-2.0 /
GPL-2.0-only conflict. Other exceptions are noted but not credited, which is the stricter reading.
`WITH Commons-Clause` is a restriction, so it becomes `AND Commons-Clause`.

To refresh the SPDX list: `python benchmark/licenses/update_spdx_data.py --spdx-dir DIR`.

## Rebuilding

```bash
GITHUB_TOKEN=... python benchmark/licenses/collect.py        # refresh raw_strings.csv (network)
python benchmark/licenses/build_dataset.py --spdx-dir DIR     # join with labels.py, validate
```

`build_dataset.py` lists any new string that has no label yet. Add it to `labels.py` and rerun.
`DIR` holds `licenses.json` and `exceptions.json` from `spdx/license-list-data` (`json/`).

## Review status

**The labels are one maintainer's reading, not legal advice, and not yet independently
reviewed.** Task 6.2 (external licence review) covers them. These entries are the most open to
debate:

- `GPLv2+CE` and `CDDL/GPLv2+CE`: "+CE" read as "plus Classpath Exception", not "or later"
- unqualified `BSD` and the PyPI "BSD License" classifier → BSD-3-Clause
- `Public Domain` → custom (Unlicense and CC0 accepted)
- Repoze, HSQLDB and Bouncy Castle licences → custom (BSD or MIT accepted)
- `LGPLv2` → LGPL-2.1 (LGPL-2.0 accepted)
- `Intel Simplified Software License` → custom, **not** SPDX `Intel` (a different licence)

Two labels were corrected during task 2.3: `any-OSI` and `python-ldap` are SPDX ids, not custom
licences. The holdout verdicts are the same maintainer's judgement and carry the same caveat.

Found a wrong label? Open an issue with the
[wrong licence verdict](../../.github/ISSUE_TEMPLATE/wrong-license-verdict.md) template and a source.
