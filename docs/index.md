# wheeling

**Find maintained, licence-compatible open source to reuse before your AI agent writes it from scratch.**

wheeling takes a project idea split into components, searches GitHub, GitLab, Codeberg, PyPI, npm, crates.io, Go modules
and Maven Central for each one, and checks licences, health and known vulnerabilities. You get a plan of what to reuse,
how, and what you really have to write. For Python and TypeScript it then tests the picks in a sandbox and starts the
project.

![A reuse plan for an invoicing SaaS, then a licence conflict caught](demo.gif)

!!! note "Beta"
    The plan format is [stable](formats.md). Commands and MCP tools may still change before 1.0; each break is listed in the
    [changelog](https://github.com/KenaYoshiro/wheeling/blob/main/CHANGELOG.md).

## With a coding agent

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), and [Docker](https://docs.docker.com/get-docker/)
or Podman if you want the picks tested. No LLM key: your agent does the thinking.

For Claude Code (see [the other agents](agents.md)):

```bash
claude mcp add wheeling -e GITHUB_TOKEN=$GITHUB_TOKEN -- uvx wheeling mcp
```

Then ask for a project:

> Use wheeling to plan a self-hosted URL shortener with click analytics and QR codes, in Python. Then run integrate_plan
> with a smoke test you write for each pick, and show me the results.

## In the terminal

```bash
pip install "wheeling[all]"
export GITHUB_TOKEN=github_pat_...   # optional, raises GitHub's search limit; needs no permissions
```

Describe the project in `parts.yaml`:

```yaml
idea: "A URL shortener with QR codes"
stack: python
components:
  - id: web
    name: Web API
    description: HTTP API that creates links and redirects visitors
    keywords: [web framework, rest api]
    suggested_packages: [fastapi, flask]
  - id: qr
    name: QR codes
    description: Make a QR code image for a link
    keywords: [qr code]
    suggested_packages: [qrcode, segno]
```

Then plan, test the picks in a container, and create the project:

```bash
wheeling plan --components parts.yaml --license MIT      # writes wheeling-plan.md and wheeling-plan.json
wheeling integrate wheeling-plan.json --no-llm           # needs Docker or Podman
wheeling init wheeling-plan.json my-app --no-llm
```

With [an LLM](configuration.md#an-llm-for-the-terminal) you can skip the file: `wheeling plan "A URL shortener with QR codes"`.

## Reading a plan

| How | Meaning |
|---|---|
| 📦 `depend` | Install it as a package. |
| 📁 `vendor` | Copy its source into your project, keeping its notices. |
| 👀 `reference` | Read it for ideas only: its licence, or its health, rules out more. |
| ⛔ `do-not-use` | Critical vulnerability with no fix, a licence that forbids this use, or signs of malware. |
| ✍️ write it | Nothing suitable was found. |

A ❌ under *Licence compatibility* means two picks, or a pick and your licence, can't be combined. *Search incomplete* means a
site was busy, so run the plan again later. The [licence policy](license-policy.md) explains the verdicts.

!!! warning "Not legal advice"
    The licence checks are a conservative screening tool. Confirm licences in the source repository, and talk to a lawyer about
    anything you ship commercially.
