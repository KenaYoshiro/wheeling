# Coding agents

wheeling is an MCP server that your agent starts itself. Install
[uv](https://docs.astral.sh/uv/getting-started/installation/) first: `uvx` downloads and runs wheeling.

`GITHUB_TOKEN` is optional but recommended: it raises GitHub's search limit from 10 to 30 a minute. Create a
[token](https://github.com/settings/personal-access-tokens) with no permissions, and don't commit it.

=== "Claude Code"

    ```bash
    claude mcp add wheeling --scope user -e GITHUB_TOKEN=$GITHUB_TOKEN -- uvx wheeling mcp
    ```

    `--scope user` makes it available in all your projects. To share it with a team, put this in `.mcp.json` in the
    project's root instead:

    ```json
    {
      "mcpServers": {
        "wheeling": {
          "command": "uvx",
          "args": ["wheeling", "mcp"],
          "env": { "GITHUB_TOKEN": "${GITHUB_TOKEN:-}" }
        }
      }
    }
    ```

=== "Cursor"

    In `~/.cursor/mcp.json` (all projects) or `.cursor/mcp.json` (one project):

    ```json
    {
      "mcpServers": {
        "wheeling": {
          "command": "uvx",
          "args": ["wheeling", "mcp"],
          "env": { "GITHUB_TOKEN": "${env:GITHUB_TOKEN}" }
        }
      }
    }
    ```

=== "Codex"

    In `~/.codex/config.toml`:

    ```toml
    [mcp_servers.wheeling]
    command = "uvx"
    args = ["wheeling", "mcp"]
    env_vars = ["GITHUB_TOKEN"]     # passed on from your shell
    startup_timeout_sec = 60        # the first start downloads wheeling
    tool_timeout_sec = 1200
    ```

    Keep `tool_timeout_sec`: Codex stops a tool after 60 seconds by default, and testing the picks takes minutes.

=== "GitHub Copilot"

    For Copilot CLI:

    ```bash
    copilot mcp add wheeling --env GITHUB_TOKEN=$GITHUB_TOKEN -- uvx wheeling mcp
    ```

    That writes `~/.copilot/mcp-config.json`, which Copilot in VS Code reads too. To edit it yourself:

    ```json
    {
      "mcpServers": {
        "wheeling": {
          "type": "stdio",
          "command": "uvx",
          "args": ["wheeling", "mcp"],
          "env": { "GITHUB_TOKEN": "${GITHUB_TOKEN:-}" },
          "tools": ["*"]
        }
      }
    }
    ```

=== "Gemini CLI"

    In `~/.gemini/settings.json`:

    ```json
    {
      "mcpServers": {
        "wheeling": {
          "command": "uvx",
          "args": ["wheeling", "mcp"],
          "env": { "GITHUB_TOKEN": "$GITHUB_TOKEN" },
          "timeout": 1200000
        }
      }
    }
    ```

    The `env` line matters: Gemini CLI hides variables with TOKEN in their name from servers unless they're listed.

=== "Others"

    Most agents take the same `mcpServers` block in their own settings file:

    ```json
    {
      "mcpServers": {
        "wheeling": { "command": "uvx", "args": ["wheeling", "mcp"] }
      }
    }
    ```

    wheeling is also in the
    [official MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.KenaYoshiro/wheeling)
    as `io.github.KenaYoshiro/wheeling`.

If you installed wheeling with pip, use `wheeling` as the command and `mcp` as its only argument.

## What to ask

> Use wheeling to plan a tool that turns RSS feeds into a Markdown digest, in Python. Then run integrate_plan with a smoke
> test you write for each pick.

> The HTML converter doesn't fit. Use find_alternative to replace it, then integrate the plan again.

To have it used without asking, add a line to your agent's instructions file (`CLAUDE.md`, `AGENTS.md`, …):

> Before writing a new feature or project from scratch, use wheeling's build_reuse_plan to look for open source to reuse.

## The tools

| Tool | Parameters | What it does |
|---|---|---|
| `build_reuse_plan` | `idea`, `stack`, `components`, `target_license`, `as_markdown` | Finds and checks candidates. Returns a report and the path of the saved plan. |
| `integrate_plan` | `plan`, `smoke_tests` | Installs, imports and tests the picks in a container, and replaces the ones that fail. |
| `find_alternative` | `plan`, `component_id`, `reason`, `exclude` | Swaps a pick for the next good candidate. |
| `third_party_notices` | `plan`, `include_dependencies` | Writes the licence notices file. |
| `check_license` | `license_expression`, `target_license` | What a licence lets you do. |
| `check_license_compatibility` | `licenses`, `target_license` | Whether licences can be combined. |

`plan` is the path `build_reuse_plan` returns; plans are kept in `~/.cache/wheeling/plans`. The agent splits the idea into
components itself, so wheeling needs no LLM key.

## If something doesn't work

| Problem | What to do |
|---|---|
| The server doesn't start | Check that `uvx wheeling version` works in a terminal. A desktop app may not see your shell's `PATH`: give the full path of `uvx`. |
| "'docker' isn't installed" or "not running" | Start Docker or Podman. Plans work without it; `integrate_plan` doesn't. |
| A tool call times out | Raise the agent's tool timeout to 20 minutes. The first `integrate_plan` also downloads the sandbox image. |
| "Search incomplete" in the plan | Set `GITHUB_TOKEN`, and ask again in a few minutes. |
| The newest tools are missing | Use `wheeling@latest` instead of `wheeling` in the arguments, then restart the agent. |
