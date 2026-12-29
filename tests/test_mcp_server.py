"""MCP server: tools are registered and answer without network (respx where they fetch)."""

import re
from pathlib import Path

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
    out = await mcp_server.third_party_notices(plan.model_dump_json())
    assert "Notices for 1 package(s)" in out and "**x 1.0**: no licence file found" in out
    assert "# Third-party" not in out and "## " not in out
    md = Path(re.search(r"saved in `(.+?)`", out)[1]).read_text()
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


async def test_build_reuse_plan_saves_the_plan_and_names_the_file(monkeypatch, tmp_path):
    from wheeling.models import BuildPlan

    monkeypatch.chdir(tmp_path)
    out = await mcp_server.build_reuse_plan("URL shortener / QR!", "python", [])
    file = Path(re.match(r"Plan saved in `(.+?)`", out)[1])
    assert file.parent == tmp_path / "cache" / "plans" and file.name.startswith("url-shortener-qr-")
    assert "# Build plan" in out
    assert BuildPlan.model_validate_json(file.read_text()).idea == "URL shortener / QR!"
    assert "Nothing needs attention" in await mcp_server.third_party_notices(str(file))
    assert file.with_name(f"{file.stem}-notices.md").read_text().startswith("# Third-party notices")
    assert (await mcp_server.build_reuse_plan("x", "python", [], as_markdown=False)).startswith("{")


async def test_a_wrong_plan_path_says_what_to_pass(tmp_path):
    import pytest
    from mcp.server.mcpserver.exceptions import ToolError

    with pytest.raises(ToolError, match="No readable plan file at '/no/such.json'.*path build_reuse_plan returned"):
        await mcp_server.find_alternative("/no/such.json", "pdf")
    secret = tmp_path / "notes.txt"
    secret.write_text("password: hunter2")
    with pytest.raises(ToolError, match="isn't a wheeling plan") as e:
        await mcp_server.find_alternative(str(secret), "pdf")
    assert "hunter2" not in str(e.value) and secret.read_text() == "password: hunter2"


def test_a_plan_that_cannot_be_saved_in_place_goes_to_a_temporary_file(tmp_path):
    from wheeling.models import BuildPlan
    from wheeling.planfile import save_plan

    plan = BuildPlan(idea="x", stack="python", target_license="MIT", components=[])
    (tmp_path / "file").write_text("")
    path = save_plan(plan, tmp_path / "file" / "plan.json")      # its folder is a file
    try:
        assert BuildPlan.model_validate_json(path.read_text()) == plan
    finally:
        path.unlink()


def test_integration_summary_is_short_and_says_what_failed():
    from wheeling.models import BuildPlan, Candidate, Component, ComponentPlan, Integration, IntegrationAttempt
    from wheeling.report import integration_summary
    from wheeling.reuse import evaluate_candidate

    def part(id_, name, **integration):
        c = Candidate(source="pypi", name=name, url="https://x.y", license_raw="MIT", is_package=True,
                      latest_version="1.0", description="Does things")
        return ComponentPlan(component=Component(id=id_, name=id_, description="d"), status="reuse",
                             pick=evaluate_candidate(c, "python", "MIT"), integration=Integration(**integration))
    bad = IntegrationAttempt(candidate="pypi:a", version="2.0", step="import", ok=False, reason="ImportError: libpango")
    good = IntegrationAttempt(candidate="pypi:b", step="import", ok=True, seconds=1.23)
    plan = BuildPlan(idea="x", stack="python", target_license="MIT", obligations=["Keep the notice"], components=[
        part("pdf", "b", status="passed", attempts=[bad, good], note="Replaced a."),
        ComponentPlan(component=Component(id="core", name="Core", description="d"), status="write")])
    out = integration_summary(plan)
    assert "- `pdf`: b 1.0 (depend, MIT): ✅ passed (install and import only, 1.2 s)" in out
    assert "  - pypi:a 2.0 failed at import: ImportError: libpango\n  - Replaced a." in out
    assert "- `core`: no pick, write this part" in out and "- Keep the notice" in out
    assert "Does things" not in out and "Does things" in integration_summary(plan, "pdf")
