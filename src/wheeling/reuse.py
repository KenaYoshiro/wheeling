"""Stage 4: pick *how* to reuse each candidate, then score it.

Preferred mode depends on what the candidate is:
- a package in your stack's registry -> DEPEND
- a GitHub repo                      -> VENDOR (copy what you need, keep notices)
The licence then caps it: if the preferred mode isn't allowed we fall back to the
next allowed one (DEPEND -> VENDOR -> REFERENCE). Archived/stale projects are
downgraded to REFERENCE because you'd own every future fix.
"""

from __future__ import annotations

from wheeling.licenses import evaluate
from wheeling.models import Advisory, Candidate, Evaluation, LicenseCategory, Source
from wheeling.models import ReuseMode as M
from wheeling.search.base import STACK_REGISTRY
from wheeling.trust import TrustPolicy, assess

MODE_BONUS = {M.DEPEND: 0.2, M.VENDOR: 0.12, M.REFERENCE: 0.0, M.DO_NOT_USE: -1.0}
FALLBACK = [M.DEPEND, M.VENDOR, M.REFERENCE]


def preferred_mode(c: Candidate, stack: str) -> M:
    if c.is_package and STACK_REGISTRY.get(stack.lower()) == c.source.value:
        return M.DEPEND
    return M.VENDOR


AS_REPORTED = object()
SERIOUS = ("critical", "high")
ADVISORY_PENALTY = 0.1   # per high/critical advisory affecting the latest version, capped below
MAX_ADVISORY_PENALTY = 0.3


def evaluate_candidate(c: Candidate, stack: str, target_license: str,
                       policy: TrustPolicy | None = None, license_raw: object = AS_REPORTED,
                       advisories: list[Advisory] | None = None) -> Evaluation:
    """Score one candidate.

    ``license_raw`` overrides the licence the source reported (after the repository's LICENSE file
    was checked); the candidate itself is left unchanged. ``advisories`` are the known
    vulnerabilities in its latest version: a critical one with no fixed release means do not use;
    other high or critical ones lower the score.
    """
    raw = c.license_raw if license_raw is AS_REPORTED else license_raw
    lic = evaluate(raw if isinstance(raw, str) else None, target_license)
    trust = assess(c, policy)
    reasons: list[str] = []

    want = preferred_mode(c, stack)
    start = FALLBACK.index(want)
    mode = next((m for m in FALLBACK[start:] if m in lic.allowed_modes), M.REFERENCE)
    if mode != want:
        reasons.append(f"Licence allows {mode.value} but not {want.value}.")

    if "archived" in trust.flags or any(f.startswith("stale") for f in trust.flags):
        if mode != M.REFERENCE:
            reasons.append("Unmaintained: downgraded to reference only.")
        mode = M.REFERENCE

    if lic.category == LicenseCategory.SOURCE_AVAILABLE:
        mode = M.DO_NOT_USE if c.source != Source.GITHUB else M.REFERENCE

    penalty = 0.0
    if advisories:
        unfixed_critical = [a for a in advisories if a.severity == "critical" and not a.fixed_in]
        serious = [a for a in advisories if a.severity in SERIOUS]
        version = c.latest_version or "the latest version"
        if unfixed_critical:
            ids = ", ".join(a.id for a in unfixed_critical)
            reasons.append(f"Critical vulnerability with no fixed release in {version} ({ids}): do not use.")
            mode = M.DO_NOT_USE
        elif serious:
            one = len(serious) == 1
            reasons.append(f"{len(serious)} high or critical vulnerabilit{'y affects' if one else 'ies affect'} "
                           f"{version}; check the advisories before relying on it.")
        if len(advisories) > len(serious):
            n = len(advisories) - len(serious)
            reasons.append(f"{n} lower-severity advisor{'y affects' if n == 1 else 'ies affect'} {version}.")
        penalty = min(MAX_ADVISORY_PENALTY, ADVISORY_PENALTY * len(serious))

    relevance = 1 / (1 + c.search_rank)
    score = round(0.35 * relevance + 0.45 * trust.score + MODE_BONUS[mode] - penalty, 3)
    return Evaluation(candidate=c, license=lic, trust=trust, reuse_mode=mode, score=score, reasons=reasons,
                      advisories=advisories)
