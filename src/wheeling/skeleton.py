"""`wheeling init`: a project skeleton from an (integrated) plan (task 4.5, ADR 002 section 6).

``skeleton_files`` turns a plan into {relative path: text}; nothing here touches the network or
the disk, so the result is easy to inspect and test. The skeleton holds:

- ``pyproject.toml`` (Python) or ``package.json`` (TypeScript/JavaScript) with the `depend` picks
  that passed integration (or every `depend` pick, when integration was skipped);
- one stub module per component under ``src/``, saying what it reuses or what's left to write;
- ``tests/smoke/``: the smoke tests that passed in the sandbox, so the project's CI keeps checking
  that the picks still work;
- ``THIRD_PARTY_NOTICES.md`` (given by the caller), the plan itself, a README listing what's
  reused and what's still to write, and a ``.gitignore``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date

from wheeling.integrate.checks import kit_for
from wheeling.integrate.smoke import file_name
from wheeling.licenses import spdx
from wheeling.models import BuildPlan, ComponentPlan, ReuseMode

HOME = "https://github.com/KenaYoshiro/wheeling"


@dataclass(frozen=True)
class Dependency:
    name: str
    version: str | None
    smoke_test: str | None


def slug(text: str) -> str:
    """A package name: lowercase letters, digits and dashes."""
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s or "my-project"


def identifier(text: str) -> str:
    """A Python module name / file stem."""
    s = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "component"
    return f"c_{s}" if s[0].isdigit() else s


def _passed(cp: ComponentPlan, integrated: bool) -> bool:
    if not cp.pick or cp.pick.reuse_mode != ReuseMode.DEPEND:
        return False
    if cp.integration is None:
        return not integrated
    return cp.integration.status == "passed"


def dependencies(plan: BuildPlan) -> list[Dependency]:
    """The `depend` picks that go into the manifest: those that passed integration, or all of them
    when the plan wasn't integrated."""
    integrated = any(cp.integration is not None for cp in plan.components)
    deps: dict[str, Dependency] = {}
    for cp in plan.components:
        if not _passed(cp, integrated):
            continue
        c = cp.pick.candidate  # type: ignore[union-attr]
        last = cp.integration.attempts[-1] if cp.integration and cp.integration.attempts else None
        test = last.smoke_test if last and last.ok and last.step == "call" else None
        deps.setdefault(c.name, Dependency(c.name, last.version if last else c.latest_version, test))
    return list(deps.values())


def needs_integration(plan: BuildPlan) -> bool:
    """True if a `depend` pick hasn't been through `wheeling integrate` yet."""
    return any(cp.pick and cp.pick.reuse_mode == ReuseMode.DEPEND
               and (cp.integration is None or cp.integration.status == "pending") for cp in plan.components)


def _spdx_licence(target: str) -> str | None:
    return target if target in spdx.known_ids() and not target.startswith("LicenseRef-") else None


def _summary(idea: str) -> str:
    first = re.split(r"(?<=[.!?])\s", idea.strip(), maxsplit=1)[0]
    return first if len(first) <= 120 else first[:117].rstrip() + "..."


