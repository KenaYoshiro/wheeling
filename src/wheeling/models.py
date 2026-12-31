"""Data contracts passed between pipeline stages.

Every stage consumes and produces these models, and every model serialises to
JSON. That keeps stages swappable: you can run only the licence checker, feed
in your own component list, or plug a different search provider in.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, field_validator

# Version of the plan format (schema/v1/plan.json, docs/formats.md). It changes only when plans written
# before can no longer be read, or readers written for them break. New optional fields don't change it.
SCHEMA_VERSION = 1


def utcnow() -> datetime:
    return datetime.now(UTC)


# --------------------------------------------------------------------------- #
# Stage 1: decomposition
# --------------------------------------------------------------------------- #
class Component(BaseModel):
    """One buildable part of the user's idea (e.g. "JWT authentication")."""

    id: str = Field(description="Short slug, unique within a decomposition")
    name: str
    description: str
    keywords: list[str] = Field(default_factory=list, description="Search terms")
    suggested_packages: list[str] = Field(
        default_factory=list,
        description="Package names an LLM believes fit; always verified against the registry",
    )
    must_have: bool = True


class Decomposition(BaseModel):
    idea: str
    stack: str = Field(description="e.g. python, typescript")
    components: list[Component]


# --------------------------------------------------------------------------- #
# Stage 2: search
# --------------------------------------------------------------------------- #
class Source(StrEnum):
    GITHUB = "github"
    PYPI = "pypi"
    NPM = "npm"
    CRATES = "crates"
    GO = "go"
    MAVEN = "maven"
    GITLAB = "gitlab"
    CODEBERG = "codeberg"


FORGES = frozenset({Source.GITHUB, Source.GITLAB, Source.CODEBERG})  # repositories, not packages


class Candidate(BaseModel):
    source: Source
    name: str
    url: str
    description: str = ""
    license_raw: str | None = Field(None, description="Licence string exactly as the source reported it")
    repository: str | None = Field(None, description="Source repository URL, when the registry gives one")
    stars: int | None = None
    open_issues: int | None = Field(None, description="Open issues and pull requests (GitHub, Codeberg)")
    monthly_downloads: int | None = None
    last_activity: datetime | None = None
    archived: bool = False
    is_package: bool = Field(description="Installable from a package registry")
    latest_version: str | None = None
    search_rank: int = Field(0, description="0 = best match from the provider")


class RepoInfo(BaseModel):
    """Facts about a candidate's GitHub repository (GET /repos/{owner}/{repo})."""

    full_name: str
    license: str | None = Field(None, description="SPDX id GitHub detects; None = no licence file; "
                                                  "'NOASSERTION' = a file GitHub can't identify")
    archived: bool = False
    pushed_at: datetime | None = None
    stars: int | None = None
    open_issues: int | None = Field(None, description="Open issues and pull requests")


# --------------------------------------------------------------------------- #
# Stage 3: licence + trust
# --------------------------------------------------------------------------- #
class LicenseCategory(StrEnum):
    PUBLIC_DOMAIN = "public-domain"
    PERMISSIVE = "permissive"
    WEAK_COPYLEFT = "weak-copyleft"
    STRONG_COPYLEFT = "strong-copyleft"
    NETWORK_COPYLEFT = "network-copyleft"
    SOURCE_AVAILABLE = "source-available"  # BUSL, SSPL, Elastic... not open source
    PROPRIETARY = "proprietary"            # used for closed-source *target* projects
    NONE = "none"                          # no licence found = all rights reserved
    UNKNOWN = "unknown"                    # a licence exists but we can't classify it


class ReuseMode(StrEnum):
    DEPEND = "depend"          # install as a package dependency
    VENDOR = "vendor"          # copy source into your repo, keeping notices
    REFERENCE = "reference"    # read it to learn; do not copy code
    DO_NOT_USE = "do-not-use"


class LicenseVerdict(BaseModel):
    expression: str | None = Field(description="Normalised SPDX expression, or None if no licence")
    chosen: str | None = Field(None, description="For 'A OR B', the option we evaluated")
    category: LicenseCategory
    allowed_modes: list[ReuseMode]
    obligations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class TrustReport(BaseModel):
    score: float = Field(ge=0, le=1)
    days_since_activity: int | None = None
    status: str = Field("unknown", description="active, slow, finished, stale, archived or unknown")
    flags: list[str] = Field(default_factory=list)


class Advisory(BaseModel):
    """A known vulnerability affecting the version wheeling looked at (from OSV.dev)."""

    id: str = Field(description="Preferred id, usually GHSA-…")
    aliases: list[str] = Field(default_factory=list, description="The same issue in other databases (CVE-…, PYSEC-…)")
    summary: str = ""
    severity: str = Field(description="critical, high, medium, low or unknown")
    cvss: float | None = Field(None, description="CVSS v3 base score, when OSV gives a vector")
    fixed_in: list[str] = Field(default_factory=list, description="Versions that fix it; empty = no fix released")
    url: str


