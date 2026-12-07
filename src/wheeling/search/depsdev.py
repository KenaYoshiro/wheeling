"""deps.dev lookups shared by the providers that lack a signal of their own (Go, Maven)."""

from __future__ import annotations

from urllib.parse import quote

import httpx

from wheeling.licenses.repo import github_repo

API = "https://api.deps.dev"


def q(s: str) -> str:
    return quote(s, safe="")


def licence_expression(lics: list[str]) -> str | None:
    """deps.dev's licence list as one expression; every listed licence applies."""
    lics = [x for x in lics if x and x != "non-standard"]
    return " AND ".join(f"({x})" if " " in x else x for x in lics) or None


def source_repo(version: dict) -> str | None:
    """The source repository deps.dev links a version to."""
    for p in version.get("relatedProjects") or []:
        if p.get("relationType") == "SOURCE_REPO" and (pid := (p.get("projectKey") or {}).get("id")):
            return f"https://{pid}"
    return None


async def project(client: httpx.AsyncClient, repository: str | None) -> dict:
    """deps.dev's copy of a GitHub project's facts (starsCount, openIssuesCount, license, description).
    Empty if it isn't a GitHub repository or deps.dev doesn't know it. Never raises."""
    gh = github_repo(repository)
    if gh is None:
        return {}
    try:
        r = await client.get(f"{API}/v3/projects/{q(f'github.com/{gh[0]}/{gh[1]}')}")
        data = r.json() if r.status_code == 200 else {}
    except (httpx.HTTPError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}
