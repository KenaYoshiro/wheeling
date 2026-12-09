"""MCP server: tools are registered and answer without network (respx where they fetch)."""

from wheeling import __version__, mcp_server


def test_server_metadata():
    assert mcp_server.server.name == "wheeling"
    assert mcp_server.server.version == __version__


def test_check_license_tool():
    verdict = mcp_server.check_license("GPL-3.0", "MIT")
    assert verdict["category"] == "strong-copyleft" and "depend" not in verdict["allowed_modes"]


def test_check_license_compatibility_tool():
    assert mcp_server.check_license_compatibility(["MIT", "BSD-3-Clause"], "MIT") == []
    [issue] = mcp_server.check_license_compatibility(["Apache-2.0", "GPL-2.0-only"], "GPL-2.0-only")
    assert issue["severity"] == "error"


async def test_third_party_notices_tool(respx_mock):
    from wheeling.models import BuildPlan

    respx_mock.get("https://pypi.org/pypi/x/json").respond(404)
    respx_mock.get("https://raw.githubusercontent.com/spdx/license-list-data/main/text/MIT.txt").respond(
        200, text="MIT License")
    plan = BuildPlan.model_validate({
        "idea": "x", "stack": "python", "target_license": "MIT", "components": [{
            "component": {"id": "a", "name": "A", "description": "a"}, "status": "reuse",
            "pick": {"candidate": {"source": "pypi", "name": "x", "url": "https://pypi.org/project/x/",
                                   "license_raw": "MIT", "is_package": True, "latest_version": "1.0"},
                     "license": {"expression": "MIT", "category": "permissive", "allowed_modes": ["depend"]},
                     "trust": {"score": 0.9}, "reuse_mode": "depend", "score": 1.0}}]})
    md = await mcp_server.third_party_notices(plan.model_dump_json())
    assert md.startswith("# Third-party notices") and "### MIT (standard text)" in md


async def test_build_reuse_plan_reports_a_broken_policy(tmp_path, monkeypatch):
    import pytest
    from mcp.server.mcpserver.exceptions import ToolError

    monkeypatch.chdir(tmp_path)
    (tmp_path / "wheeling.toml").write_text("[licenses]\ndeny = ['MTI']\n")
    with pytest.raises(ToolError, match="Did you mean 'MIT'"):
        await mcp_server.build_reuse_plan("x", "python", [])


async def test_errors_the_agent_can_act_on_keep_their_message(monkeypatch, tmp_path):
    import pytest
    from mcp.server.mcpserver.exceptions import ToolError

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("WHEELING_CONTAINER", "no-such-container-runtime")
    plan = '{"idea": "x", "stack": "python", "target_license": "MIT", "components": []}'
    with pytest.raises(ToolError, match="only inside a container"):
        await mcp_server.integrate_plan(plan)
    with pytest.raises(ToolError, match="not 'go'"):
        await mcp_server.integrate_plan(plan.replace("python", "go"))
    with pytest.raises(ToolError, match="isn't a wheeling plan .* at idea"):
        await mcp_server.integrate_plan("{}")
    with pytest.raises(ToolError, match="No component 'nope'"):
        await mcp_server.find_alternative(plan, "nope")
