"""Stage 4: pick *how* to reuse each candidate, then score it.

Preferred mode depends on what the candidate is:
- a package in your stack's registry -> DEPEND
- a repository (GitHub, GitLab, Codeberg) -> VENDOR (copy what you need, keep notices)
The licence then caps it: if the preferred mode isn't allowed we fall back to the
next allowed one (DEPEND -> VENDOR -> REFERENCE). Archived/stale projects are
downgraded to REFERENCE because you'd own every future fix, and so are repositories
hardly anyone uses: nobody has vetted the code you'd copy. What looks like a malware
lure is DO_NOT_USE.
"""

from __future__ import annotations

from wheeling.licenses import NO_RULES, LicenseRules, evaluate
from wheeling.models import FORGES, Advisory, Candidate, DependencyCheck, Evaluation, LicenseCategory, RepoInfo, Source
from wheeling.models import ReuseMode as M
from wheeling.policy import DEFAULT, Policy
from wheeling.search.base import STACK_REGISTRY
from wheeling.trust import BELOW_MINIMUM, LURE, assess

MODE_BONUS = {M.DEPEND: 0.2, M.VENDOR: 0.12, M.REFERENCE: 0.0, M.DO_NOT_USE: -1.0}
FALLBACK = [M.DEPEND, M.VENDOR, M.REFERENCE]


def relevance(rank: int) -> float:
    """The part of the score that comes from a candidate's place in the results; 0 = best match."""
    return 0.35 / (1 + rank)


def preferred_mode(c: Candidate, stack: str) -> M:
    if c.is_package and STACK_REGISTRY.get(stack.lower()) == c.source.value:
        return M.DEPEND
    return M.VENDOR


AS_REPORTED = object()
SERIOUS = ("critical", "high")
ADVISORY_PENALTY = 0.1   # per high/critical advisory affecting the latest version, capped below
MAX_ADVISORY_PENALTY = 0.3
NAMED = 3  # dependencies named in a reason before "and N more"


def _names(items: list[str]) -> str:
    more = f" and {len(items) - NAMED} more" if len(items) > NAMED else ""
    return ", ".join(items[:NAMED]) + more


def _dependency_reasons(deps: DependencyCheck, version: str | None, target_license: str,
                        rules: LicenseRules = NO_RULES, source: Source | None = None) -> tuple[bool, list[str]]:
    """(blocked, reasons): blocked when a dependency's licence doesn't let your project depend on it,
    or your policy rules it out."""
    blocking, banned, unknown = [], [], []
    for d in deps.dependencies:
        label = " ".join(filter(None, [d.name, d.version]))
        detail = f"{label} ({d.license}{'' if d.direct else ', indirect'})"
        v = evaluate(d.license, target_license, rules)
        if v.category in (LicenseCategory.NONE, LicenseCategory.UNKNOWN):
            unknown.append(label)
        elif M.DEPEND not in v.allowed_modes:
            (blocking if M.DEPEND not in evaluate(d.license, target_license).allowed_modes else banned).append(detail)
    reasons = []
    if blocking:
        reasons.append(f"Depends on {_names(blocking)}, which a {target_license} project can't depend on: "
                       "reference only.")
    if banned:
        reasons.append(f"Depends on {_names(banned)}, which your policy doesn't allow: reference only.")
    if unknown:
        one = len(unknown) == 1
        reasons.append(f"No recognised licence for {len(unknown)} dependenc{'y' if one else 'ies'} "
                       f"({_names(unknown)}); check {'it' if one else 'them'} before you ship.")
    if deps.source == "registry" and source == Source.CRATES:
        reasons.append("Only the direct dependencies crates.io lists were checked; their own dependencies weren't.")
    elif deps.source == "registry":
        reasons.append("Only direct dependencies were checked: deps.dev has no dependency tree for this package.")
    elif deps.source == "repository" and deps.manifest == "go.mod":
        reasons.append("Dependencies are the modules its go.mod requires at HEAD."
                       + (" It predates Go 1.17, so indirect ones may be missing." if deps.approximate else ""))
    elif deps.source == "repository":
        reasons.append(f"Only the direct dependencies in its {deps.manifest} were checked; their own "
                       "dependencies weren't.")
    elif deps.source == "go.mod" and deps.approximate:
        reasons.append("Its go.mod predates Go 1.17, so it may not list every indirect dependency.")
    elif deps.approximate:
        reasons.append(f"Dependencies are from {deps.version}, the newest release deps.dev has resolved; "
                       f"{version or 'the latest version'} may differ.")
    return bool(blocking or banned), reasons


def evaluate_candidate(c: Candidate, stack: str, target_license: str,
                       policy: Policy | None = None, license_raw: object = AS_REPORTED,
                       advisories: list[Advisory] | None = None,
                       dependencies: DependencyCheck | None = None,
                       repo: RepoInfo | None = None) -> Evaluation:
    """Score one candidate.

    ``license_raw`` overrides the licence the source reported (after the repository's LICENSE file
    was checked); the candidate itself is left unchanged. ``advisories`` are the known
    vulnerabilities in its latest version: a critical one with no fixed release means do not use;
    other high or critical ones lower the score. ``dependencies`` is its dependency tree: a
    dependency your project can't depend on (GPL for an MIT project, say) makes it reference only.
    ``policy`` adds your licence rules and health minimums (wheeling.toml). ``repo`` is its GitHub
    repository's data: archived, recent commits, open issues (finished vs abandoned).
    """
    policy = policy or DEFAULT
    raw = c.license_raw if license_raw is AS_REPORTED else license_raw
    lic = evaluate(raw if isinstance(raw, str) else None, target_license, policy.rules)
    trust = assess(c, policy.trust, repo)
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

    if any(f.startswith(BELOW_MINIMUM) for f in trust.flags) and mode in (M.DEPEND, M.VENDOR):
        reasons.append("Below your policy's minimum adoption: reference only.")
        mode = M.REFERENCE

    # A minimum in the policy file replaces this one, so it can also be lowered.
    if (c.source in FORGES and policy.trust.required_stars is None and c.stars is not None
            and c.stars < policy.trust.min_stars and mode in (M.DEPEND, M.VENDOR)):
        reasons.append(f"Only {c.stars} star{'' if c.stars == 1 else 's'}: too little used to copy code from; "
                       "reference only.")
        mode = M.REFERENCE

    if lic.category == LicenseCategory.SOURCE_AVAILABLE:
        mode = M.DO_NOT_USE if c.source not in FORGES else M.REFERENCE

    if dependencies is not None:
        blocked, notes = _dependency_reasons(dependencies, c.latest_version, target_license, policy.rules,
                                            c.source)
        reasons += notes
        if blocked and mode in (M.DEPEND, M.VENDOR):
            mode = M.REFERENCE

    if any(f.startswith(LURE) for f in trust.flags):
        reasons.append("Looks like a malware lure: hardly used, and its description links to a download "
                       "elsewhere. Don't open that link.")
        mode = M.DO_NOT_USE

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

    score = round(relevance(c.search_rank) + 0.45 * trust.score + MODE_BONUS[mode] - penalty, 3)
    return Evaluation(candidate=c, license=lic, trust=trust, reuse_mode=mode, score=score, reasons=reasons,
                      advisories=advisories, dependencies=dependencies)
