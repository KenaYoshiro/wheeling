from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

import typer
from pydantic import ValidationError

from wheeling import __version__
from wheeling.alternatives import NoSuchComponent, find_alternative
from wheeling.decompose import DecomposerError, TextModel, load_components, make_decomposer, make_model
from wheeling.integrate import (
    DockerSandbox,
    Limits,
    SandboxUnavailable,
    SmokeWriter,
    UnsupportedStack,
    cleanup_stale,
    integrate_plan,
    kit_for,
)
from wheeling.licenses import check_combination, evaluate
from wheeling.models import BuildPlan, Decomposition, ReuseMode
from wheeling.notices import NoticeCollector, Notices
from wheeling.notices import to_markdown as notices_markdown
from wheeling.pipeline import build_plan, make_client, verify_candidate
from wheeling.policy import FILE_NAME, Policy, PolicyError, find_policy, load_policy
from wheeling.report import to_markdown
from wheeling.skeleton import dependencies, needs_integration, skeleton_files
from wheeling.vendor import (
    FOLDER,
    LOCK,
    Forge,
    VendorError,
    check_vendored,
    load_lock,
    save_lock,
    vendor_component,
    vendor_picks,
)

app = typer.Typer(help="Find open source to reuse before your AI agent writes it from scratch.",
                  no_args_is_help=True)
lic_app = typer.Typer(help="Licence checks.", no_args_is_help=True)
app.add_typer(lic_app, name="license")
cache_app = typer.Typer(help="HTTP cache (responses kept for 24 h; WHEELING_NO_CACHE=1 turns it off).",
                        no_args_is_help=True)
app.add_typer(cache_app, name="cache")
vendor_app = typer.Typer(help="Vendoring: copy `vendor` picks into third_party/ with their notices.",
                         no_args_is_help=True)
app.add_typer(vendor_app, name="vendor")
policy_app = typer.Typer(help="Policy file (wheeling.toml): banned or allowed licences, health minimums.",
                         no_args_is_help=True)
app.add_typer(policy_app, name="policy")


@app.callback()
def _main(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING, format="%(levelname)s %(message)s")


@app.command()
def version() -> None:
    """Print the version."""
    typer.echo(__version__)


PROVIDER_HELP = "LLM for splitting the idea: anthropic (Claude) or openai (any OpenAI-compatible API, incl. Ollama)"
MODEL_HELP = "Model name. Default: WHEELING_MODEL; Anthropic falls back to Claude Sonnet"
BASE_URL_HELP = "OpenAI-compatible server, e.g. http://localhost:11434/v1 for Ollama. Default: OPENAI_BASE_URL"


def _decompose(idea: str, stack: str, provider: str | None, model: str | None, base_url: str | None) -> Decomposition:
    try:
        return make_decomposer(provider, model, base_url).decompose(idea, stack)
    except DecomposerError as e:
        typer.echo(f"Error: {e}", err=True)
        raise typer.Exit(code=1) from None


@app.command()
def decompose(idea: str, stack: str = typer.Option("python", "--stack", "-s"),
              out: Path | None = typer.Option(None, "--out", "-o"),
              provider: str | None = typer.Option(None, "--provider", help=PROVIDER_HELP),
              model: str | None = typer.Option(None, "--model", "-m", help=MODEL_HELP),
              base_url: str | None = typer.Option(None, "--base-url", help=BASE_URL_HELP)) -> None:
    """Split an idea into components with an LLM (Claude, or any OpenAI-compatible model)."""
    d = _decompose(idea, stack, provider, model, base_url)
    text = d.model_dump_json(indent=2)
    if out:
        out.write_text(text)
        typer.echo(f"Wrote {out}")
    else:
        typer.echo(text)


