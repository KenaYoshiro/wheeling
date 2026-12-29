from __future__ import annotations

from collections import Counter

from wheeling.models import Advisory, BuildPlan, ComponentPlan, DependencyCheck, Evaluation

MODE_LABEL = {"depend": "📦 depend", "vendor": "📁 vendor", "reference": "👀 reference only",
              "do-not-use": "⛔ do not use"}


def _metric(e: Evaluation) -> str:
    c = e.candidate
    bits = []
    if c.stars is not None:
        bits.append(f"★ {c.stars:,}")
    if c.monthly_downloads is not None:
        bits.append(f"{c.monthly_downloads:,} dl/mo")
    if e.trust.days_since_activity is not None:
        bits.append(f"active {e.trust.days_since_activity}d ago")
    if e.advisories:
        worst = e.advisories[0].severity
        bits.append(f"⚠️ {len(e.advisories)} advisor{'y' if len(e.advisories) == 1 else 'ies'} ({worst})")
    return " · ".join(bits) or "—"


def _advisory_line(a: Advisory) -> str:
    fix = f"fixed in {', '.join(a.fixed_in)}" if a.fixed_in else "**no fixed release**"
    score = f", CVSS {a.cvss}" if a.cvss is not None else ""
    return f"[{a.id}]({a.url}) ({a.severity}{score}, {fix}): {a.summary or 'no summary'}"


def _dependency_line(d: DependencyCheck) -> str:
    if not d.dependencies:
        return "Dependencies: none."
    direct = sum(x.direct for x in d.dependencies)
    counts = Counter(x.license or "no licence found" for x in d.dependencies)
    lics = ", ".join(f"{lic} ×{n}" if n > 1 else lic for lic, n in counts.most_common())
    whole_tree = d.source in ("deps.dev", "go.mod") or direct < len(d.dependencies)
    scope = f"{len(d.dependencies)} ({direct} direct)" if whole_tree else f"{direct} direct"
    if d.source == "repository":
        scope += f" (from {d.manifest})"
    return f"Dependencies: {scope}, licensed {lics}."


def to_markdown(plan: BuildPlan) -> str:
    L: list[str] = [
        "# Build plan", "",
        f"**Idea:** {plan.idea}  ", f"**Stack:** {plan.stack} · **Your licence:** {plan.target_license}", "",
        *([f"**Policy:** {plan.policy['source']}: {plan.policy['summary']}", ""] if plan.policy else []),
        f"**{len(plan.reused)}** of {len(plan.components)} components can reuse existing open source; "
        f"**{len(plan.to_write)}** need new code.", "",
    ]

    if plan.warnings:
        L += ["## ⚠️ Search incomplete", "",
              "Some searches or checks failed, so better candidates may be missing. Re-run later to fill the gaps.", ""]
        L += [f"- {w}" for w in plan.warnings] + [""]

    errors = [i for i in plan.compatibility if i.severity == "error"]
    if plan.compatibility:
        L += ["## ⚠️ Licence compatibility", ""]
        for i in plan.compatibility:
            icon = "❌" if i.severity == "error" else "⚠️"
            L.append(f"- {icon} **{' + '.join(i.licenses)}** ({', '.join(i.components)}): {i.message}")
        L.append("")
    elif plan.reused:
        L += ["## ✅ Licence compatibility", "", "No conflicts found between the chosen components "
              "and your licence.", ""]

    flagged = [cp.pick for cp in plan.components if cp.pick and cp.pick.advisories]
    if flagged:
        L += ["## ⚠️ Security advisories", "",
              "Known vulnerabilities in the latest version of these picks (from OSV.dev):", ""]
        for e in flagged:
            label = " ".join(filter(None, [e.candidate.name, e.candidate.latest_version]))
            L.append(f"- **{label}**")
            L += [f"  - {_advisory_line(a)}" for a in e.advisories or []]
        L.append("")

    L += ["## Components", "", "| Component | Pick | How | Licence | Health |", "|---|---|---|---|---|"]
    for cp in plan.components:
        if cp.pick:
            e = cp.pick
            L.append(f"| {cp.component.name} | [{e.candidate.name}]({e.candidate.url}) | "
                     f"{MODE_LABEL[e.reuse_mode.value]} | {e.license.expression or 'none'} | {_metric(e)} |")
        else:
            L.append(f"| {cp.component.name} | — | ✍️ write it | — | — |")
    L.append("")

    L += ["## Details", ""]
    for cp in plan.components:
        L.append(f"### {cp.component.name}")
        L.append(f"_{cp.component.description}_\n")
        if cp.pick:
            e = cp.pick
            L.append(f"**Pick:** [{e.candidate.name}]({e.candidate.url}) — {e.candidate.description}")
            for note in e.reasons + e.license.warnings + e.trust.flags:
                L.append(f"- {note}")
            if e.dependencies is not None:
                L.append(f"- {_dependency_line(e.dependencies)}")
        else:
            L.append("**No reusable candidate found; plan to write this.**")
        refs = [a for a in cp.alternatives if a.reuse_mode.value == "reference"][:3]
        others = [a for a in cp.alternatives if a.reuse_mode.value in ("depend", "vendor")][:3]
        if others:
            L.append("\nAlternatives: " + ", ".join(
                f"[{a.candidate.name}]({a.candidate.url}) ({a.license.expression or 'no licence'})" for a in others))
        if refs:
            L.append("\nRead for ideas only (licence or health prevents reuse): " + ", ".join(
                f"[{a.candidate.name}]({a.candidate.url}) ({a.license.expression or 'no licence'})" for a in refs))
        L.append("")

    if plan.obligations:
        L += ["## Your licence obligations", ""] + [f"- {o}" for o in dict.fromkeys(plan.obligations)] + [""]
    if errors:
        L += [f"> **{len(errors)} licence conflict(s) must be resolved before you ship.**", ""]
    L += ["---", f"_{plan.disclaimer}_", ""]
    return "\n".join(L)


