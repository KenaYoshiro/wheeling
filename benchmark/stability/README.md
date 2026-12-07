# Stability benchmark: finished vs abandoned (task 2.9)

A library with no release in two years isn't necessarily abandoned. Small, complete libraries
(`sortedcontainers`, `text-unidecode`) rarely need one, and some well-kept projects (`six`,
`colorama`) release rarely while their repository still gets commits. v0.1 marked all of them
stale ("reference only") and, because it only knew a package's release date, never noticed a
package whose repository was archived.

## The rule

For a candidate with no release or commit for longer than 730 days (or the policy's
`max_age_days`), wheeling looks at its GitHub repository (`GET /repos/{owner}/{repo}`, the same
request as the licence check):

| Signal | Verdict |
|---|---|
| Repository archived | **archived**: reference only (also for recent releases) |
| Commits within the window | **active**: not downgraded |
| ≥ 1M downloads/month (≥ 1,000 stars for a GitHub repository) and ≤ 25 open issues or ≤ 5% of its stars | **finished**: not downgraded, slightly lower health score |
| No repository link, ≥ 50M downloads/month | **finished** (the repository couldn't be checked) |
| Anything else | **stale**: reference only |

## Data

`packages.csv` lists 31 PyPI packages labelled `usable` or `abandoned`, each with the reason.
Abandoned means archived, replaced by a successor, or with no release for years and the project
saying so. Packages whose status is debatable (`toml`, `ply`, `appdirs`, `py`, `pyinotify`) are
left out rather than guessed.

`collect.py` snapshots the live signals into `snapshot.json`; `tests/test_stability_benchmark.py`
replays it offline.

## Results (snapshot of 2026-12-07)

| | Correct |
|---|---|
| v0.1 (release date only) | 22/31 |
| This rule | **31/31** |

Fixed: 8 stable libraries no longer downgraded (`six`, `colorama`, `html5lib`, `blinker`,
`itsdangerous`, `ordered-set`, `text-unidecode`, `sortedcontainers`), and `elasticsearch-dsl`,
archived but recently released, is now caught.

The thresholds were chosen with this sample in view, so 31/31 overstates accuracy. A holdout of
12 packages, with expectations written down before running the rule, scored **11/12**:

| Package | Expected | Got |
|---|---|---|
| pyserial, ptyprocess, mccabe, python-magic | usable | active |
| pexpect | usable | active |
| pyperclip, webcolors | usable | slow (not quiet long enough to need the rule) |
| flask-bootstrap, flask-uploads | abandoned | stale |
| pysftp | abandoned | stale (no repository link; 10M downloads/month is below the bar) |
| django-rest-swagger | abandoned | archived |
| **PyPDF2** | abandoned | **active** ✗ |

## Known limits

- **Renamed packages.** PyPDF2's PyPI page links to the repository of its successor, `pypdf`,
  which is very active, so the old name looks active too.
- **Deprecated but not archived.** A project that says "use X instead" in its README without
  archiving the repository is judged on activity and issues only.
- Each verdict is a snapshot: download counts and open issues change, so re-run `collect.py`
  before tuning the thresholds again.
