"""Finished vs abandoned (task 2.9): replay benchmark/stability/snapshot.json through the scoring.

Libraries known to be stable must stay usable; archived and abandoned ones must still be
downgraded. The snapshot holds the live signals at collection time (benchmark/stability/collect.py),
replayed relative to today.
"""

import csv
import json
from datetime import timedelta
from pathlib import Path

import pytest

from wheeling.models import Candidate, RepoInfo, Source, utcnow
from wheeling.models import ReuseMode as M
from wheeling.reuse import evaluate_candidate
from wheeling.trust import TrustPolicy, assess

BENCH = Path(__file__).parent.parent / "benchmark" / "stability"
SNAPSHOT = json.loads((BENCH / "snapshot.json").read_text())["packages"]
LABELS = {r["name"]: r for r in csv.DictReader((BENCH / "packages.csv").open())}


def ago(days: int | None):
    return utcnow() - timedelta(days=days) if days is not None else None


def replay(name: str) -> tuple[Candidate, RepoInfo | None]:
    s = SNAPSHOT[name]
    repo = s["repo"]
    c = Candidate(source=Source.PYPI, name=name, url=f"https://pypi.org/project/{name}/", license_raw="MIT",
                  monthly_downloads=s["downloads"], last_activity=ago(s["release_days"]), is_package=True,
                  repository=f"https://github.com/{repo['full_name']}" if repo else None)
    info = RepoInfo(full_name=repo["full_name"], license="MIT", archived=repo["archived"],
                    pushed_at=ago(repo["push_days"]), stars=repo["stars"],
                    open_issues=repo["open_issues"]) if repo else None
    return c, info


def test_every_labelled_package_has_a_snapshot():
    assert set(LABELS) == set(SNAPSHOT)


@pytest.mark.parametrize("name", sorted(LABELS))
def test_benchmark(name):
    c, info = replay(name)
    e = evaluate_candidate(c, "python", "MIT", repo=info)
    usable = e.reuse_mode == M.DEPEND
    assert usable == (LABELS[name]["expected"] == "usable"), (name, e.trust.status, e.trust.flags)


def test_benchmark_report(capsys):
    """Before (v0.1: last release older than 730 days = stale; PyPI packages never seen as archived)
    and after. Printed for benchmark/stability/README.md."""
    before = after = 0
    lines = []
    for name in sorted(LABELS, key=lambda n: (LABELS[n]["expected"], n)):
        c, info = replay(name)
        want = LABELS[name]["expected"] == "usable"
        old = (SNAPSHOT[name]["release_days"] or 0) <= 730
        new = assess(c, TrustPolicy(), info)
        before += old == want
        after += (new.status not in ("stale", "archived")) == want
        lines.append(f"| {name} | {LABELS[name]['expected']} | {'usable' if old else 'stale'} | {new.status} |")
    with capsys.disabled():
        print(f"\nstability benchmark: before {before}/{len(lines)}, after {after}/{len(lines)}")
        print("\n".join(lines))
    assert after == len(lines)
