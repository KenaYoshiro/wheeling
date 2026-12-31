"""Licence rules: what you may do with a candidate, given *your* project's licence.

Two questions are answered here:

1. ``evaluate(candidate_licence, target)`` — for one candidate, which reuse
   modes (depend / vendor / reference) are allowed, and what obligations come
   with them?
2. ``check_combination(picks, target)`` — do all chosen licences work
   *together*? Two licences can each be fine alone and still clash
   (e.g. Apache-2.0 + GPL-2.0-only).

The rules are deliberately conservative and documented in
docs/license-policy.md. They are a screening tool, not legal advice.
"""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase
from itertools import combinations

from wheeling.licenses import spdx
from wheeling.models import CompatibilityIssue, LicenseVerdict
from wheeling.models import LicenseCategory as C
from wheeling.models import ReuseMode as M

ALL_MODES = [M.DEPEND, M.VENDOR, M.REFERENCE]
REFERENCE_ONLY = [M.REFERENCE]

# Which *target* licences can absorb code under a given copyleft licence.
# (candidate id -> set of target ids the combined work may be released under)
_GPL3_FAMILY = {"GPL-3.0-only", "GPL-3.0-or-later", "AGPL-3.0-only", "AGPL-3.0-or-later"}
COPYLEFT_TARGETS: dict[str, set[str]] = {
    "GPL-2.0-only": {"GPL-2.0-only", "GPL-2.0-or-later"},
    "GPL-2.0-or-later": {"GPL-2.0-only", "GPL-2.0-or-later"} | _GPL3_FAMILY,
    "GPL-3.0-only": _GPL3_FAMILY,
    "GPL-3.0-or-later": _GPL3_FAMILY,
    "AGPL-3.0-only": {"AGPL-3.0-only", "AGPL-3.0-or-later"},
    "AGPL-3.0-or-later": {"AGPL-3.0-only", "AGPL-3.0-or-later"},
    "LGPL-2.1-only": {"LGPL-2.1-only", "LGPL-2.1-or-later", "GPL-2.0-only", "GPL-2.0-or-later"} | _GPL3_FAMILY,
    "LGPL-2.1-or-later": {"LGPL-2.1-only", "LGPL-2.1-or-later", "LGPL-3.0-only", "LGPL-3.0-or-later",
                          "GPL-2.0-only", "GPL-2.0-or-later"} | _GPL3_FAMILY,
    "LGPL-3.0-only": {"LGPL-3.0-only", "LGPL-3.0-or-later"} | _GPL3_FAMILY,
    "LGPL-3.0-or-later": {"LGPL-3.0-only", "LGPL-3.0-or-later"} | _GPL3_FAMILY,
    "EPL-2.0": {"EPL-2.0"},
    "EPL-1.0": {"EPL-1.0"},
    "CC-BY-SA-4.0": {"CC-BY-SA-4.0", "GPL-3.0-only", "GPL-3.0-or-later"},
    "EUPL-1.2": {"EUPL-1.2", "GPL-2.0-only", "GPL-3.0-only", "AGPL-3.0-only", "MPL-2.0", "LGPL-2.1-only",
                 "LGPL-3.0-only", "EPL-1.0", "CC-BY-SA-4.0"},
}

