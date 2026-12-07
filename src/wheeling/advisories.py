"""Known vulnerabilities in a package version, from OSV.dev (task 2.5, ADR 001).

OSV aggregates the GitHub Advisory Database, PyPA's advisory database, npm advisories and others.
One package can appear under several ids for the same issue (GHSA-…, PYSEC-…, CVE-…); records
that share an id or alias are merged into one advisory.

``/v1/query`` is used rather than ``/v1/querybatch`` because it returns whole records, so each
package needs one request instead of one per advisory. Responses are not cached: advisory data
should be fresh.
"""

from __future__ import annotations

import logging
import math

import httpx

from wheeling.models import Advisory, Source

log = logging.getLogger(__name__)
API = "https://api.osv.dev/v1/query"
ECOSYSTEM = {Source.PYPI: "PyPI", Source.NPM: "npm", Source.CRATES: "crates.io", Source.GO: "Go", Source.MAVEN: "Maven"}
SEVERITY_ORDER = ["unknown", "low", "medium", "high", "critical"]
_GHSA_SEVERITY = {"LOW": "low", "MODERATE": "medium", "MEDIUM": "medium", "HIGH": "high", "CRITICAL": "critical"}
MAX_PAGES = 5


class OSVClient:
    """Never raises: a failed lookup returns None and adds a note to ``issues``."""

    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.issues: list[str] = []

    async def advisories(self, source: Source, name: str, version: str | None) -> list[Advisory] | None:
        """Advisories affecting ``name`` at ``version``, most severe first. None if not checked."""
        ecosystem = ECOSYSTEM.get(source)
        if ecosystem is None or not version:
            return None
        body: dict = {"package": {"name": name, "ecosystem": ecosystem}, "version": version}
        records: list[dict] = []
        try:
            for _ in range(MAX_PAGES):
                r = await self.client.post(API, json=body)
                r.raise_for_status()
                data = r.json()
                records += data.get("vulns") or []
                if not (token := data.get("next_page_token")):
                    break
                body["page_token"] = token
        except (httpx.HTTPError, ValueError, AttributeError) as e:
            log.warning("OSV lookup failed for %s %s: %s", name, version, e)
            self.issues.append(f"Couldn't check {name} {version} for known vulnerabilities on OSV.dev "
                               f"({type(e).__name__}).")
            return None
        return merge(records, name, ecosystem)


def merge(records: list[dict], name: str, ecosystem: str) -> list[Advisory]:
    """One Advisory per issue, from OSV records that may describe the same issue several times."""
    groups: list[list[dict]] = []
    for rec in records:
        if rec.get("withdrawn"):
            continue
        ids = {rec["id"], *rec.get("aliases", [])}
        hits = [g for g in groups if any(ids & {x["id"], *x.get("aliases", [])} for x in g)]
        merged = [rec] + [x for g in hits for x in g]
        groups = [g for g in groups if g not in hits] + [merged]

    out = []
    for group in groups:
        group.sort(key=lambda x: (not x["id"].startswith("GHSA-"), x["id"]))  # GHSA first: it rates severity
        main = group[0]
        ids = sorted({x["id"] for x in group} | {a for x in group for a in x.get("aliases", [])})
        severity, score = _severity(group)
        fixed = sorted({f for x in group for f in _fixed(x, name, ecosystem)})
        out.append(Advisory(
            id=main["id"], aliases=[i for i in ids if i != main["id"]],
            summary=next((x["summary"] for x in group if x.get("summary")), ""),
            severity=severity, cvss=score, fixed_in=fixed, url=f"https://osv.dev/vulnerability/{main['id']}",
        ))
    return sorted(out, key=lambda a: (-SEVERITY_ORDER.index(a.severity), a.id))


def _severity(group: list[dict]) -> tuple[str, float | None]:
    rated = [_GHSA_SEVERITY.get(str((x.get("database_specific") or {}).get("severity", "")).upper())
             for x in group]
    scores = [s for x in group for sev in x.get("severity") or []
              if sev.get("type") == "CVSS_V3" and (s := cvss3_score(sev.get("score", ""))) is not None]
    score = max(scores) if scores else None
    candidates = [r for r in rated if r] + ([cvss_rating(score)] if score is not None else [])
    return (max(candidates, key=SEVERITY_ORDER.index) if candidates else "unknown"), score


def _fixed(rec: dict, name: str, ecosystem: str) -> list[str]:
    """Versions that fix the issue, for this package (commit-hash ranges are skipped)."""
    out = []
    for aff in rec.get("affected") or []:
        pkg = aff.get("package") or {}
        if pkg.get("ecosystem") != ecosystem or str(pkg.get("name", "")).lower() != name.lower():
            continue
        for rng in aff.get("ranges") or []:
            if rng.get("type") not in ("ECOSYSTEM", "SEMVER"):
                continue
            for ev in rng.get("events") or []:
                if "fixed" in ev:
                    out.append(ev["fixed"])
                elif "last_affected" in ev:
                    out.append(f">{ev['last_affected']}")
    return out


# --------------------------------------------------------------------------- #
# CVSS v3.x base score (https://www.first.org/cvss/v3.1/specification-document)
# --------------------------------------------------------------------------- #
_AV = {"N": 0.85, "A": 0.62, "L": 0.55, "P": 0.2}
_AC = {"L": 0.77, "H": 0.44}
_PR = {"U": {"N": 0.85, "L": 0.62, "H": 0.27}, "C": {"N": 0.85, "L": 0.68, "H": 0.5}}
_UI = {"N": 0.85, "R": 0.62}
_CIA = {"H": 0.56, "L": 0.22, "N": 0.0}


def _roundup(x: float) -> float:
    i = round(x * 100_000)
    return i / 100_000 if i % 10_000 == 0 else (math.floor(i / 10_000) + 1) / 10


def cvss3_score(vector: str) -> float | None:
    """Base score of a CVSS:3.0 / 3.1 vector, or None if it isn't one."""
    if not vector.startswith(("CVSS:3.0/", "CVSS:3.1/")):
        return None
    try:
        m = dict(part.split(":", 1) for part in vector.split("/")[1:])
        scope = m["S"]
        iss = 1 - (1 - _CIA[m["C"]]) * (1 - _CIA[m["I"]]) * (1 - _CIA[m["A"]])
        impact = 6.42 * iss if scope == "U" else 7.52 * (iss - 0.029) - 3.25 * (iss - 0.02) ** 15
        exploitability = 8.22 * _AV[m["AV"]] * _AC[m["AC"]] * _PR[scope][m["PR"]] * _UI[m["UI"]]
    except (KeyError, ValueError):
        return None
    if impact <= 0:
        return 0.0
    total = impact + exploitability if scope == "U" else 1.08 * (impact + exploitability)
    return _roundup(min(total, 10))


def cvss_rating(score: float) -> str:
    return ("critical" if score >= 9 else "high" if score >= 7 else "medium" if score >= 4
            else "low" if score > 0 else "unknown")
