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

Baseline before task 2.3: **48.3% acceptable, 1 dangerous** (`Apache-2.0 WITH Commons-Clause`
read as plain Apache-2.0). Most misses are unrecognised strings, which wheeling already treats
as "unknown": reference only, so they're safe but unhelpful. The test fails if accuracy drops
below the baseline or dangerous errors rise.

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

Found a wrong label? Open an issue with the
[wrong licence verdict](../../.github/ISSUE_TEMPLATE/wrong-license-verdict.md) template and a source.