# Pairs that cannot be combined in one distributed work, whatever the target.
_EPL_GPL = "EPL-2.0 is GPL-compatible only if the project names GPL as a Secondary License."
INCOMPATIBLE_PAIRS: dict[frozenset[str], str] = {
    frozenset({"Apache-2.0", "GPL-2.0-only"}):
        "Apache-2.0's patent and indemnity terms are incompatible with GPL-2.0-only.",
    frozenset({"GPL-2.0-only", "GPL-3.0-only"}): "GPL-2.0-only and GPL-3.0 cannot be combined.",
    frozenset({"GPL-2.0-only", "GPL-3.0-or-later"}): "GPL-2.0-only and GPL-3.0 cannot be combined.",
    frozenset({"GPL-2.0-only", "AGPL-3.0-only"}): "GPL-2.0-only and AGPL-3.0 cannot be combined.",
    frozenset({"GPL-2.0-only", "AGPL-3.0-or-later"}): "GPL-2.0-only and AGPL-3.0 cannot be combined.",
    frozenset({"GPL-2.0-only", "LGPL-3.0-only"}): "LGPL-3.0 code cannot be relicensed to GPL-2.0-only.",
    frozenset({"GPL-2.0-only", "LGPL-3.0-or-later"}): "LGPL-3.0 code cannot be relicensed to GPL-2.0-only.",
    frozenset({"GPL-2.0-only", "MPL-2.0"}): "Check MPL-2.0 for an 'Incompatible With Secondary Licenses' notice.",
    frozenset({"EPL-2.0", "GPL-3.0-only"}): _EPL_GPL,
    frozenset({"EPL-2.0", "GPL-2.0-only"}): _EPL_GPL,
    frozenset({"EPL-1.0", "GPL-2.0-only"}): "EPL-1.0 and GPL are incompatible.",
    frozenset({"EPL-1.0", "GPL-3.0-only"}): "EPL-1.0 and GPL are incompatible.",
    frozenset({"CDDL-1.0", "GPL-2.0-only"}): "CDDL-1.0 and GPL are incompatible.",
    frozenset({"CDDL-1.0", "GPL-3.0-only"}): "CDDL-1.0 and GPL are incompatible.",
}
# Pairs whose message is advisory rather than a hard error.
_ADVISORY = {frozenset({"GPL-2.0-only", "MPL-2.0"}), frozenset({"EPL-2.0", "GPL-3.0-only"}),
             frozenset({"EPL-2.0", "GPL-2.0-only"})}

# Exceptions that let you link a copyleft library into a differently licensed program, as long as
# the library itself stays under its licence. Value: (short name, open-source targets only?).
LINKING_EXCEPTIONS: dict[str, tuple[str, bool]] = {
    "Classpath-exception-2.0": ("Classpath exception", False),
    "GCC-exception-3.1": ("GCC Runtime Library exception", False),
    "GCC-exception-2.0": ("GCC linking exception", False),
    "Universal-FOSS-exception-1.0": ("Universal FOSS exception", True),
}
# Apache-2.0 WITH LLVM-exception waives the terms that clash with GPL-2.0-only.
_LLVM = "LLVM-exception"


@dataclass(frozen=True)
class LicenseRules:
    """Your organisation's licence policy, from wheeling.toml.

    ``allow`` and ``deny`` hold SPDX ids or glob patterns (``AGPL-*``), matched case-insensitively
    against each licence's id without its exception. Deny wins. ``internal_only`` means the project
    is never distributed, so the GPL family's obligations (triggered by distribution) don't apply;
    AGPL's do, because they're triggered by network use.
    """

    allow: tuple[str, ...] | None = None
    deny: tuple[str, ...] = ()
    internal_only: bool = False

    @staticmethod
    def _matches(lic: str, patterns: tuple[str, ...]) -> bool:
        return any(fnmatchcase(lic.lower(), p.lower()) for p in patterns)

    def blocked(self, lic: str) -> str | None:
        """Why the policy rules out this licence, or None."""
        b = spdx.base(lic)
        if self._matches(b, self.deny):
            return f"{b} is banned by your policy (wheeling.toml)."
        if self.allow is not None and not self._matches(b, self.allow):
            return f"{b} isn't on your policy's allow list (wheeling.toml)."
        return None


NO_RULES = LicenseRules()
_INTERNAL_NOTE = " This only matters if you distribute the project; your policy says it's internal-only."


def _exception(lic: str) -> str | None:
    return lic.split(" WITH ", 1)[1] if " WITH " in lic else None


