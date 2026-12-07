"""MCP server: tools are registered and the licence tools answer without network."""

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