def _toml(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


# --------------------------------------------------------------------------- #
# Manifests
# --------------------------------------------------------------------------- #
def pyproject(plan: BuildPlan, name: str, deps: list[Dependency]) -> str:
    lines = [
        "[build-system]",
        'requires = ["hatchling>=1.27"]',
        'build-backend = "hatchling.build"',
        "",
        "[project]",
        f"name = {_toml(name)}",
        'version = "0.1.0"',
        f"description = {_toml(_summary(plan.idea))}",
        'readme = "README.md"',
        'requires-python = ">=3.12"    # the Python wheeling tested the picks with',
    ]
    if lic := _spdx_licence(plan.target_license):
        lines.append(f"license = {_toml(lic)}")
    lines.append("dependencies = [")
    lines += [f"    {_toml(f'{d.name}>={d.version}' if d.version else d.name)}," for d in deps]
    lines += [
        "]",
        "",
        "[project.optional-dependencies]",
        'test = ["pytest>=8"]',
        "",
        "[tool.hatch.build.targets.wheel]",
        f'packages = ["src/{identifier(name)}"]',
        "",
        "[tool.pytest.ini_options]",
        'testpaths = ["tests"]',
        "",
    ]
    return "\n".join(lines)


def package_json(plan: BuildPlan, name: str, deps: list[Dependency], typescript: bool) -> str:
    data: dict = {"name": name, "version": "0.1.0", "private": True, "type": "module",
                  "description": _summary(plan.idea)}
    if lic := _spdx_licence(plan.target_license):
        data["license"] = lic
    data["engines"] = {"node": ">=22"}
    data["scripts"] = {"test:smoke": 'node --test "tests/smoke/*.test.mjs"'}
    if typescript:
        data["scripts"]["build"] = "tsc"
    data["dependencies"] = {d.name: f"^{d.version}" if d.version else "*" for d in deps}
    if typescript:
        data["devDependencies"] = {"typescript": "^5"}
    return json.dumps(data, indent=2) + "\n"


TSCONFIG = {
    "compilerOptions": {"target": "ES2022", "module": "NodeNext", "moduleResolution": "NodeNext",
                        "strict": True, "outDir": "dist", "rootDir": "src", "skipLibCheck": True},
    "include": ["src"],
}


# --------------------------------------------------------------------------- #
# Stubs
# --------------------------------------------------------------------------- #
def _what(cp: ComponentPlan, deps: dict[str, Dependency], source: str,
          vendored: dict[str, str] | None = None) -> list[str]:
    """What the component's stub and README entry say, one line each. ``vendored`` maps a component
    id to where its pick was vendored ("third_party/x/ at commit abc123")."""
    p = cp.pick
    if p and p.candidate.name in deps:
        d = deps[p.candidate.name]
        lines = [f"Reuses {p.candidate.name}{f' {d.version}' if d.version else ''} "
                 f"({p.license.expression or 'licence unknown'}): {p.candidate.url}"]
        if d.smoke_test:
            lines.append(f"Working example: tests/smoke/{file_name(p.candidate.name, source)}")
        return lines
    if p and p.reuse_mode == ReuseMode.VENDOR and vendored and cp.component.id in vendored:
        return [f"Vendored from {p.candidate.url} ({p.license.expression or 'licence unknown'}) into "
                f"{vendored[cp.component.id]}. Keep its LICENSE/NOTICE files and licence headers; "
                "`wheeling vendor check` verifies them."]
    if p and p.reuse_mode == ReuseMode.VENDOR:
        return [f"Vendor (copy, keeping its licence and notices) from {p.candidate.url} "
                f"({p.license.expression or 'licence unknown'})."]
    if p and p.reuse_mode == ReuseMode.REFERENCE:
        return [f"Write this part. For ideas, read {p.candidate.url}; don't copy its code "
                f"({p.license.expression or 'licence unknown'})."]
    if cp.integration and cp.integration.status == "failed":
        return [f"Write this part: {len(cp.integration.attempts)} candidate(s) failed in the sandbox "
                "(see wheeling-plan.json)."]
    return ["Write this part: nothing reusable was found."]


def _py_stub(cp: ComponentPlan, what: list[str]) -> str:
    body = "\n".join([f"{cp.component.name}: {cp.component.description}", "", *what])
    return f'"""{body}\n"""\n'


def _js_stub(cp: ComponentPlan, what: list[str]) -> str:
    lines = [f"{cp.component.name}: {cp.component.description}", "", *what]
    return "\n".join(f"// {ln}".rstrip() for ln in lines) + "\n\nexport {};\n"


# --------------------------------------------------------------------------- #
# README
# --------------------------------------------------------------------------- #
def readme(plan: BuildPlan, name: str, deps: list[Dependency], python: bool, today: date | None = None,
           vendored: dict[str, str] | None = None) -> str:
    by_name = {d.name: d for d in deps}
    source = kit_for(plan.stack).source
    reused = [cp for cp in plan.components if cp.pick and cp.pick.candidate.name in by_name]
    vendor_cps = [cp for cp in plan.components if cp.pick and cp.pick.reuse_mode == ReuseMode.VENDOR]
    to_write = [cp for cp in plan.components if cp not in reused and cp not in vendor_cps]
    day = (today or date.today()).isoformat()
    rest = "; the rest is yours to write" if to_write else ""
    out = [f"# {name}", "", plan.idea.strip(), "",
           f"Generated by [wheeling]({HOME}) on {day}: {len(reused) + len(vendor_cps)} of {len(plan.components)} "
           f"components reuse existing open source{rest}. `wheeling-plan.json` has the full plan, with the "
           "alternatives and why each pick was chosen.", ""]
    if reused:
        out += ["## Reused", "", "| Component | Package | Licence | Checked in a sandbox |", "|---|---|---|---|"]
        for cp in reused:
            d = by_name[cp.pick.candidate.name]  # type: ignore[union-attr]
            i = cp.integration
            checked = ("smoke test passes" if d.smoke_test else
                       "installs and imports" if i and i.status == "passed" else "not run")
            out.append(f"| {cp.component.name} | [{d.name}]({cp.pick.candidate.url}) "  # type: ignore[union-attr]
                       f"{d.version or ''} | {cp.pick.license.expression or 'unknown'} | {checked} |")  # type: ignore[union-attr]
        out.append("")
    copied = [cp for cp in vendor_cps if vendored and cp.component.id in vendored]
    if copied:
        out += ["## Vendored", "", "Copied into `third_party/`, pinned to a commit; `third_party/vendor.lock.json` "
                "records where each file came from.", ""]
        out += [f"- **{cp.component.name}**: {_what(cp, by_name, source, vendored)[0]}" for cp in copied]
        out.append("")
    if pending := [cp for cp in vendor_cps if cp not in copied]:
        out += ["## To vendor", "", "Copy only the files you need, keeping their licence headers, LICENSE and NOTICE "
                "files: `wheeling vendor add wheeling-plan.json` does it.", ""]
        out += [f"- **{cp.component.name}**: {_what(cp, by_name, source)[0]}" for cp in pending]
        out.append("")
    if to_write:
        out += ["## Still to write", ""]
        out += [f"- **{cp.component.name}** ({cp.component.description}): {_what(cp, by_name, source)[0]}"
                for cp in to_write]
        out.append("")
    out += ["## Getting started", "", "```bash"]
    out += (["python -m venv .venv && source .venv/bin/activate", "pip install -e '.[test]'"] if python
            else ["npm install"])
    if any(d.smoke_test for d in by_name.values()):       # else there's no tests/smoke to run
        out += [f"{'pytest tests/smoke' if python else 'npm run test:smoke'}    # the picks still work"]
    out += ["```", "", "Each component has a stub in `src/` saying what it reuses or what's left to write.", "",
            "## Licences", "", f"This project's licence: {plan.target_license}. "
            "`THIRD_PARTY_NOTICES.md` has the licence text and notices of the packages it uses; ship it with "
            "your project."]
    if plan.obligations:
        out += ["", "Obligations:", ""] + [f"- {o}" for o in plan.obligations]
    errors = [c for c in plan.compatibility if c.severity == "error"]
    if errors:
        out += ["", "⚠️ Licence conflicts to resolve:", ""] + [f"- {c.message}" for c in errors]
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- #
# The whole skeleton
# --------------------------------------------------------------------------- #
GITIGNORE_PY = ".venv/\n__pycache__/\n*.egg-info/\ndist/\nbuild/\n.pytest_cache/\n"
GITIGNORE_JS = "node_modules/\ndist/\n"


def skeleton_files(plan: BuildPlan, name: str, notices: str | None = None, today: date | None = None,
                   vendored: dict[str, str] | None = None) -> dict[str, str]:
    """Every file of the skeleton, by path relative to the project folder. ``vendored``: component id
    -> where its pick was vendored (``wheeling.vendor``)."""
    kit = kit_for(plan.stack)
    python = kit.source == "pypi"
    typescript = plan.stack.lower() == "typescript"
    name = slug(name)
    deps = dependencies(plan)
    by_name = {d.name: d for d in deps}
    files: dict[str, str] = {}

    if python:
        pkg = identifier(name)
        files["pyproject.toml"] = pyproject(plan, name, deps)
        files[f"src/{pkg}/__init__.py"] = f'"""{_summary(plan.idea)}"""\n'
        for cp in plan.components:
            what = _what(cp, by_name, kit.source, vendored)
            files[f"src/{pkg}/{identifier(cp.component.id)}.py"] = _py_stub(cp, what)
        files[".gitignore"] = GITIGNORE_PY
    else:
        files["package.json"] = package_json(plan, name, deps, typescript)
        ext = "ts" if typescript else "js"
        for cp in plan.components:
            files[f"src/{slug(cp.component.id)}.{ext}"] = _js_stub(cp, _what(cp, by_name, kit.source, vendored))
        if typescript:
            files["tsconfig.json"] = json.dumps(TSCONFIG, indent=2) + "\n"
        files[".gitignore"] = GITIGNORE_JS

    for d in deps:
        if d.smoke_test:
            files[f"tests/smoke/{file_name(d.name, kit.source)}"] = d.smoke_test
    files["README.md"] = readme(plan, name, deps, python, today, vendored)
    files["wheeling-plan.json"] = plan.model_dump_json(indent=2) + "\n"
    if notices is not None:
        files["THIRD_PARTY_NOTICES.md"] = notices
    return files