OBLIGATIONS: dict[str, list[str]] = {
    "MIT": ["Keep the copyright notice and licence text."],
    "MIT-0": [],
    "ISC": ["Keep the copyright notice and licence text."],
    "BSD-2-Clause": ["Keep the copyright notice and licence text."],
    "BSD-3-Clause": ["Keep the copyright notice and licence text.",
                     "Don't use the authors' names to endorse your product."],
    "Apache-2.0": ["Keep the copyright notice and licence text.",
                   "Ship the project's NOTICE file if it has one.",
                   "Mark files you modified."],
    "Zlib": ["Don't misrepresent the origin; mark altered versions."],
    "BSL-1.0": ["Keep the licence text with source copies."],
    "ZPL-2.0": ["Keep the copyright notice and licence text; mark changed files."],
    "ZPL-2.1": ["Keep the copyright notice and licence text; mark changed files."],
    "PSF-2.0": ["Keep the PSF licence and copyright notice."],
    "MPL-2.0": ["Modified MPL files must stay MPL-2.0 and their source must be made available.",
                "Keep MPL code in separate files from your own code."],
    "LGPL-2.1-only": ["Use it as a separately replaceable library (dynamic linking).",
                      "Release changes you make to the library itself."],
    "LGPL-3.0-only": ["Use it as a separately replaceable library (dynamic linking).",
                      "Release changes you make to the library itself."],
    "EPL-2.0": ["Release source of modified EPL files."],
    "GPL-2.0-only": ["Release your whole project's source under a compatible GPL licence when you distribute it."],
    "GPL-3.0-only": ["Release your whole project's source under GPL-3.0-compatible terms when you distribute it."],
    "AGPL-3.0-only": ["Offer the full source to every user who interacts with it over a network."],
    "CC-BY-4.0": ["Give attribution."],
}
for _k in list(OBLIGATIONS):  # "-or-later" variants share obligations
    if _k.endswith("-only"):
        OBLIGATIONS.setdefault(_k.replace("-only", "-or-later"), OBLIGATIONS[_k])


def _target(target: str) -> tuple[str, C]:
    parsed = spdx.parse(target)
    if not parsed.alternatives:
        return "Proprietary", C.PROPRIETARY
    tid = spdx.base(parsed.alternatives[0][0])
    return tid, spdx.category(tid)


