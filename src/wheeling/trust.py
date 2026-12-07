"""Stage 3b: is this candidate healthy enough to build on?

Uses signals every provider gives: activity date, archived flag, stars and
downloads. A policy file can add hard minimums (``required_*``) and a shorter
maximum age. Security advisories are checked later, on would-be picks only
(advisories.py).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from wheeling.models import Candidate, TrustReport, utcnow

BELOW_MINIMUM = "below your policy's minimum"


@dataclass
class TrustPolicy:
    stale_days: int = 730          # no activity for 2 years -> stale (reference only)
    slow_days: int = 365
    min_stars: int = 20            # below: flagged "low adoption" (soft)
    min_monthly_downloads: int = 1_000
    required_stars: int | None = None              # from a policy file: below = reference only
    required_monthly_downloads: int | None = None


def assess(c: Candidate, policy: TrustPolicy | None = None) -> TrustReport:
    p = policy or TrustPolicy()
    flags: list[str] = []

    days = (utcnow() - c.last_activity).days if c.last_activity else None
    if c.archived:
        flags.append("archived")
        maintenance = 0.0
    elif days is None:
        flags.append("activity-unknown")
        maintenance = 0.4
    elif days > p.stale_days:
        flags.append(f"stale ({days} days since last activity)")
        maintenance = 0.15
    elif days > p.slow_days:
        flags.append(f"slow ({days} days since last activity)")
        maintenance = 0.55
    else:
        maintenance = 1.0 - 0.3 * (days / p.slow_days)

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

    # Hard minimums judge the signals the source gives (stars for GitHub, downloads for registries).
    if p.required_stars is not None and c.stars is not None and c.stars < p.required_stars:
        flags.append(f"{BELOW_MINIMUM} ({c.stars} stars < {p.required_stars})")
    if (p.required_monthly_downloads is not None and c.monthly_downloads is not None
            and c.monthly_downloads < p.required_monthly_downloads):
        flags.append(f"{BELOW_MINIMUM} ({c.monthly_downloads:,} downloads/month < "
                     f"{p.required_monthly_downloads:,})")

    score = round(0.55 * maintenance + 0.45 * popularity, 3)
    return TrustReport(score=score, days_since_activity=days, flags=flags)
