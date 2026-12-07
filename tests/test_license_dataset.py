"""Accuracy of the licence normaliser on real licence strings (tests/data/licenses.csv).

The dataset is described in benchmark/licenses/README.md. Run this file directly for the full
report:

    python tests/test_license_dataset.py

Three numbers:
- exact: the normaliser's reading equals the label;
- acceptable: it equals the label or one of the accepted alternatives (ambiguous strings);
- dangerous: for an MIT, Apache-2.0 or closed-source project, the normaliser allows *depend* or
  *vendor* where no acceptable reading does. The 1.0 target is 0.

The thresholds below are the 1.0 targets: >= 98% acceptable and 0 dangerous errors.

The dataset was used to write the normaliser's rules, so its score flatters it. Two holdout sets
of strings the rules had never seen (benchmark/licenses/holdout_a.csv and holdout_b.csv) were
reviewed by hand before any tuning on them; see benchmark/licenses/README.md for those numbers.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path

from wheeling.licenses import evaluate, parse
from wheeling.models import ReuseMode

DATA = Path(__file__).parent / "data" / "licenses.csv"
HOLDOUTS = [Path(__file__).parent.parent / "benchmark" / "licenses" / f"holdout_{x}.csv" for x in "ab"]
TARGETS = ("MIT", "Apache-2.0", "Proprietary")
REUSE = {ReuseMode.DEPEND, ReuseMode.VENDOR}

# Before task 2.3: 48.3% acceptable, 1 dangerous. After: 100%, 0. Only ever tighten these.
MIN_ACCEPTABLE = 0.98
MAX_DANGEROUS = 0

DNF = frozenset  # frozenset of frozensets of licence tokens: OR of ANDs


# --------------------------------------------------------------------------- #
# Canonical form of a label: a small SPDX expression parser (AND/OR/WITH, parentheses)
# --------------------------------------------------------------------------- #
def _token(t: str) -> str:
    return "LicenseRef-custom" if t.startswith("LicenseRef-") else t


def label_dnf(expr: str) -> DNF:
    if expr == "NONE":
        return DNF({frozenset({"NONE"})})
    tokens = re.findall(r"\(|\)|[^\s()]+", expr)
    pos = 0

    def peek():
        return tokens[pos] if pos < len(tokens) else None

    def take():
        nonlocal pos
        pos += 1
        return tokens[pos - 1]

    def atom() -> DNF:
        if peek() == "(":
            take()
            d = disj()
            assert take() == ")", expr
            return d
        lic = _token(take())
        if peek() == "WITH":
            take()
            lic = f"{lic} WITH {take()}"
        return DNF({frozenset({lic})})

    def conj() -> DNF:
        d = atom()
        while peek() == "AND":
            take()
            right = atom()
            d = DNF(a | b for a in d for b in right)
        return d

    def disj() -> DNF:
        d = conj()
        while peek() == "OR":
            take()
            d = d | conj()
        return d

    result = disj()
    assert pos == len(tokens), f"trailing tokens in label {expr!r}"
    return result


def actual_dnf(raw: str) -> DNF:
    alts = parse(raw or None).alternatives
    if not alts:
        return DNF({frozenset({"NONE"})})
    return DNF(frozenset(_token(t) for t in alt) for alt in alts)


def label_as_input(expr: str) -> str | None:
    """A label as a licence string the rules engine can evaluate."""
    return None if expr == "NONE" else expr


# --------------------------------------------------------------------------- #
# Scoring
# --------------------------------------------------------------------------- #
@dataclass
class Result:
    raw: str
    expected: str
    accept: list[str]
    actual: str
    exact: bool
    acceptable: bool
    dangerous: list[str]  # "target: modes"
    note: str


def load() -> list[dict]:
    with open(DATA, newline="") as f:
        return list(csv.DictReader(f))


def score_row(row: dict) -> Result:
    expected, accept = row["expected"], [a for a in row["accept"].split(";") if a]
    got = actual_dnf(row["raw"])
    exact = got == label_dnf(expected)
    acceptable = exact or any(got == label_dnf(a) for a in accept)

    dangerous = []
    for target in TARGETS:
        allowed_now = set(evaluate(row["raw"] or None, target).allowed_modes) & REUSE
        allowed_by_any_reading = set()
        for reading in [expected, *accept]:
            allowed_by_any_reading |= set(evaluate(label_as_input(reading), target).allowed_modes)
        if extra := allowed_now - allowed_by_any_reading:
            dangerous.append(f"{target}: {', '.join(sorted(m.value for m in extra))}")

    p = parse(row["raw"] or None)
    return Result(row["raw"], expected, accept, p.expression or "NONE", exact, acceptable, dangerous, row["note"])


def score_all() -> list[Result]:
    return [score_row(r) for r in load()]


# --------------------------------------------------------------------------- #
# Tests
# --------------------------------------------------------------------------- #
def test_dataset_size_and_shape():
    rows = load()
    assert len(rows) >= 300
    assert len({r["raw"] for r in rows}) == len(rows), "duplicate raw strings"
    sources = {s for r in rows for s in r["sources"].split("|")}
    assert {"pypi", "npm", "crates.io", "maven", "github"} <= sources


def test_labels_parse():
    for r in load():
        for expr in [r["expected"], *filter(None, r["accept"].split(";"))]:
            label_dnf(expr)


def test_accuracy_does_not_regress():
    results = score_all()
    acceptable = sum(r.acceptable for r in results) / len(results)
    dangerous = [r for r in results if r.dangerous]
    assert acceptable >= MIN_ACCEPTABLE, f"acceptable accuracy {acceptable:.1%} < baseline {MIN_ACCEPTABLE:.1%}"
    assert len(dangerous) <= MAX_DANGEROUS, (
        f"{len(dangerous)} dangerous errors (baseline {MAX_DANGEROUS}): "
        + "; ".join(f"{r.raw!r} -> {r.actual}" for r in dangerous[:10]))


def test_holdout_readings_never_get_looser():
    """A reading judged acceptable in the holdout review may change, but never allow more reuse."""
    checked = 0
    for path in HOLDOUTS:
        with open(path, newline="") as f:
            rows = [r for r in csv.DictReader(f) if r["verdict"] == "ok"]
        for row in rows:
            for target in TARGETS:
                now = set(evaluate(row["raw"] or None, target).allowed_modes) & REUSE
                before = set(evaluate(label_as_input(row["reading_before"]), target).allowed_modes)
                assert now <= before, f"{path.name}: {row['raw'][:60]!r} now allows {now - before} for {target}"
            checked += 1
    assert checked >= 450


def test_canonical_form():
    assert label_dnf("MIT OR Apache-2.0") == label_dnf("Apache-2.0 OR MIT")
    assert label_dnf("(MIT OR Apache-2.0) AND Unicode-3.0") == DNF(
        {frozenset({"MIT", "Unicode-3.0"}), frozenset({"Apache-2.0", "Unicode-3.0"})})
    assert label_dnf("LicenseRef-Foo") == label_dnf("LicenseRef-custom")
    assert label_dnf("GPL-2.0-only WITH Classpath-exception-2.0") == DNF(
        {frozenset({"GPL-2.0-only WITH Classpath-exception-2.0"})})


# --------------------------------------------------------------------------- #
# Report
# --------------------------------------------------------------------------- #
def report() -> None:
    results = score_all()
    n = len(results)
    exact = sum(r.exact for r in results)
    acc = sum(r.acceptable for r in results)
    dangerous = [r for r in results if r.dangerous]
    print(f"{n} strings  exact {exact} ({exact / n:.1%})  acceptable {acc} ({acc / n:.1%})  "
          f"dangerous {len(dangerous)}\n")
    print("== Dangerous (allows reuse that no acceptable reading allows) ==")
    for r in dangerous:
        print(f"  {r.raw[:60]!r:<64} got {r.actual[:40]:<40} want {r.expected}   [{'; '.join(r.dangerous)}]")
    print("\n== Wrong (not acceptable) ==")
    for r in results:
        if not r.acceptable and not r.dangerous:
            print(f"  {r.raw[:60]!r:<64} got {r.actual[:40]:<40} want {r.expected}")


if __name__ == "__main__":
    report()