@app.command()
def plan(
    idea: str | None = typer.Argument(None, help="Project idea (omit when using --components)"),
    stack: str = typer.Option("python", "--stack", "-s", help="python, typescript, go, rust..."),
    license: str | None = typer.Option(None, "--license", "-l",
                                       help="Your project's licence (SPDX id or 'Proprietary'). Default: the "
                                            "policy file's [project] license, else MIT"),
    components: Path | None = typer.Option(None, "--components", "-c",
                                              help="YAML/JSON component list; skips the LLM"),
    out: Path = typer.Option(Path("wheeling-plan"), "--out", "-o", help="Output path without extension"),
    limit: int = typer.Option(5, help="Candidates per provider per component"),
    no_cache: bool = typer.Option(False, "--no-cache", help="Skip the on-disk HTTP cache for this run"),
    no_repo_check: bool = typer.Option(False, "--no-repo-check",
                                       help="Don't compare picks' registry licences with their repository's "
                                            "LICENSE file (saves GitHub API requests)"),
    no_advisories: bool = typer.Option(False, "--no-advisories",
                                       help="Don't check picks for known vulnerabilities on OSV.dev"),
    no_dependency_check: bool = typer.Option(False, "--no-dependency-check",
                                             help="Don't check the licences of picks' dependencies (deps.dev)"),
    policy_file: Path | None = typer.Option(None, "--policy", "-p",
                                            help="Policy file. Default: ./wheeling.toml, or [tool.wheeling] in "
                                                 "./pyproject.toml"),
    no_policy: bool = typer.Option(False, "--no-policy", help="Ignore any policy file"),
    provider: str | None = typer.Option(None, "--provider", help=PROVIDER_HELP),
    model: str | None = typer.Option(None, "--model", "-m", help=MODEL_HELP),
    base_url: str | None = typer.Option(None, "--base-url", help=BASE_URL_HELP),
) -> None:
    """Build a reuse plan: components, vetted picks, licence check, what's left to write."""
    policy = None if no_policy else _policy(policy_file)
    if components:
        d = load_components(components, idea=idea, stack=stack if stack != "python" else None)
    elif idea:
        typer.echo("Decomposing idea…", err=True)
        d = _decompose(idea, stack, provider, model, base_url)
    else:
        raise typer.BadParameter("Give an idea or --components FILE")

    typer.echo(f"Searching for {len(d.components)} components…", err=True)
    target = license or (policy.license if policy else None) or "MIT"
    result = asyncio.run(build_plan(d, target_license=target, limit=limit, use_cache=not no_cache, policy=policy,
                                    check_repo_licences=not no_repo_check, check_advisories=not no_advisories,
                                    check_dependencies=not no_dependency_check))
    out.with_suffix(".json").write_text(result.model_dump_json(indent=2))
    out.with_suffix(".md").write_text(to_markdown(result))
    errors = sum(1 for i in result.compatibility if i.severity == "error")
    typer.echo(picks_table(result))
    for w in result.warnings:
        typer.echo(f"⚠️  {w}", err=True)
    incomplete = f" · ⚠️ search incomplete ({len(result.warnings)} warning(s))" if result.warnings else ""
    typer.echo(f"{len(result.reused)}/{len(result.components)} components reusable · "
               f"{errors} licence conflict(s){incomplete} · wrote {out}.md and {out}.json")
    raise typer.Exit(code=2 if errors else 0)


def _load_plan(path: Path) -> BuildPlan:
    """The plan in ``path``; exits with a clear message when it's missing or not a plan."""
    if not path.is_file():
        typer.echo(f"Error: {path} not found. Run `wheeling plan` first.", err=True)
        raise typer.Exit(code=1)
    try:
        return BuildPlan.model_validate_json(path.read_text())
    except (ValidationError, ValueError) as e:
        first = e.errors()[0] if isinstance(e, ValidationError) else None
        where = f": {first['msg']} at {'.'.join(map(str, first['loc']))}" if first else ""
        typer.echo(f"Error: {path} isn't a wheeling plan (the JSON from `wheeling plan`){where}.", err=True)
        raise typer.Exit(code=1) from None


