"""MCP server: lets any MCP-capable coding agent use wheeling as tools.

The *agent* does the decomposition (it already is an LLM), so the MCP server
needs no API key. Typical agent flow:

1. Agent breaks the user's idea into components.
2. Agent calls ``build_reuse_plan`` with them: it returns a report and the path of the saved plan.
3. Agent calls ``integrate_plan`` with that path and a small smoke test per pick it wrote itself: wheeling
   installs, imports and tests each pick in a container and replaces the ones that fail.
4. Agent calls ``find_alternative`` for a pick that doesn't fit, then ``integrate_plan`` again.
5. Agent builds on the picks and writes only what's left.
6. Before shipping, agent calls ``third_party_notices`` with the plan's path.

The plan stays in its file (``wheeling.planfile``); the tools return summaries an agent can read.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from wheeling import __version__
from wheeling.alternatives import NoSuchComponent
from wheeling.alternatives import find_alternative as swap_pick
from wheeling.integrate import (
    DockerSandbox,
    GivenTests,
    Limits,
    SandboxUnavailable,
    UnsupportedStack,
    cleanup_stale,
    kit_for,
    saved_tests,
)
from wheeling.integrate import integrate_plan as run_integration
from wheeling.licenses import check_combination, evaluate
from wheeling.models import BuildPlan, Component, Decomposition
from wheeling.notices import NoticeCollector
from wheeling.notices import to_markdown as notices_markdown
from wheeling.pipeline import build_plan, make_client, verify_candidate
from wheeling.planfile import BadPlan, editing, load_plan, save_notices, save_plan
from wheeling.policy import Policy, PolicyError, find_policy, load_policy
from wheeling.report import integration_summary, to_markdown

server = MCPServer(
    "wheeling",
    version=__version__,
    website_url="https://github.com/KenaYoshiro/wheeling",
    instructions=(
        "Before writing a new feature or project from scratch, break it into components and call "
        "build_reuse_plan to find maintained, licence-compatible open source to reuse. Respect the "
        "reuse mode: 'depend' = add as a dependency, 'vendor' = copy with licence notices, "
        "'reference' = read only, never copy. Never ignore licence conflicts reported in the plan. "
        "Then call integrate_plan (with a short smoke test per pick) to check the picks really install "
        "and work in a sandbox, and find_alternative when a pick doesn't fit."
    ),
)


@contextmanager
def _anticipated() -> Iterator[None]:
    """Problems the agent can act on reach it with their message (other errors stay generic)."""
    try:
        yield
    except (SandboxUnavailable, UnsupportedStack, PolicyError, NoSuchComponent, BadPlan) as e:
        raise ToolError(str(e)) from e


def _saved(path: Path) -> str:
    return f"Plan saved in `{path}`. Pass this path as `plan` to the other tools.\n\n"


@server.tool()
async def build_reuse_plan(idea: str, stack: str, components: list[Component],
                           target_license: str | None = None, as_markdown: bool = True) -> str:
    """Find reusable open-source candidates for each component, check licences and project health,
    and report what can be reused (and how) versus what must be written.

    stack: one of python, typescript, javascript, node, rust, go, java, kotlin (package registry and
           repositories searched), ruby, php, csharp, swift (repositories only).
    components: list of {id, name, description, keywords[2-4 search terms],
                suggested_packages[optional registry names], must_have}
    target_license: the licence of the project being built (SPDX id, or 'Proprietary'). Default: the
                    policy file's licence, else MIT.

    Returns a report, headed by the path of the file the full plan is saved in: pass that path to
    integrate_plan, find_alternative and third_party_notices. as_markdown=false returns the plan's
    whole JSON instead, which is long and rarely needed.

    A policy file (wheeling.toml, or [tool.wheeling] in pyproject.toml) in the server's working
    folder is applied: banned or allowed licences, internal-only use, health minimums.
    """
    with _anticipated():
        policy = _policy()
    target = target_license or (policy.license if policy else None) or "MIT"
    plan = await build_plan(Decomposition(idea=idea, stack=stack, components=components), target, policy=policy)
    if not as_markdown:
        return plan.model_dump_json(indent=2)
    return _saved(save_plan(plan)) + to_markdown(plan)


@server.tool()
def check_license(license_expression: str, target_license: str = "MIT") -> dict:
    """Which reuse modes (depend / vendor / reference) does a licence allow for a project under
    target_license, and with what obligations?"""
    return evaluate(license_expression, target_license).model_dump(mode="json")


@server.tool()
def check_license_compatibility(licenses: list[str], target_license: str = "MIT") -> list[dict]:
    """Check whether several licences can be combined in one project. Empty list = no conflicts."""
    return [i.model_dump() for i in check_combination([(lic, lic) for lic in licenses], target_license)]


@server.tool()
async def third_party_notices(plan: str, include_dependencies: bool = True) -> str:
    """Write the third-party notices file for a plan: the licence text, copyright lines and NOTICE file
    of each pick and of each dependency, as most open-source licences require when you ship them.

    plan: the path of the plan file (from build_reuse_plan), or the plan's JSON.
    Returns the path of the file written and what in it needs attention. Copy that file into the
    project as THIRD_PARTY_NOTICES.md (it's long: copy it, don't retype it) and resolve those items.
    """
    with _anticipated():
        loaded, path = load_plan(plan)
    async with make_client() as client:
        notices = await NoticeCollector(client).collect(loaded, include_dependencies)
    markdown = notices_markdown(notices)
    file = save_notices(markdown, loaded, path)
    todo = markdown.partition("## ⚠️ Needs attention")[2].partition("\n## ")[0].strip()
    return (f"Notices for {len(notices.packages)} package(s) saved in `{file}`. Copy that file into the project as "
            "THIRD_PARTY_NOTICES.md.\n\n" + (f"Needs attention:\n\n{todo}" if todo else "Nothing needs attention."))


def _policy() -> Policy | None:
    path = find_policy()
    return load_policy(path) if path else None


@server.tool()
async def integrate_plan(plan: str, smoke_tests: dict[str, str] | None = None) -> str:
    """Check the plan's `depend` picks in a container (Docker or Podman; nothing runs on this machine):
    install each one, import it with the network off, and run its smoke test if one is given. A pick
    that fails is replaced by its next suitable alternative (up to 3 per component). Components with
    nothing working become 'write'. Returns the result per component (passed / failed / skipped, and
    what failed, at which step and why) and updates the plan file with every attempt.

    plan: the path of the plan file (from build_reuse_plan), or the plan's JSON.
    smoke_tests: {package name: test file}. For Python, a pytest file with one `def test_smoke():`
        (no fixtures); for TypeScript/JavaScript, an ES module using node:test. At most 30 lines,
        one documented call of the package's main use with an assert, no network, files only in a
        temporary folder. Packages without a test are installed and imported only. A test that
        passed before is kept in the plan and run again, so pass only new or changed ones.
    """
    with _anticipated():
        async with editing(plan) as (current, path):
            result = await _integrate(current, smoke_tests)
            path = save_plan(result, path)
    return _saved(path) + integration_summary(result)


async def _integrate(plan: BuildPlan, smoke_tests: dict[str, str] | None) -> BuildPlan:
    kit_for(plan.stack)
    policy = _policy()
    runtime = await DockerSandbox.check()     # explains how to install Docker
    cleanup_stale(runtime)
    sandbox = DockerSandbox(runtime=runtime,
                            limits=Limits.from_settings(policy.settings.get("integration") if policy else None))
    try:
        async with make_client() as client:
            async def verify(e):
                return await verify_candidate(e, plan.stack, plan.target_license, client, policy)
            tests = saved_tests(plan) | {k.lower(): v for k, v in (smoke_tests or {}).items()}
            return await run_integration(plan, sandbox, GivenTests(tests), verify=verify, policy=policy)
    finally:
        sandbox.close()


@server.tool()
async def find_alternative(plan: str, component_id: str, reason: str | None = None,
                           exclude: list[str] | None = None) -> str:
    """Replace a component's pick with the next suitable candidate, e.g. when its API doesn't fit the
    job or it failed in integrate_plan. Candidates that failed in the sandbox and names in `exclude`
    are skipped; the new pick gets the same licence, health and vulnerability checks as any pick;
    when the plan's alternatives run out, the component is searched again. Updates the plan file and
    returns the new pick: the component's integration is 'pending' (run integrate_plan again), or
    'failed' with nothing picked when nothing suitable is left.

    plan: the path of the plan file (from build_reuse_plan), or the plan's JSON.
    reason: why the current pick doesn't fit (recorded in the plan).
    """
    with _anticipated():
        policy = _policy()
        async with editing(plan) as (current, path), make_client() as client:
            await swap_pick(current, component_id, client, reason=reason, exclude=exclude or (), policy=policy)
            path = save_plan(current, path)
    return _saved(path) + integration_summary(current, component_id)


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()
