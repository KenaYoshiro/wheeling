"""Spike for task 2.1: how good is deps.dev compared with what wheeling reads today?

For each sample package it compares:
- licence: registry metadata as wheeling reads it now vs deps.dev `licenses`, both run through
  wheeling's normaliser, and the reuse modes each would give an MIT project;
- freshness: deps.dev default version vs the registry's latest version;
- coverage: advisories, resolved dependency graph, linked source repository;
- latency of the deps.dev calls.

    python benchmark/spikes/deps_dev_eval.py            # prints a summary, writes deps_dev_results.json

Network only; not part of the test suite. Results are discussed in docs/adr/001-deps-dev.md.
"""

from __future__ import annotations

import asyncio
import json
import statistics
import time
from pathlib import Path
from urllib.parse import quote

import httpx

from wheeling.licenses import evaluate, parse
from wheeling.search.registries import _license_from_info

API = "https://api.deps.dev/v3"
HERE = Path(__file__).parent

# Popular packages plus deliberate licence traps (dual, weak/strong/network copyleft, custom, proprietary).
PYPI = [
    "fastapi", "pyjwt", "weasyprint", "rq", "stripe", "fastapi-mail", "celery", "dramatiq", "apscheduler",
    "reportlab", "xhtml2pdf", "requests", "numpy", "pillow", "psycopg2", "pyqt5", "mysql-connector-python",
    "paramiko", "chardet", "pygments", "certifi", "cryptography", "typing-extensions", "ansible", "black",
    "pyyaml", "jinja2", "uvicorn", "httpx", "sqlalchemy", "gunicorn", "django", "flask", "matplotlib",
    "pymupdf", "qrcode", "scrapy", "pandas", "torch", "langchain",
]
NPM = [
    "express", "react", "lodash", "pdfkit", "jspdf", "pdf-lib", "axios", "next", "typescript", "@types/node",
    "moment", "chalk", "ws", "sharp", "node-forge", "caniuse-lite", "mongodb", "mysql2", "highcharts",
    "ag-grid-community", "mapbox-gl", "@mui/material", "left-pad", "jszip", "dompurify",
    "@elastic/elasticsearch", "sequelize", "graphql", "three", "font-awesome",
]


def enc(s: str) -> str:
    return quote(s, safe="")


async def timed_get(client: httpx.AsyncClient, url: str, latencies: list[float], **kw) -> httpx.Response | None:
    t0 = time.perf_counter()
    try:
        r = await client.get(url, **kw)
    except httpx.HTTPError:
        return None
    latencies.append(time.perf_counter() - t0)
    return r


async def registry_view(client: httpx.AsyncClient, system: str, name: str) -> dict:
    """What wheeling's providers read today."""
    if system == "pypi":
        r = await client.get(f"https://pypi.org/pypi/{name}/json")
        if r.status_code != 200:
            return {"found": False}
        info = r.json()["info"]
        return {"found": True, "version": info["version"],
                "license": info.get("license_expression") or _license_from_info(info)}
    r = await client.get(f"https://registry.npmjs.org/{enc(name)}/latest")
    if r.status_code != 200:
        return {"found": False}
    meta = r.json()
    lic = meta.get("license")
    if isinstance(lic, dict):
        lic = lic.get("type")
    return {"found": True, "version": meta.get("version"), "license": lic}


async def depsdev_view(client: httpx.AsyncClient, system: str, name: str, latencies: list[float]) -> dict:
    pkg = await timed_get(client, f"{API}/systems/{system}/packages/{enc(name)}", latencies)
    if pkg is None or pkg.status_code != 200:
        return {"found": False}
    default = next((v["versionKey"]["version"] for v in pkg.json().get("versions", []) if v.get("isDefault")), None)
    if not default:
        return {"found": True, "version": None}
    base = f"{API}/systems/{system}/packages/{enc(name)}/versions/{enc(default)}"
    ver, deps = await asyncio.gather(timed_get(client, base, latencies),
                                     timed_get(client, base + ":dependencies", latencies))
    v = ver.json() if ver is not None and ver.status_code == 200 else {}
    out = {
        "found": True, "version": default,
        "licenses": v.get("licenses", []),
        "advisories": [a["id"] for a in v.get("advisoryKeys", [])],
        "source_repo": next((p["projectKey"]["id"] for p in v.get("relatedProjects", [])
                             if p.get("relationType") == "SOURCE_REPO"), None),
        "deps_status": None if deps is None else deps.status_code,
    }
    if deps is not None and deps.status_code == 200:
        nodes = deps.json().get("nodes", [])
        out["deps_direct"] = sum(n["relation"] == "DIRECT" for n in nodes)
        out["deps_total"] = sum(n["relation"] != "SELF" for n in nodes)
        out["deps_errors"] = sorted({e for n in nodes for e in n.get("errors", [])})[:3]
        if out["deps_total"]:
            out["dep_license_lookups_needed"] = len({(n["versionKey"]["name"], n["versionKey"]["version"])
                                                     for n in nodes if n["relation"] != "SELF"})
    return out