def _policy(path: Path | None) -> Policy | None:
    """The policy to apply: the given file, else one found in the current folder. Exits on errors."""
    if path is not None and not path.is_file():
        typer.echo(f"Error: policy file {path} not found.", err=True)
        raise typer.Exit(code=1)
    path = path or find_policy()
    if path is None:
        return None
    try:
        policy = load_policy(path)
    except PolicyError as e:
        typer.echo(f"Error: the policy file has problems:\n{e}", err=True)
        raise typer.Exit(code=1) from None
    typer.echo(f"Policy: {path} ({policy.summary()})", err=True)
    return policy


@policy_app.command("check")
def policy_check(path: Path | None = typer.Argument(None, help="Default: ./wheeling.toml or ./pyproject.toml")) -> None:
    """Check a policy file and show what it changes."""
    if path is None and find_policy() is None:
        typer.echo(f"No policy file here: create {FILE_NAME}, or add [tool.wheeling] to pyproject.toml.",
                   err=True)
        raise typer.Exit(code=1)
    policy = _policy(path)
    assert policy is not None
    typer.echo(f"OK: {policy.source}")
    if policy.license:
        typer.echo(f"Your licence: {policy.license}")
    typer.echo(f"Applies: {policy.summary()}")


SMOKE_PROVIDER_HELP = "LLM that writes the smoke tests: anthropic or openai (any OpenAI-compatible API, incl. Ollama)"


@app.command()
def integrate(
    plan_file: Path = typer.Argument(..., help="A plan JSON from `wheeling plan`"),
    output: Path | None = typer.Option(None, "--output", "-o",
                                       help="Where to write the plan with the results. Default: the plan file"),
    keep: bool = typer.Option(False, "--keep", help="Keep the sandbox folder (installed packages, tests, logs)"),
    no_llm: bool = typer.Option(False, "--no-llm", help="Install and import only: no generated smoke tests"),
    provider: str | None = typer.Option(None, "--provider", help=SMOKE_PROVIDER_HELP),
    model: str | None = typer.Option(None, "--model", "-m", help=MODEL_HELP),
    base_url: str | None = typer.Option(None, "--base-url", help=BASE_URL_HELP),
    policy_file: Path | None = typer.Option(None, "--policy", "-p",
                                            help="Policy file for checking replacement picks. Default: "
                                                 "./wheeling.toml, or [tool.wheeling] in ./pyproject.toml"),
    no_policy: bool = typer.Option(False, "--no-policy", help="Ignore any policy file"),
) -> None:
    """Install each `depend` pick in a container, check it imports, and run a small generated test
    of its main use. A pick that fails is replaced by the next suitable alternative. Needs Docker or
    Podman: nothing from a pick ever runs on this machine."""
    plan = _load_plan(plan_file)
    policy = None if no_policy else _policy(policy_file)
    llm = None if no_llm else _smoke_model(provider, model, base_url)
    try:
        kit_for(plan.stack)
        result, folder = asyncio.run(_integrate(plan, keep, llm, policy))
    except (SandboxUnavailable, UnsupportedStack) as e:
        typer.echo(f"❌ {e}", err=True)
        raise typer.Exit(code=3) from None
    target = output or plan_file
    target.write_text(result.model_dump_json(indent=2))
    typer.echo(integration_table(result))
    failed = [cp for cp in result.components if cp.integration and cp.integration.status == "failed"]
    passed = [cp for cp in result.components if cp.integration and cp.integration.status == "passed"]
    kept = f" · sandbox kept in {folder}" if keep else ""
    typer.echo(f"{len(passed)} passed, {len(failed)} failed · wrote {target}{kept}")
    raise typer.Exit(code=1 if failed else 0)


def _smoke_model(provider: str | None, model: str | None, base_url: str | None) -> TextModel | None:
    """The LLM for smoke tests. Without one, integration still installs and imports, unless an LLM
    was asked for explicitly, in which case its problem is an error."""
    try:
        return make_model(provider, model, base_url)
    except DecomposerError as e:
        if provider or model or base_url:
            typer.echo(f"Error: {e}", err=True)
            raise typer.Exit(code=1) from None
        typer.echo(f"No LLM for smoke tests ({e}) Installing and importing only.", err=True)
        return None


