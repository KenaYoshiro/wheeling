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
from wheeling.models import Candidate, Evaluation, LicenseCategory, Source
from wheeling.models import ReuseMode as M
from wheeling.search.base import STACK_REGISTRY
from wheeling.trust import TrustPolicy, assess

MODE_BONUS = {M.DEPEND: 0.2, M.VENDOR: 0.12, M.REFERENCE: 0.0, M.DO_NOT_USE: -1.0}
FALLBACK = [M.DEPEND, M.VENDOR, M.REFERENCE]


def preferred_mode(c: Candidate, stack: str) -> M:
    if c.is_package and STACK_REGISTRY.get(stack.lower()) == c.source.value:
        return M.DEPEND
    return M.VENDOR


_AS_REPORTED = object()


def evaluate_candidate(c: Candidate, stack: str, target_license: str,
                       policy: TrustPolicy | None = None, license_raw: object = _AS_REPORTED) -> Evaluation:
    """Score one candidate. ``license_raw`` overrides the licence the source reported (used after the
    repository's LICENSE file has been checked); the candidate itself is left unchanged."""
    raw = c.license_raw if license_raw is _AS_REPORTED else license_raw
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

    relevance = 1 / (1 + c.search_rank)
    score = round(0.35 * relevance + 0.45 * trust.score + MODE_BONUS[mode], 3)
    return Evaluation(candidate=c, license=lic, trust=trust, reuse_mode=mode, score=score, reasons=reasons)
