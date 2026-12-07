from __future__ import annotations

from wheeling.models import BuildPlan, Evaluation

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
    return " · ".join(bits) or "—"


def to_markdown(plan: BuildPlan) -> str:
    L: list[str] = [
        "# Build plan", "",
        f"**Idea:** {plan.idea}  ", f"**Stack:** {plan.stack} · **Your licence:** {plan.target_license}", "",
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