async def _integrate(plan: BuildPlan, keep: bool, llm: TextModel | None = None,
                     policy: Policy | None = None) -> tuple[BuildPlan, Path]:
    runtime = await DockerSandbox.check()
    if cleaned := cleanup_stale(runtime):
        typer.echo(f"Removed what earlier runs left behind: {cleaned.containers} container(s), "
                   f"{cleaned.folders} folder(s).", err=True)
    limits = Limits.from_settings(policy.settings.get("integration") if policy else None)
    sandbox = DockerSandbox(runtime=runtime, limits=limits)
    try:
        typer.echo(f"Installing picks in a {runtime} sandbox…", err=True)
        async with make_client() as client:
            async def verify(e):
                return await verify_candidate(e, plan.stack, plan.target_license, client, policy)
            writer = SmokeWriter(llm, client) if llm is not None else None
            return await integrate_plan(plan, sandbox, writer, verify=verify, policy=policy), sandbox.workdir
    finally:
        if not keep:
            sandbox.close()


@app.command()
def init(
    plan_file: Path = typer.Argument(..., help="A plan JSON from `wheeling plan` (integrated or not)"),
    folder: Path = typer.Argument(..., help="Where to create the project (must be empty or new)"),
    name: str | None = typer.Option(None, "--name", "-n", help="Project name. Default: the folder's name"),
    no_integrate: bool = typer.Option(False, "--no-integrate",
                                      help="Don't run `wheeling integrate` first: use the picks as planned, "
                                           "without smoke tests (no Docker needed)"),
    no_notices: bool = typer.Option(False, "--no-notices",
                                    help="Don't fetch licence texts for THIRD_PARTY_NOTICES.md (offline)"),
    force: bool = typer.Option(False, "--force", help="Write into a folder that isn't empty"),
    no_vendor: bool = typer.Option(False, "--no-vendor", help="Don't copy `vendor` picks into third_party/"),
    no_llm: bool = typer.Option(False, "--no-llm", help="Integration without generated smoke tests"),
    provider: str | None = typer.Option(None, "--provider", help=SMOKE_PROVIDER_HELP),
    model: str | None = typer.Option(None, "--model", "-m", help=MODEL_HELP),
    base_url: str | None = typer.Option(None, "--base-url", help=BASE_URL_HELP),
    policy_file: Path | None = typer.Option(None, "--policy", "-p", help="Policy file for replacement picks"),
    no_policy: bool = typer.Option(False, "--no-policy", help="Ignore any policy file"),
) -> None:
    """Create a project from the plan: manifest with the picks, a stub per component, the smoke
    tests, THIRD_PARTY_NOTICES.md and a README of what's still to write. Runs `wheeling integrate`
    first if the plan hasn't been through it."""
    plan = _load_plan(plan_file)
    try:
        kit_for(plan.stack)
    except UnsupportedStack as e:
        typer.echo(f"❌ {e}", err=True)
        raise typer.Exit(code=3) from None
    if folder.exists() and (not folder.is_dir() or (any(folder.iterdir()) and not force)):
        typer.echo(f"Error: {folder} isn't empty. Choose a new folder, or pass --force.", err=True)
        raise typer.Exit(code=1)
    if needs_integration(plan) and not no_integrate:
        policy = None if no_policy else _policy(policy_file)
        llm = None if no_llm else _smoke_model(provider, model, base_url)
        try:
            plan, _ = asyncio.run(_integrate(plan, False, llm, policy))
        except SandboxUnavailable as e:
            typer.echo(f"❌ {e}\nOr skip the checks: --no-integrate.", err=True)
            raise typer.Exit(code=3) from None
        typer.echo(integration_table(plan))
    vendored: dict[str, str] = {}
    if not no_vendor and vendor_picks(plan):
        typer.echo("Vendoring…", err=True)
        vendored = _vendor(plan, folder, None, None, force=False, fatal=False)
    notices_md = None
    if not no_notices:
        typer.echo("Collecting licence texts…", err=True)
        found = collect_notices(plan)
        notices_md = notices_markdown(found)
        for issue in found.issues:
            typer.echo(f"⚠️  {issue}", err=True)
    files = skeleton_files(plan, name or folder.resolve().name, notices_md, vendored=vendored)
    for rel, text in files.items():
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    deps = dependencies(plan)
    tests = sum(1 for d in deps if d.smoke_test)
    to_write = sum(1 for cp in plan.components if not cp.pick or cp.pick.reuse_mode == ReuseMode.REFERENCE)
    copied = f", {len(vendored)} vendored" if vendored else ""
    typer.echo(f"Created {folder}: {len(deps)} dependencies{copied}, {tests} smoke test(s), {to_write} component(s) "
               "still to write (see its README.md).")