def _evaluate_single(lic: str, target_id: str, target_cat: C,
                     rules: LicenseRules = NO_RULES) -> tuple[list[M], list[str]]:
    """Allowed modes for one SPDX id. Returns (modes, warnings)."""
    if why := rules.blocked(lic):
        return REFERENCE_ONLY, [why]
    cat = spdx.category(lic)
    warnings: list[str] = []
    exc, lic = _exception(lic), spdx.base(lic)
    if exc == _LLVM and lic == "Apache-2.0":
        return ALL_MODES, warnings  # the LLVM exception removes the GPL-2.0-only conflict
    if exc in LINKING_EXCEPTIONS and cat in (C.STRONG_COPYLEFT, C.WEAK_COPYLEFT) \
            and target_id not in COPYLEFT_TARGETS.get(lic, set()):
        name, foss_only = LINKING_EXCEPTIONS[exc]
        if not (foss_only and target_cat == C.PROPRIETARY):
            return [M.DEPEND, M.REFERENCE], [
                f"{lic} with the {name}: you may link to it unchanged from a {target_id} project, "
                f"but copying its code into yours, or changing it, keeps those parts under {lic}."]
    if exc and exc not in LINKING_EXCEPTIONS:  # exceptions only grant more: the base licence is stricter
        warnings.append(f"The {exc} on {lic} isn't taken into account; it may allow more.")

    if cat in (C.PUBLIC_DOMAIN, C.PERMISSIVE):
        pair = frozenset({lic, target_id})
        if pair in INCOMPATIBLE_PAIRS and pair not in _ADVISORY:
            return REFERENCE_ONLY, [INCOMPATIBLE_PAIRS[pair]]
        return ALL_MODES, warnings

    if cat == C.WEAK_COPYLEFT:
        modes = [M.DEPEND, M.REFERENCE]
        if lic == "MPL-2.0" or target_id in COPYLEFT_TARGETS.get(lic, set()):
            modes.insert(1, M.VENDOR)  # MPL is file-level: vendoring is OK in separate files
        elif lic.startswith("LGPL"):
            warnings.append("Copying LGPL code into your own files would make them LGPL; depend on it instead.")
        if lic.startswith("EPL") or lic.startswith("CDDL"):
            pair = frozenset({lic, target_id})
            if pair in INCOMPATIBLE_PAIRS:
                warnings.append(INCOMPATIBLE_PAIRS[pair])
                if pair not in _ADVISORY:
                    return REFERENCE_ONLY, warnings
        return modes, warnings

    if cat in (C.STRONG_COPYLEFT, C.NETWORK_COPYLEFT):
        if target_id in COPYLEFT_TARGETS.get(lic, set()):
            return ALL_MODES, warnings
        if cat == C.NETWORK_COPYLEFT and target_id in {"GPL-3.0-only", "GPL-3.0-or-later"}:
            warnings.append("GPL-3.0 §13 allows combining with AGPL-3.0, but the AGPL parts keep their "
                            "network-use obligations.")
            return ALL_MODES, warnings
        if rules.internal_only and cat == C.STRONG_COPYLEFT:
            return ALL_MODES, [f"{lic} is allowed because your policy says this project is internal-only. "
                               f"If you ever distribute it, it must be released under {lic}-compatible terms."]
        what = "network copyleft (AGPL)" if cat == C.NETWORK_COPYLEFT else "strong copyleft (GPL family)"
        warnings.append(f"{lic} is {what}: using it would require releasing your project under a "
                        f"compatible licence, not {target_id}. Safe only to read for reference.")
        if cat == C.STRONG_COPYLEFT:
            warnings.append("GPL obligations are triggered by distribution; purely internal or server-side "
                            "use may be different. Get legal advice if you rely on this.")
        elif rules.internal_only:
            warnings.append("AGPL obligations are triggered by network use too, so internal-only use doesn't "
                            "lift them.")
        return REFERENCE_ONLY, warnings

    if cat == C.SOURCE_AVAILABLE:
        return REFERENCE_ONLY, [f"{lic} is source-available, not open source; usage is restricted by its terms."]

    if cat == C.NONE:
        return REFERENCE_ONLY, ["No licence: the code is 'all rights reserved' by default. "
                                "Read it for ideas, but don't copy or depend on it."]

    return REFERENCE_ONLY, [f"Unrecognised licence ‘{lic}’; review it manually before reusing."]


def evaluate(raw_license: str | None, target: str = "MIT", rules: LicenseRules = NO_RULES) -> LicenseVerdict:
    """Decide which reuse modes a candidate's licence permits for your project (and your policy)."""
    target_id, target_cat = _target(target)
    parsed = spdx.parse(raw_license)

    if not parsed.alternatives:
        modes, warnings = _evaluate_single("UNLICENSED", target_id, target_cat)
        return LicenseVerdict(expression=None, category=C.NONE, allowed_modes=modes,
                              warnings=parsed.warnings + warnings)

    # For "A OR B" the licensee may choose: evaluate each alternative, keep the best.
    best: tuple[int, list[str], list[M], list[str]] | None = None
    for alt in parsed.alternatives:
        mode_sets, warns = [], []
        for lic in alt:  # AND: every licence must allow the mode
            modes, w = _evaluate_single(lic, target_id, target_cat, rules)
            mode_sets.append(set(modes))
            warns += w
        allowed = [m for m in ALL_MODES if all(m in s for s in mode_sets)] or REFERENCE_ONLY
        rank = len(allowed) * 10 - len(warns)
        if best is None or rank > best[0]:
            best = (rank, alt, allowed, warns)

    assert best is not None
    _, alt, allowed, warns = best
    # The strictest category among the required licences describes the alternative.
    order = list(C)
    cat = max((spdx.category(lic) for lic in alt), key=order.index)
    obligations = [o for lic in alt for o in OBLIGATIONS.get(spdx.base(lic), [])]
    return LicenseVerdict(
        expression=parsed.expression,
        chosen=" AND ".join(alt) if len(parsed.alternatives) > 1 else None,
        category=cat,
        allowed_modes=allowed,
        obligations=list(dict.fromkeys(obligations)),
        warnings=list(dict.fromkeys(parsed.warnings + warns)),
    )


