"""Snapshot the signals wheeling uses to tell finished libraries from abandoned ones (task 2.9).

For each package in packages.csv: its latest release date and monthly downloads (PyPI and
pypistats.org), and, when PyPI links a GitHub repository, that repository's archived flag, last
push, stars and open issues. Writes snapshot.json, which tests/test_stability_benchmark.py replays
offline.

    GITHUB_TOKEN=… python benchmark/stability/collect.py

Network only; not part of the test suite.
"""

from __future__ import annotations

import asyncio
import csv
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import httpx

from wheeling.licenses.repo import github_repo
from wheeling.search.registries import pypi_repository

HERE = Path(__file__).parent
NOW = datetime.now(UTC)


def days(stamp: str | None) -> int | None:
    return (NOW - datetime.fromisoformat(stamp.replace("Z", "+00:00"))).days if stamp else None


async def signals(client: httpx.AsyncClient, name: str, token: str | None) -> dict:
    r = await client.get(f"https://pypi.org/pypi/{name}/json")
    r.raise_for_status()
    data = r.json()
    uploads = [f["upload_time_iso_8601"] for files in data["releases"].values() for f in files]
    stats = await client.get(f"https://pypistats.org/api/packages/{name.lower()}/recent")
    row = {"release_days": days(max(uploads, default=None)),
           "downloads": stats.json()["data"]["last_month"] if stats.status_code == 200 else None,
           "repo": None}
    if gh := github_repo(pypi_repository(data["info"])):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        g = await client.get(f"https://api.github.com/repos/{gh[0]}/{gh[1]}", headers=headers)
        if g.status_code == 200:
            j = g.json()
            row["repo"] = {"full_name": j["full_name"], "archived": j["archived"], "push_days": days(j["pushed_at"]),
                           "stars": j["stargazers_count"], "open_issues": j["open_issues_count"]}
    return row


async def main() -> None:
    rows = list(csv.DictReader((HERE / "packages.csv").open()))
    token = os.getenv("GITHUB_TOKEN")
    out = {"as_of": NOW.date().isoformat(), "packages": {}}
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
        for row in rows:
            out["packages"][row["name"]] = await signals(client, row["name"], token)
            await asyncio.sleep(0.5)   # pypistats.org asks for gentle use
    (HERE / "snapshot.json").write_text(json.dumps(out, indent=1) + "\n")
    print(f"wrote {len(rows)} packages to snapshot.json")


if __name__ == "__main__":
    asyncio.run(main())