def _vendor(plan: BuildPlan, root: Path, only: list[str] | None, include: list[str] | None, force: bool,
            fatal: bool = True) -> dict[str, str]:
    """Vendor the plan's vendor picks into ``root``; component id -> where. Problems are printed;
    with ``fatal`` the first one ends the command."""
    async def run() -> dict[str, str]:
        lock = load_lock(root)
        done: dict[str, str] = {}
        async with make_client(use_cache=False) as client:
            forge = Forge(client)
            for cp in vendor_picks(plan, only):
                try:
                    entry = await vendor_component(cp, plan.stack, root, forge, lock, include, force)
                except VendorError as e:
                    typer.echo(f"{'❌' if fatal else '⚠️ '} {e}", err=True)
                    if fatal:
                        raise typer.Exit(code=1) from None
                    continue
                done[cp.component.id] = f"{entry.folder}/ at commit {entry.commit[:12]}"
                typer.echo(f"✅ {entry.name}: {len(entry.files)} file(s) from {entry.repository} at "
                           f"{entry.commit[:12]} → {entry.folder}/", err=True)
        if done:
            save_lock(root, lock)
        return done
    return asyncio.run(run())


@vendor_app.command("add")
def vendor_add(
    plan_file: Path = typer.Argument(Path("wheeling-plan.json"), help="Plan JSON with `vendor` picks"),
    into: Path = typer.Option(Path("."), "--into", help="Project folder (third_party/ goes inside)"),
    only: list[str] | None = typer.Option(None, "--only", help="Component id to vendor (repeatable)"),
    include: list[str] | None = typer.Option(None, "--include",
                                             help="Glob of repository paths to copy instead of the default source "
                                                  "files, e.g. 'src/slugify/*.py' (repeatable; use with --only)"),
    force: bool = typer.Option(False, "--force", help="Replace vendored files even if they were changed"),
) -> None:
    """Copy each `vendor` pick's source files into third_party/<name>/, pinned to a commit, with
    its LICENSE and NOTICE files, and record where every file came from in third_party/vendor.lock.json."""
    plan = _load_plan(plan_file)
    if not vendor_picks(plan, only):
        typer.echo("Nothing to vendor: the plan has no `vendor` picks" + (" with those ids." if only else "."))
        raise typer.Exit(code=0)
    done = _vendor(plan, into, only, include, force)
    typer.echo(f"Vendored {len(done)} package(s) · {into / FOLDER / LOCK}. Run `wheeling notices` to update "
               "THIRD_PARTY_NOTICES.md.")


@vendor_app.command("check")
def vendor_check(into: Path = typer.Argument(Path("."), help="Project folder")) -> None:
    """Check the vendored files: each is unchanged or keeps its licence header, and each package
    keeps its licence file. Exits 1 on problems (use it in CI)."""
    lock = load_lock(into)
    problems = check_vendored(into)
    for p in problems:
        typer.echo(f"❌ {p}")
    files = sum(len(p.files) for p in lock.packages)
    typer.echo(f"{len(lock.packages)} package(s), {files} file(s) checked · {len(problems)} problem(s)")
    raise typer.Exit(code=1 if problems else 0)