def check_combination(picks: list[tuple[str, str | None]], target: str = "MIT",
                      rules: LicenseRules = NO_RULES) -> list[CompatibilityIssue]:
    """Check that the licences of every component you *depend on or vendor* coexist.

    ``picks`` is a list of (component_name, spdx_expression_or_None). With ``rules.internal_only``
    the conflicts that only matter when you distribute the project become warnings (AGPL's don't).
    """
    target_id, _ = _target(target)
    flat: list[tuple[str, str]] = []
    for comp, expr in picks:
        parsed = spdx.parse(expr)
        if parsed.alternatives:
            # Use the alternative evaluate() would pick, to match per-candidate decisions.
            verdict = evaluate(expr, target, rules)
            chosen = (verdict.chosen or parsed.alternatives[0][0]).split(" AND ")
            flat += [(comp, lic) for lic in chosen]

    issues: list[CompatibilityIssue] = []
    seen: set[frozenset[str]] = set()
    for (c1, x1), (c2, x2) in combinations(flat + [("your project", target_id)], 2):
        l1, l2 = spdx.base(x1), spdx.base(x2)
        pair = frozenset({l1, l2})
        if _LLVM in (_exception(x1), _exception(x2)) and pair == frozenset({"Apache-2.0", "GPL-2.0-only"}):
            continue
        # A linking exception on the copyleft side (GPL-2.0 WITH Classpath-exception, the JDK's own
        # licence) leaves the other components' licences alone when you depend on it unchanged.
        if any(spdx.category(spdx.base(x)) in (C.STRONG_COPYLEFT, C.WEAK_COPYLEFT)
               and _exception(x) in LINKING_EXCEPTIONS and not LINKING_EXCEPTIONS[_exception(x)][1] for x in (x1, x2)):
            continue
        if l1 == l2 or pair in seen or pair not in INCOMPATIBLE_PAIRS:
            continue
        seen.add(pair)
        internal = rules.internal_only and not any(spdx.category(x) == C.NETWORK_COPYLEFT for x in pair)
        issues.append(CompatibilityIssue(
            severity="warning" if pair in _ADVISORY or internal else "error",
            licenses=sorted(pair), components=sorted({c1, c2}),
            message=INCOMPATIBLE_PAIRS[pair] + (_INTERNAL_NOTE if internal else ""),
        ))

    # Any copyleft component dictates the licence of the whole distributed work.
    for comp, full in flat:
        lic, exc = spdx.base(full), _exception(full)
        cat = spdx.category(lic)
        if cat in (C.STRONG_COPYLEFT, C.NETWORK_COPYLEFT) and target_id not in COPYLEFT_TARGETS.get(lic, set()):
            if exc in LINKING_EXCEPTIONS:
                issues.append(CompatibilityIssue(
                    severity="warning", licenses=[lic, target_id], components=[comp, "your project"],
                    message=f"{comp} is {full}: depend on it unchanged; don't copy its code into your project.",
                ))
                continue
            if rules.internal_only and cat == C.STRONG_COPYLEFT:
                issues.append(CompatibilityIssue(
                    severity="warning", licenses=[lic, target_id], components=[comp, "your project"],
                    message=f"{comp} is {lic}: fine while your project is internal-only; distributing it "
                            f"would require a {lic}-compatible licence instead of {target_id}.",
                ))
                continue
            issues.append(CompatibilityIssue(
                severity="error", licenses=[lic, target_id], components=[comp, "your project"],
                message=f"{comp} is {lic}; your project would need a compatible licence instead of {target_id}.",
            ))
    return issues