def judge(raw: str | None) -> dict:
    p = parse(raw)
    v = evaluate(raw, "MIT")
    return {"expression": p.expression, "category": v.category.value,
            "modes": sorted(m.value for m in v.allowed_modes),
            "unrecognised": any("Unrecognised" in w or "free text" in w for w in p.warnings)}


async def one(client, system, name, latencies, sem):
    async with sem:
        reg, dd = await asyncio.gather(registry_view(client, system, name),
                                       depsdev_view(client, system, name, latencies))
    dd_raw = " AND ".join(dd.get("licenses") or []) or None  # relationship unspecified: be conservative
    if dd_raw and "non-standard" in dd_raw:
        dd_raw = dd_raw.replace("non-standard", "LicenseRef-non-standard")
    return {"system": system, "name": name, "registry": reg, "depsdev": dd,
            "ours": judge(reg.get("license")), "theirs": judge(dd_raw) if dd.get("found") else None}


async def main() -> None:
    latencies: list[float] = []
    sem = asyncio.Semaphore(8)
    async with httpx.AsyncClient(timeout=30, follow_redirects=True,
                                 headers={"User-Agent": "wheeling-spike (+https://github.com/KenaYoshiro/wheeling)"}) as c:
        rows = await asyncio.gather(*([one(c, "pypi", n, latencies, sem) for n in PYPI] +
                                      [one(c, "npm", n, latencies, sem) for n in NPM]))
    (HERE / "deps_dev_results.json").write_text(json.dumps(rows, indent=2))

    print(f"{'pkg':<28} {'registry licence → ours':<42} {'deps.dev licences → theirs':<42} {'same modes'}")
    for r in rows:
        if not r["theirs"]:
            print(f"{r['system']}:{r['name']:<23} NOT IN deps.dev")
            continue
        o, t = r["ours"], r["theirs"]
        reg = str(r["registry"].get("license"))[:20]
        print(f"{r['system'][:2]}:{r['name']:<25} {reg:<20} → {str(o['expression'])[:19]:<19} "
              f"{str(r['depsdev']['licenses'])[:20]:<20} → {str(t['expression'])[:19]:<19} "
              f"{'✓' if o['modes'] == t['modes'] else '✗'}")

    found = [r for r in rows if r["theirs"]]
    n = len(rows)
    print("\n== Summary ==")
    print(f"packages: {n}  in deps.dev: {len(found)}")
    print(f"licence present  ours: {sum(bool(r['ours']['expression']) for r in rows)}  "
          f"deps.dev: {sum(bool(r['depsdev'].get('licenses')) for r in found)}")
    print(f"unrecognised/free-text  ours: {sum(r['ours']['unrecognised'] for r in rows)}  "
          f"deps.dev: {sum(r['theirs']['unrecognised'] for r in found)}  "
          f"(deps.dev 'non-standard': {sum('non-standard' in (r['depsdev'].get('licenses') or []) for r in found)})")
    print(f"same reuse modes for an MIT project: {sum(r['ours']['modes'] == r['theirs']['modes'] for r in found)}"
          f"/{len(found)}")
    print(f"default version == registry latest: "
          f"{sum(r['depsdev'].get('version') == r['registry'].get('version') for r in found)}/{len(found)}")
    print(f"with advisories on default version: {sum(bool(r['depsdev'].get('advisories')) for r in found)}")
    print(f"source repo linked: {sum(bool(r['depsdev'].get('source_repo')) for r in found)}/{len(found)}")
    graphs = [r for r in found if r["depsdev"].get("deps_status") == 200]
    print(f"dependency graph available: {len(graphs)}/{len(found)}  "
          f"(with errors: {sum(bool(r['depsdev'].get('deps_errors')) for r in graphs)})")
    if graphs:
        totals = [r["depsdev"]["deps_total"] for r in graphs]
        print(f"transitive deps per package: median {statistics.median(totals)}  max {max(totals)}")
    if latencies:
        lat = sorted(latencies)
        print(f"deps.dev latency: median {statistics.median(lat) * 1000:.0f} ms  "
              f"p95 {lat[int(len(lat) * 0.95)] * 1000:.0f} ms  over {len(lat)} calls")


if __name__ == "__main__":
    asyncio.run(main())