@app.command()
def alternative(
    plan_file: Path = typer.Argument(..., help="A plan JSON"),
    component_id: str = typer.Argument(..., help="The component whose pick doesn't fit (its id in the plan)"),
    reason: str | None = typer.Option(None, "--reason", "-r", help="Why it doesn't fit (recorded in the plan)"),
    exclude: list[str] | None = typer.Option(None, "--exclude", "-x", help="Candidate names to skip (repeatable)"),
    output: Path | None = typer.Option(None, "--output", "-o", help="Where to write the plan. Default: the plan file"),
    no_search: bool = typer.Option(False, "--no-search", help="Only use the plan's alternatives; don't search again"),
    policy_file: Path | None = typer.Option(None, "--policy", "-p", help="Policy file for the new pick"),
    no_policy: bool = typer.Option(False, "--no-policy", help="Ignore any policy file"),
) -> None:
    """Replace a component's pick with the next suitable candidate (checked like any pick). Run
    `wheeling integrate` afterwards to try it in the sandbox."""
    plan = _load_plan(plan_file)
    policy = None if no_policy else _policy(policy_file)
    old = next((cp.pick.candidate.name for cp in plan.components if cp.component.id == component_id and cp.pick),
               None)

    async def run():
        async with make_client() as client:
            return await find_alternative(plan, component_id, client, reason=reason, exclude=exclude or (),
                                          policy=policy, search=not no_search)
    try:
        chosen = asyncio.run(run())
    except NoSuchComponent as e:
        typer.echo(f"Error: {e}", err=True)
        raise typer.Exit(code=1) from None
    target = output or plan_file
    target.write_text(plan.model_dump_json(indent=2))
    was = f" instead of {old}" if old else ""
    if chosen is None:
        typer.echo(f"No other suitable candidate for {component_id}: it's now marked 'write' · wrote {target}")
        raise typer.Exit(code=1)
    typer.echo(f"{component_id}: {chosen.candidate.name} ({chosen.reuse_mode.value}, "
               f"{chosen.license.expression or 'licence unknown'}){was} · wrote {target}. "
               "Run `wheeling integrate` to try it.")


@app.command()
def cleanup(everything: bool = typer.Option(False, "--all",
                                           help="Remove every wheeling container and sandbox folder, even those "
                                                "of runs still going")) -> None:
    """Remove the containers and temporary folders that interrupted integration runs left behind.
    (Every `wheeling integrate` does this first, for runs whose process is gone.)"""
    done = cleanup_stale(everything=everything)
    if not done:
        typer.echo("Nothing left behind.")
        return
    typer.echo(f"Removed {done.containers} container(s) and {done.folders} sandbox folder(s).")


def integration_table(result: BuildPlan) -> str:
    rows = ["| Component | Pick | Result | Seconds |", "|---|---|---|---|"]
    for cp in result.components:
        i = cp.integration
        if not i:
            continue
        last = i.attempts[-1] if i.attempts else None
        name = cp.pick.candidate.name if cp.pick else "–"
        if i.status == "passed":
            what = "✅ smoke test passes" if last and last.step == "call" else "✅ installs and imports"
            what += " (built from source)" if last and last.built_from_source else ""
            if len(i.attempts) > 1:
                failed = ", ".join(a.candidate.split(":", 1)[-1] for a in i.attempts[:-1])
                what += f" · replaced {failed}"
        elif i.status == "failed" and last:
            what = f"❌ {last.step} failed: {last.reason or 'no output'}"
            if len(i.attempts) > 1:
                what += f" · {len(i.attempts)} candidates tried, write it yourself"
        else:
            what = f"– {i.note or i.status}"
        seconds = f"{sum(a.seconds for a in i.attempts):g}" if last else ""
        rows.append(f"| {cp.component.name} | {name} | {what} | {seconds} |")
    return "\n".join(rows)


