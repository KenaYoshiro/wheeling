"""MCP server: lets any MCP-capable coding agent use wheeling as tools.

The *agent* does the decomposition (it already is an LLM), so the MCP server
needs no API key. Typical agent flow:

1. Agent breaks the user's idea into components.
2. Agent calls ``build_reuse_plan`` with them.
3. Agent integrates the picks and writes only what's left.
4. Before shipping, agent calls ``third_party_notices`` with the plan JSON.
"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from wheeling import __version__
from wheeling.licenses import check_combination, evaluate
from wheeling.models import BuildPlan, Component, Decomposition
from wheeling.notices import NoticeCollector
from wheeling.notices import to_markdown as notices_markdown
from wheeling.pipeline import build_plan, make_client
from wheeling.policy import find_policy, load_policy
from wheeling.report import to_markdown

server = MCPServer(
    "wheeling",
    version=__version__,
    website_url="https://github.com/KenaYoshiro/wheeling",
    instructions=(
        "Before writing a new feature or project from scratch, break it into components and call "
        "build_reuse_plan to find maintained, licence-compatible open source to reuse. Respect the "
        "reuse mode: 'depend' = add as a dependency, 'vendor' = copy with licence notices, "
        "'reference' = read only, never copy. Never ignore licence conflicts reported in the plan."
    ),
)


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
    path = find_policy()
    policy = load_policy(path) if path else None   # PolicyError explains what's wrong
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
    plan = BuildPlan.model_validate_json(plan_json)
    async with make_client() as client:
        notices = await NoticeCollector(client).collect(plan, include_dependencies)
    return notices_markdown(notices)


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()
