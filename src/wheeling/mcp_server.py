"""MCP server: lets any MCP-capable coding agent use wheeling as tools.

The *agent* does the decomposition (it already is an LLM), so the MCP server
needs no API key. Typical agent flow:

1. Agent breaks the user's idea into components.
2. Agent calls ``build_reuse_plan`` with them (``as_markdown=false`` for the plan JSON).
3. Agent calls ``integrate_plan``, passing a small smoke test per pick it wrote itself: wheeling
   installs, imports and tests each pick in a container and replaces the ones that fail.
4. Agent calls ``find_alternative`` for a pick that doesn't fit, then ``integrate_plan`` again.
5. Agent builds on the picks and writes only what's left.
6. Before shipping, agent calls ``third_party_notices`` with the plan JSON.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ValidationError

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
)
from wheeling.integrate import integrate_plan as run_integration
from wheeling.licenses import check_combination, evaluate
from wheeling.models import BuildPlan, Component, Decomposition
from wheeling.notices import NoticeCollector
from wheeling.notices import to_markdown as notices_markdown
from wheeling.pipeline import build_plan, make_client, verify_candidate
from wheeling.policy import Policy, PolicyError, find_policy, load_policy
from wheeling.report import to_markdown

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
    except (SandboxUnavailable, UnsupportedStack, PolicyError, NoSuchComponent) as e:
        raise ToolError(str(e)) from e
    except ValidationError as e:
        raise ToolError(f"plan_json isn't a wheeling plan ({e.error_count()} problem(s), first: "
                        f"{e.errors()[0]['msg']} at {'.'.join(map(str, e.errors()[0]['loc']))}).") from e


@server.tool()
async def build_reuse_plan(idea: str, stack: str, components: list[Component],
                           target_license: str | None = None, as_markdown: bool = True) -> str:
    """Find reusable open-source candidates for each component, check licences and project health,
    and report what can be reused (and how) versus what must be written.

    components: list of {id, name, description, keywords[2-4 search terms],
                suggested_packages[optional registry names], must_have}
    target_license: the licence of the project being built (SPDX id, or 'Proprietary'). Default: the
                    policy file's licence, else MIT.

    A policy file (wheeling.toml, or [tool.wheeling] in pyproject.toml) in the server's working
    folder is applied: banned or allowed licences, internal-only use, health minimums.
    """
    with _anticipated():
        policy = _policy()
    target = target_license or (policy.license if policy else None) or "MIT"
    plan = await build_plan(Decomposition(idea=idea, stack=stack, components=components), target, policy=policy)
    return to_markdown(plan) if as_markdown else plan.model_dump_json(indent=2)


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
async def third_party_notices(plan_json: str, include_dependencies: bool = True) -> str:
    """Write a THIRD_PARTY_NOTICES.md file for a plan: the licence text, copyright lines and NOTICE file
    of each pick and of each dependency, as most open-source licences require when you ship them.

    plan_json: the plan returned by build_reuse_plan with as_markdown=false.
    Save the result as THIRD_PARTY_NOTICES.md in the project and resolve its "Needs attention" items.
    """
    with _anticipated():
        plan = BuildPlan.model_validate_json(plan_json)
    async with make_client() as client:
        notices = await NoticeCollector(client).collect(plan, include_dependencies)
    return notices_markdown(notices)


def _policy() -> Policy | None:
    path = find_policy()
    return load_policy(path) if path else None


@server.tool()
async def integrate_plan(plan_json: str, smoke_tests: dict[str, str] | None = None) -> str:
    """Check the plan's `depend` picks in a container (Docker or Podman; nothing runs on this machine):
    install each one, import it with the network off, and run its smoke test if one is given. A pick
    that fails is replaced by its next suitable alternative (up to 3 per component). Returns the plan
    JSON with an `integration` result per component: status passed / failed / skipped, and every
    attempt with the step it failed at and why. Components with nothing working become 'write'.

    plan_json: the plan from build_reuse_plan (as_markdown=false) or a previous call.
    smoke_tests: {package name: test file}. For Python, a pytest file with one `def test_smoke():`
        (no fixtures); for TypeScript/JavaScript, an ES module using node:test. At most 30 lines,
        one documented call of the package's main use with an assert, no network, files only in a
        temporary folder. Packages without a test are installed and imported only.
    """
    with _anticipated():
        plan = BuildPlan.model_validate_json(plan_json)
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
            writer = GivenTests(smoke_tests) if smoke_tests else None
            plan = await run_integration(plan, sandbox, writer, verify=verify, policy=policy)
    finally:
        sandbox.close()
    return plan.model_dump_json(indent=2)


@server.tool()
async def find_alternative(plan_json: str, component_id: str, reason: str | None = None,
                           exclude: list[str] | None = None) -> str:
    """Replace a component's pick with the next suitable candidate, e.g. when its API doesn't fit the
    job or it failed in integrate_plan. Candidates that failed in the sandbox and names in `exclude`
    are skipped; the new pick gets the same licence, health and vulnerability checks as any pick;
    when the plan's alternatives run out, the component is searched again. Returns the updated plan
    JSON: the component's integration is 'pending' (run integrate_plan again), or 'failed' with
    status 'write' when nothing suitable is left.

    reason: why the current pick doesn't fit (recorded in the plan).
    """
    with _anticipated():
        plan = BuildPlan.model_validate_json(plan_json)
        policy = _policy()
        async with make_client() as client:
            await swap_pick(plan, component_id, client, reason=reason, exclude=exclude or (), policy=policy)
    return plan.model_dump_json(indent=2)


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()
