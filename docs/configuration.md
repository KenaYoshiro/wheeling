# Configuration

## Policy file

Put a `wheeling.toml` in your project, or the same tables under `[tool.wheeling]` in `pyproject.toml`. `wheeling plan` and the
MCP server apply the one in the current folder. Every setting is optional.

```toml
[project]
license = "MIT"
internal_only = false

[licenses]
allow = ["MIT", "BSD-*", "Apache-2.0"]
deny = ["AGPL-*", "SSPL-1.0"]

[health]
min_stars = 50
min_monthly_downloads = 5000
max_age_days = 540

[integration]
install_seconds = 600
memory = "4g"
```

`wheeling policy check` validates it: a typo or an unknown licence is an error, not a rule that silently does nothing. Use
`--policy FILE` for another file and `--no-policy` to ignore it.

| Setting | Default | Meaning |
|---|---|---|
| `[project] license` | `MIT` | Your project's licence, when you don't pass `--license`. `Proprietary` for closed source. |
| `[project] internal_only` | `false` | The project is never distributed, so GPL code may be used. AGPL still may not. |
| `[licenses] allow` | any | If set, every other licence is reference only. |
| `[licenses] deny` | none | Never depend on or copy these. Wins over `allow`. |
| `[health] min_stars` | 20 | Repositories with fewer stars are reference only. |
| `[health] min_monthly_downloads` | none | Registry packages with fewer downloads are reference only. |
| `[health] max_age_days` | 730 | Candidates inactive for longer are reference only. |
| `[integration] install_seconds` | 300 | Limit for installing all picks |
| `[integration] import_seconds`, `call_seconds` | 30 | Limit for one import check, one smoke test |
| `[integration] run_seconds` | 900 | No new replacement round after this |
| `[integration] fallbacks` | 3 | Alternatives tried per component |
| `[integration] memory`, `cpus`, `pids` | `2g`, 2, 256 | Limits of each container |

The licence rules apply to dependencies too. [Licence policy](license-policy.md#your-own-policy-wheelingtoml) explains how they
combine with the built-in rules.

## Environment variables

| Variable | Meaning |
|---|---|
| `GITHUB_TOKEN` (or `GH_TOKEN`) | Raises GitHub's search limit. Needs no permissions. |
| `GITLAB_TOKEN` | Raises GitLab's search limit. Needs the `read_api` scope. |
| `ANTHROPIC_API_KEY` | For Claude, in the terminal |
| `OPENAI_API_KEY`, `OPENAI_BASE_URL` | For OpenAI, or any server with the same API |
| `WHEELING_PROVIDER`, `WHEELING_MODEL` | Defaults for `--provider` and `--model` |
| `WHEELING_CONTAINER` | `docker` (default) or `podman` |
| `WHEELING_CACHE_DIR` | Where responses and plans are kept |
| `WHEELING_NO_CACHE` | `1` turns the 24-hour response cache off |

None of these are passed into the sandbox.

## An LLM for the terminal

With a coding agent you don't need this. In the terminal, an LLM splits an idea into components and writes smoke tests.

| LLM | What to set |
|---|---|
| Claude (default) | `ANTHROPIC_API_KEY` |
| OpenAI | `OPENAI_API_KEY`, `--provider openai --model <name>` |
| Ollama, LM Studio, vLLM, LiteLLM | `--provider openai --model <name> --base-url <address>` |

## Exit codes

| Command | Code |
|---|---|
| `plan`, `license compat` | 2 on a licence conflict |
| `integrate` | 1 if a component failed, 3 if it couldn't run (no Docker, unsupported stack) |
| `alternative` | 1 if nothing suitable is left |
| `vendor check` | 1 if a file or a licence is missing or changed without its header |
| Any | 1 on bad input |