class Dependency(BaseModel):
    """A package a pick pulls in when you install it."""

    name: str
    version: str | None = None
    direct: bool = Field(description="Declared by the pick itself, rather than by one of its dependencies")
    license: str | None = Field(None, description="Normalised SPDX expression; None if none was found")
    license_source: str | None = Field(None, description="'deps.dev' or 'registry'")
    repository: str | None = Field(None, description="Source repository URL, when known")


class DependencyCheck(BaseModel):
    """The pick's dependency tree and the licences in it (task 2.6)."""

    version: str = Field(description="Version whose dependencies were read")
    source: str = Field(description="'deps.dev' (the resolved tree), 'go.mod' (a Go module's required "
                                    "modules), 'registry' or 'repository' (direct dependencies only, from the "
                                    "registry metadata or the repository's manifest)")
    manifest: str | None = Field(None, description="For 'repository': the manifest file read, e.g. pyproject.toml")
    approximate: bool = Field(
        False, description="The tree is from an earlier release, because deps.dev has none yet for the latest; "
                           "for go.mod, the file predates Go 1.17, so indirect dependencies may be missing")
    dependencies: list[Dependency] = Field(default_factory=list)


class Evaluation(BaseModel):
    candidate: Candidate
    license: LicenseVerdict
    trust: TrustReport
    reuse_mode: ReuseMode
    score: float
    reasons: list[str] = Field(default_factory=list)
    repo_license: str | None = Field(
        None, description="Licence GitHub detects in the source repository's LICENSE file, when it was checked "
                          "('none' if there is no licence file)")
    advisories: list[Advisory] | None = Field(
        None, description="Known vulnerabilities in latest_version (OSV.dev); None = not checked")
    dependencies: DependencyCheck | None = Field(
        None, description="Dependencies and their licences; None = not checked")


# --------------------------------------------------------------------------- #
# Stage 4: plan
# --------------------------------------------------------------------------- #
class IntegrationAttempt(BaseModel):
    """One candidate tried in the sandbox (ADR 002)."""

    candidate: str = Field(description="'source:name', e.g. 'pypi:fastapi'")
    version: str | None = None
    step: Literal["install", "import", "call"] = Field(description="The last step reached")
    ok: bool
    reason: str | None = Field(None, description="Why it failed: the key line of the output")
    seconds: float = 0.0
    built_from_source: bool = Field(False, description="No wheel: build code ran (in the sandbox)")
    smoke_test: str | None = Field(None, description="The generated call test (pytest or node:test file)")


class Integration(BaseModel):
    status: Literal["passed", "failed", "skipped", "pending"] = Field(
        description="'pending': the pick was swapped and hasn't been through the sandbox yet")
    attempts: list[IntegrationAttempt] = Field(default_factory=list)
    note: str | None = None


class ComponentPlan(BaseModel):
    component: Component
    pick: Evaluation | None = None
    alternatives: list[Evaluation] = Field(default_factory=list)
    status: Literal["reuse", "write"]
    integration: Integration | None = Field(None, description="Results of `wheeling integrate`, once it has run")


class CompatibilityIssue(BaseModel):
    severity: Literal["error", "warning"]
    licenses: list[str]
    components: list[str]
    message: str


class BuildPlan(BaseModel):
    schema_version: int = Field(
        SCHEMA_VERSION, json_schema_extra={"const": SCHEMA_VERSION},
        description="Version of this format. Plans from before wheeling 0.5 don't have it; they are version 1")
    idea: str
    stack: str
    target_license: str
    components: list[ComponentPlan]
    compatibility: list[CompatibilityIssue] = Field(default_factory=list)
    obligations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(
        default_factory=list,
        description="Searches or licence checks that failed (rate limits, timeouts). Non-empty means the plan "
                    "may be incomplete",
    )
    policy: dict | None = Field(
        None, description="The policy file applied (wheeling.toml): its path, a summary and its settings")
    generated_at: datetime = Field(default_factory=utcnow)
    disclaimer: str = (
        "Automated licence analysis is a starting point, not legal advice. "
        "Verify licences in the source repository and consult a lawyer for anything you ship."
    )

    @field_validator("schema_version")
    @classmethod
    def _known_version(cls, v: int) -> int:
        if v != SCHEMA_VERSION:
            raise ValueError(f"this plan has format version {v} and this wheeling ({SCHEMA_VERSION}) can't read it; "
                             "upgrade wheeling or make the plan again")
        return v

    @property
    def reused(self) -> list[ComponentPlan]:
        return [c for c in self.components if c.status == "reuse"]

    @property
    def to_write(self) -> list[ComponentPlan]:
        return [c for c in self.components if c.status == "write"]
