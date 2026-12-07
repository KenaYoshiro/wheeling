"""Join collected strings with hand labels and write tests/data/licenses.csv (task 2.2).

    python benchmark/licenses/build_dataset.py [--spdx-dir DIR]

--spdx-dir points at a folder with licenses.json and exceptions.json from
https://github.com/spdx/license-list-data (json/). When given, every id used in a label is
checked against the official SPDX lists.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from labels import LABELS, TEXTS  # noqa: E402

HERE = Path(__file__).parent
OUT = HERE.parent.parent / "tests" / "data" / "licenses.csv"
PSEUDO = {"NONE", "Proprietary", "UNLICENSED", "Commons-Clause"}


def ids_in(expr: str) -> list[str]:
    return [t for t in re.split(r"[\s()]+|\bAND\b|\bOR\b|\bWITH\b", expr) if t and t not in ("AND", "OR", "WITH")]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spdx-dir", type=Path)
    args = ap.parse_args()

    with open(HERE / "raw_strings.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    out, missing, used = [], [], set()
    merged: dict[str, dict] = {}
    for r in rows:
        raw = r["raw"]
        if len(raw) > 200:
            first = r["examples"].split("|")[0]
            if first not in TEXTS:
                continue  # an unsampled duplicate licence text
            label = TEXTS[first]
            used.add(first)
        elif raw in LABELS:
            label = LABELS[raw]
            used.add(raw)
        else:
            missing.append(raw)
            continue
        if raw in merged:  # the same string seen as both null and "" upstream
            merged[raw]["count"] += int(r["count"])
            continue
        merged[raw] = {"raw": raw, "expected": label[0], "accept": label[1], "note": label[2],
                       "sources": r["sources"], "count": int(r["count"]), "example": r["examples"].split("|")[0]}
    out = list(merged.values())

    unused = [k for k in list(LABELS) + list(TEXTS) if k not in used]
    if missing:
        print(f"UNLABELLED ({len(missing)}):", *map(repr, missing), sep="\n  ")
    if unused:
        print(f"labels with no matching string ({len(unused)}):", *map(repr, unused), sep="\n  ")

    if args.spdx_dir:
        lic = {x["licenseId"] for x in json.loads((args.spdx_dir / "licenses.json").read_text())["licenses"]}
        exc = {x["licenseExceptionId"]
               for x in json.loads((args.spdx_dir / "exceptions.json").read_text())["exceptions"]}
        bad = set()
        for row in out:
            for expr in [row["expected"], *filter(None, row["accept"].split(";"))]:
                for tok in ids_in(expr):
                    if not (tok in lic or tok in exc or tok in PSEUDO or tok.startswith("LicenseRef-")
                            or (tok.endswith("+") and tok[:-1] in lic)):
                        bad.add((tok, row["raw"]))
        if bad:
            print("NOT SPDX:", *sorted(bad), sep="\n  ")
            sys.exit(1)
        print("all label ids are valid SPDX ids, exceptions or documented pseudo-ids")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["raw", "expected", "accept", "note", "sources", "count", "example"])
        w.writeheader()
        w.writerows(out)
    by_src = {s: sum(s in r["sources"].split("|") for r in out)
              for s in ("pypi", "npm", "crates.io", "maven", "github")}
    print(f"wrote {len(out)} labelled strings to {OUT.relative_to(HERE.parent.parent)}  {by_src}")
    if missing:
        sys.exit(1)


if __name__ == "__main__":
    main()