@app.command()
def notices(
    plan_file: Path = typer.Argument(Path("wheeling-plan.json"), help="Plan JSON written by `wheeling plan`"),
    out: Path = typer.Option(Path("THIRD_PARTY_NOTICES.md"), "--out", "-o"),
    no_dependencies: bool = typer.Option(False, "--no-dependencies", help="List the picks only"),
    no_cache: bool = typer.Option(False, "--no-cache", help="Skip the on-disk HTTP cache for this run"),
) -> None:
    """Write THIRD_PARTY_NOTICES.md: the licence text, copyright and NOTICE file of each pick and dependency."""
    result = collect_notices(_load_plan(plan_file), not no_dependencies,
                             use_cache=not no_cache)
    out.write_text(notices_markdown(result))
    for issue in result.issues:
        typer.echo(f"⚠️  {issue}", err=True)
    attention = sum(1 for p in result.packages if not p.licence_files)
    note = f" · ⚠️ {attention} need attention" if attention else ""
    typer.echo(f"{len(result.packages)} package(s){note} · wrote {out}")


def collect_notices(plan: BuildPlan, include_dependencies: bool = True, use_cache: bool = True) -> Notices:
    async def run() -> Notices:
        async with make_client(use_cache) as client:
            return await NoticeCollector(client).collect(plan, include_dependencies)
    return asyncio.run(run())


def picks_table(result: BuildPlan) -> str:
    """Compact terminal view of the plan: one line per component."""
    rows = [("COMPONENT", "PICK", "HOW", "LICENCE")]
    for cp in result.components:
        if cp.pick:
            rows.append((cp.component.name, cp.pick.candidate.name, cp.pick.reuse_mode.value,
                         cp.pick.license.expression or "none"))
        else:
            rows.append((cp.component.name, "-", "write it", "-"))
    widths = [max(len(r[i]) for r in rows) for i in range(3)]
    return "\n".join("  ".join(cell.ljust(w) for cell, w in zip(r[:3], widths, strict=True)) + "  " + r[3]
                     for r in rows) + "\n"


@lic_app.command("check")
def license_check(license_expr: str = typer.Argument(..., help="e.g. 'MIT', 'GPL-3.0', 'MIT OR Apache-2.0'"),
                  target: str = typer.Option("MIT", "--target", "-t", help="Your project's licence")) -> None:
    """What may you do with code under LICENSE_EXPR in a TARGET-licensed project?"""
    typer.echo(evaluate(license_expr, target).model_dump_json(indent=2))


@lic_app.command("compat")
def license_compat(licenses: list[str] = typer.Argument(..., help="Licences of the parts you combine"),
                   target: str = typer.Option("MIT", "--target", "-t")) -> None:
    """Check that several licences can be combined in one project."""
    issues = check_combination([(lic, lic) for lic in licenses], target)
    typer.echo(json.dumps([i.model_dump() for i in issues], indent=2) if issues else "✅ No conflicts found.")
    raise typer.Exit(code=2 if any(i.severity == "error" for i in issues) else 0)


@cache_app.command("clear")
def cache_clear() -> None:
    """Delete every cached HTTP response."""
    from wheeling.cache import HttpCache

    cache = HttpCache()
    n = cache.clear()
    cache.close()
    typer.echo(f"Removed {n} cached response(s) from {cache.path}")


@cache_app.command("path")
def cache_path() -> None:
    """Print where the HTTP cache is stored."""
    from wheeling.cache import default_cache_path

    typer.echo(default_cache_path())


@app.command()
def schema(out: Path | None = typer.Option(None, "--out", "-o", help="Write it to a file instead")) -> None:
    """Print the JSON Schema of the plan format (published as schema/v1/plan.json)."""
    from wheeling.schema import plan_schema

    text = json.dumps(plan_schema(), indent=2, ensure_ascii=False)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
        typer.echo(f"Wrote {out}")
    else:
        typer.echo(text)


@app.command()
def mcp() -> None:
    """Run the MCP server over stdio (for Claude Code, Cursor, Codex…)."""
    from wheeling.mcp_server import main

    main()


if __name__ == "__main__":
    app()
