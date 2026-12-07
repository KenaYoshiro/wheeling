from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

import typer

from wheeling import __version__
from wheeling.decompose import AnthropicDecomposer, load_components
from wheeling.licenses import check_combination, evaluate
from wheeling.pipeline import build_plan
from wheeling.report import to_markdown

app = typer.Typer(help="Find open source to reuse before your AI agent writes it from scratch.",
                  no_args_is_help=True)
lic_app = typer.Typer(help="Licence checks.", no_args_is_help=True)
app.add_typer(lic_app, name="license")


@app.callback()
def _main(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING, format="%(levelname)s %(message)s")


@app.command()
def version() -> None:
    """Print the version."""
    typer.echo(__version__)


@app.command()
def decompose(idea: str, stack: str = typer.Option("python", "--stack", "-s"),
              out: Path | None = typer.Option(None, "--out", "-o")) -> None:
    """Split an idea into components with an LLM (needs ANTHROPIC_API_KEY)."""
    d = AnthropicDecomposer().decompose(idea, stack)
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
    license: str = typer.Option("MIT", "--license", "-l", help="Your project's licence (SPDX id or 'Proprietary')"),
    components: Path | None = typer.Option(None, "--components", "-c",
                                              help="YAML/JSON component list; skips the LLM"),
    out: Path = typer.Option(Path("wheeling-plan"), "--out", "-o", help="Output path without extension"),
    limit: int = typer.Option(5, help="Candidates per provider per component"),
) -> None:
    """Build a reuse plan: components, vetted picks, licence check, what's left to write."""
    if components:
        d = load_components(components, idea=idea, stack=stack if stack != "python" else None)
    elif idea:
        typer.echo("Decomposing idea…", err=True)
        d = AnthropicDecomposer().decompose(idea, stack)
    else:
        raise typer.BadParameter("Give an idea or --components FILE")

    typer.echo(f"Searching for {len(d.components)} components…", err=True)
    result = asyncio.run(build_plan(d, target_license=license, limit=limit))
    out.with_suffix(".json").write_text(result.model_dump_json(indent=2))
    out.with_suffix(".md").write_text(to_markdown(result))
    errors = sum(1 for i in result.compatibility if i.severity == "error")
    typer.echo(f"{len(result.reused)}/{len(result.components)} components reusable · "
               f"{errors} licence conflict(s) · wrote {out}.md and {out}.json")
    raise typer.Exit(code=2 if errors else 0)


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


@app.command()
def mcp() -> None:
    """Run the MCP server over stdio (for Claude Code, Cursor, Codex…)."""
    from wheeling.mcp_server import main

    main()


if __name__ == "__main__":
    app()