def _status_line(cp: ComponentPlan) -> str:
    """'- `pdf`: pypdf 7.4 (depend, BSD-3-Clause): ✅ passed (call test, 1.2 s)'"""
    i = cp.integration
    if cp.pick is None:
        line = f"- `{cp.component.id}`: no pick, write this part"
    else:
        c = cp.pick.candidate
        line = (f"- `{cp.component.id}`: {' '.join(filter(None, [c.name, c.latest_version]))} "
                f"({cp.pick.reuse_mode.value}, {cp.pick.license.expression or 'no licence'})")
    if i is None:
        return line
    icon = {"passed": "✅", "failed": "❌", "pending": "⏳"}.get(i.status, "➖")
    line += f": {icon} {i.status}"
    if i.status == "passed" and i.attempts:
        last = i.attempts[-1]
        line += f" ({'smoke test' if last.step == 'call' else 'install and import only'}, {last.seconds:.1f} s)"
    return line


def integration_summary(plan: BuildPlan, component_id: str | None = None) -> str:
    """The state of a plan's picks in a few lines, for an agent (the plan itself is far longer).
    With ``component_id``, that component's pick is described too."""
    L: list[str] = []
    for cp in plan.components:
        L.append(_status_line(cp))
        if cp.integration:
            L += [f"  - {a.candidate} {a.version or ''} failed at {a.step}: {a.reason or 'no reason given'}"
                  for a in cp.integration.attempts if not a.ok]
            if cp.integration.note:
                L.append(f"  - {cp.integration.note}")
        if cp.component.id != component_id:
            continue
        if cp.pick:
            e = cp.pick
            L.append(f"  - {e.candidate.url}: {e.candidate.description or 'no description'}")
            L.append(f"  - Health: {_metric(e)}")
            L += [f"  - {note}" for note in e.reasons + e.license.warnings + e.trust.flags]
            L += [f"  - Advisory: {_advisory_line(a)}" for a in e.advisories or []]
            if e.dependencies is not None:
                L.append(f"  - {_dependency_line(e.dependencies)}")
        if left := [a.candidate.name for a in cp.alternatives if a.reuse_mode.value == "depend"]:
            L.append(f"  - Other candidates: {', '.join(left)}")
    L += [f"- ❌ Licence conflict: {i.message}" if i.severity == "error" else f"- ⚠️ Licences: {i.message}"
          for i in plan.compatibility]
    if plan.obligations:
        L += ["", "Your licence obligations:"] + [f"- {o}" for o in dict.fromkeys(plan.obligations)]
    return "\n".join(L)
