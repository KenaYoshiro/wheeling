"""Stage 3b: is this candidate healthy enough to build on?

Uses signals every provider gives: activity date, archived flag, stars and
downloads, plus the repository's own data when wheeling has looked it up. A
policy file can add hard minimums (``required_*``) and a shorter maximum age.
Security advisories are checked later, on would-be picks only (advisories.py).

Finished vs abandoned (task 2.9). No release for a long time doesn't mean
abandoned: small, done libraries (sortedcontainers, text-unidecode) rarely need
one. A long-quiet candidate is

- **archived** if its repository is archived: abandoned, reference only;
- **active** if its repository had commits recently, even without a release;
- **finished** if it's still widely used and has few open issues: nothing much
  is left to fix. Without a repository to look at, only very high usage counts;
- **stale** otherwise: reference only.

The thresholds are tuned on benchmark/stability/ (see its README).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from wheeling.models import FORGES, Candidate, RepoInfo, TrustReport, utcnow

BELOW_MINIMUM = "below your policy's minimum"
LURE = "looks like a malware lure"
# "Setup & download: https://telegra.ph/…": code hosts are full of copied projects whose description
# sends people to a download elsewhere.
_LURE = re.compile(r"\bdownload\w*\b[^\n]{0,40}?https?://(?!(?:www\.)?(?:github|gitlab|codeberg)\.)"
                   r"|\btelegra\.ph/", re.I)


@dataclass
class TrustPolicy:
    stale_days: int = 730          # no activity for 2 years -> stale (reference only)
    slow_days: int = 365
    min_stars: int = 20            # below: "low adoption"; a repository is then reference only
    min_monthly_downloads: int = 1_000
    required_stars: int | None = None              # from a policy file: below = reference only
    required_monthly_downloads: int | None = None
    # Finished vs abandoned, for candidates quiet for longer than stale_days:
    finished_downloads: int = 1_000_000            # "still widely used" (packages)
    finished_stars: int = 1_000                    # "still widely used" (repositories, no downloads)
    finished_unchecked_downloads: int = 50_000_000  # widely used enough without a repository to look at
    finished_open_issues: int = 25                 # "few open issues": at most this many…
    finished_issue_ratio: float = 0.05             # …or at most this share of the stars


def _days(when) -> int | None:
    return (utcnow() - when).days if when else None


def _quiet(c: Candidate, repo: RepoInfo | None, p: TrustPolicy, days: int) -> tuple[str, float, str]:
    """(status, maintenance score, flag) for a candidate with no release or commit for ``days``."""
    push = _days(repo.pushed_at) if repo else None
    if c.source not in FORGES and push is not None and push <= p.stale_days:
        return "active", 0.55, f"no release for {days} days, but commits {push} days ago"

    stars = repo.stars if repo and repo.stars is not None else c.stars
    open_issues = repo.open_issues if repo and repo.open_issues is not None else c.open_issues
    if c.source in FORGES or c.monthly_downloads is None:    # Go modules have no download counts
        popular = (stars or 0) >= p.finished_stars
    else:
        popular = (c.monthly_downloads or 0) >= p.finished_downloads
    if open_issues is not None:
        few_issues = open_issues <= max(p.finished_open_issues, p.finished_issue_ratio * (stars or 0))
        if popular and few_issues:
            return "finished", 0.6, (f"finished ({days} days without changes, but widely used and only "
                                     f"{open_issues} open issues)")
    elif (c.monthly_downloads or 0) >= p.finished_unchecked_downloads:
        return "finished", 0.6, (f"finished ({days} days without a release, but {c.monthly_downloads:,} "
                                 "downloads/month; its repository wasn't checked)")
    return "stale", 0.15, f"stale ({days} days since last activity)"


def assess(c: Candidate, policy: TrustPolicy | None = None, repo: RepoInfo | None = None) -> TrustReport:
    """``repo`` is the candidate's repository data, when it has been looked up (verify step)."""
    p = policy or TrustPolicy()
    flags: list[str] = []

    days = _days(c.last_activity)
    if c.archived or (repo is not None and repo.archived):
        flags.append("archived")
        status, maintenance = "archived", 0.0
    elif days is None:
        flags.append("activity-unknown")
        status, maintenance = "unknown", 0.4
    elif days > p.stale_days:
        status, maintenance, flag = _quiet(c, repo, p, days)
        flags.append(flag)
    elif days > p.slow_days:
        flags.append(f"slow ({days} days since last activity)")
        status, maintenance = "slow", 0.55
    else:
        status, maintenance = "active", 1.0 - 0.3 * (days / p.slow_days)

    # Popularity on a log scale: 10k stars or 10M monthly downloads ~= 1.0
    pop_signals = []
    if c.stars is not None:
        pop_signals.append(min(1.0, math.log10(c.stars + 1) / 4))
        if c.stars < p.min_stars:
            flags.append(f"low adoption ({c.stars} stars)")
    if c.monthly_downloads is not None:
        pop_signals.append(min(1.0, math.log10(c.monthly_downloads + 1) / 7))
        if c.monthly_downloads < p.min_monthly_downloads:
            flags.append(f"low adoption ({c.monthly_downloads} downloads/month)")
    popularity = max(pop_signals) if pop_signals else 0.3

    if any(f.startswith("low adoption") for f in flags) and _LURE.search(c.description or ""):
        flags.append(f"{LURE} (hardly used, and its description links to a download elsewhere)")

    # Hard minimums judge the signals the source gives (stars for repositories, downloads for registries).
    if p.required_stars is not None and c.stars is not None and c.stars < p.required_stars:
        flags.append(f"{BELOW_MINIMUM} ({c.stars} stars < {p.required_stars})")
    if (p.required_monthly_downloads is not None and c.monthly_downloads is not None
            and c.monthly_downloads < p.required_monthly_downloads):
        flags.append(f"{BELOW_MINIMUM} ({c.monthly_downloads:,} downloads/month < "
                     f"{p.required_monthly_downloads:,})")

    score = round(0.55 * maintenance + 0.45 * popularity, 3)
    return TrustReport(score=score, days_since_activity=days, status=status, flags=flags)
