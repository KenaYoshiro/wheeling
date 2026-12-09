"""Your organisation's rules, from ``wheeling.toml`` or ``[tool.wheeling]`` in pyproject.toml (task 2.8).

    [project]
    license = "MIT"            # default for --license
    internal_only = false      # never distributed: the GPL family may be used (AGPL still may not)

    [licenses]
    allow = ["MIT", "BSD-*", "Apache-2.0"]    # optional: anything else is reference only
    deny = ["AGPL-*", "SSPL-1.0"]             # never depend on or copy these

    [health]
    min_stars = 100                # GitHub candidates below this are reference only
    min_monthly_downloads = 10000  # registry candidates below this are reference only
    max_age_days = 540             # no release or commit for longer: reference only

    [integration]                  # `wheeling integrate` / `init` sandbox limits (ADR 002)
    install_seconds = 300          # the whole install phase
    import_seconds = 30            # one import check
    call_seconds = 30              # one smoke test
    run_seconds = 900              # no new fallback round after this
    fallbacks = 3                  # alternatives tried per component
    memory = "2g"                  # per container
    cpus = 2
    pids = 256

Every setting is optional. Mistakes are reported with the file, the setting and what's wrong,
never silently ignored.
"""

from __future__ import annotations

import difflib
import tomllib
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from wheeling.licenses import NO_RULES, LicenseRules, parse
from wheeling.licenses.spdx import known_ids
from wheeling.trust import TrustPolicy

FILE_NAME = "wheeling.toml"


class PolicyError(ValueError):
    """The policy file can't be used. The message lists every problem, one per line."""


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Project(_Section):
    license: str | None = None
    internal_only: bool = False


class _Licenses(_Section):
    allow: list[str] | None = None
    deny: list[str] = Field(default_factory=list)


class _Health(_Section):
    min_stars: int | None = Field(None, ge=0)
    min_monthly_downloads: int | None = Field(None, ge=0)
    max_age_days: int | None = Field(None, ge=30)


class _Integration(_Section):
    install_seconds: float | None = Field(None, ge=10)
    import_seconds: float | None = Field(None, ge=1)
    call_seconds: float | None = Field(None, ge=1)
    run_seconds: float | None = Field(None, ge=30)
    fallbacks: int | None = Field(None, ge=0, le=10)
    memory: str | None = Field(None, pattern=r"^\d+(\.\d+)?[kmgKMG]?$")
    cpus: float | None = Field(None, gt=0)
    pids: int | None = Field(None, ge=16)


class PolicyFile(_Section):
    project: _Project = Field(default_factory=_Project)
    licenses: _Licenses = Field(default_factory=_Licenses)
    health: _Health = Field(default_factory=_Health)
    integration: _Integration = Field(default_factory=_Integration)


@dataclass
class Policy:
    source: str | None = None                  # the file it came from
    license: str | None = None                 # default target licence
    rules: LicenseRules = NO_RULES
    trust: TrustPolicy = field(default_factory=TrustPolicy)
    settings: dict = field(default_factory=dict)   # what the file set, for the plan's record

    def summary(self) -> str:
        """One line for reports: what this policy changes."""
        bits = []
        if self.rules.internal_only:
            bits.append("internal-only project")
        if self.rules.allow is not None:
            bits.append(f"allowed licences: {', '.join(self.rules.allow)}")
        if self.rules.deny:
            bits.append(f"banned licences: {', '.join(self.rules.deny)}")
        h = self.settings.get("health", {})
        if "min_stars" in h:
            bits.append(f"at least {h['min_stars']:,} stars")
        if "min_monthly_downloads" in h:
            bits.append(f"at least {h['min_monthly_downloads']:,} downloads/month")
        if "max_age_days" in h:
            bits.append(f"active in the last {h['max_age_days']} days")
        i = self.settings.get("integration", {})
        for key, words in (("install_seconds", "install limit {:g} s"), ("import_seconds", "import limit {:g} s"),
                           ("call_seconds", "smoke-test limit {:g} s"), ("run_seconds", "integration limit {:g} s"),
                           ("fallbacks", "{} fallback(s)"), ("memory", "{} memory"), ("cpus", "{:g} CPU(s)"),
                           ("pids", "{} processes")):
            if key in i:
                bits.append(words.format(i[key]))
        return "; ".join(bits) or "no changes to the defaults"


DEFAULT = Policy()


def find_policy(folder: Path | None = None) -> Path | None:
    """wheeling.toml in ``folder`` (default: the current folder), else a pyproject.toml there that
    has a [tool.wheeling] table."""
    folder = folder or Path()   # relative, so messages say "wheeling.toml"
    if (f := folder / FILE_NAME).is_file():
        return f
    pyproject = folder / "pyproject.toml"
    if pyproject.is_file():
        try:
            if "wheeling" in tomllib.loads(pyproject.read_text(encoding="utf-8")).get("tool", {}):
                return pyproject
        except (tomllib.TOMLDecodeError, UnicodeDecodeError):
            return None
    return None


def load_policy(path: Path) -> Policy:
    """Read and check a policy file. Raises PolicyError listing every problem."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise PolicyError(f"{path}: can't read it ({e.strerror or e}).") from None
    except tomllib.TOMLDecodeError as e:
        raise PolicyError(f"{path}: not valid TOML ({e}).") from None
    if path.name == "pyproject.toml":
        data = data.get("tool", {}).get("wheeling", {})
        prefix = "tool.wheeling."
    else:
        prefix = ""
    return policy_from_dict(data, str(path), prefix)


def policy_from_dict(data: dict, source: str = FILE_NAME, prefix: str = "") -> Policy:
    try:
        f = PolicyFile.model_validate(data)
    except ValidationError as e:
        raise PolicyError("\n".join(f"{source}: {_problem(err, prefix)}" for err in e.errors())) from None

    problems = []
    ids = known_ids()
    for section, patterns in (("allow", f.licenses.allow or []), ("deny", f.licenses.deny)):
        for p in patterns:
            if not any(fnmatchcase(i.lower(), p.lower()) for i in ids):
                close = difflib.get_close_matches(p, ids, n=1)
                hint = f" Did you mean '{close[0]}'?" if close else ""
                problems.append(f"[{prefix}licenses] {section}: '{p}' matches no SPDX licence id.{hint}")
    if f.project.license is not None:
        expr = parse(f.project.license).expression
        if expr is None or "LicenseRef-" in expr:
            problems.append(f"[{prefix}project] license: '{f.project.license}' isn't a licence wheeling "
                            "recognises; use an SPDX id such as MIT, or Proprietary.")
    if problems:
        raise PolicyError("\n".join(f"{source}: {p}" for p in problems))

    h = f.health
    trust = TrustPolicy(required_stars=h.min_stars, required_monthly_downloads=h.min_monthly_downloads)
    if h.max_age_days is not None:
        trust.stale_days = h.max_age_days
        trust.slow_days = min(trust.slow_days, h.max_age_days // 2)
    rules = LicenseRules(allow=tuple(f.licenses.allow) if f.licenses.allow is not None else None,
                         deny=tuple(f.licenses.deny), internal_only=f.project.internal_only)
    return Policy(source=source, license=f.project.license, rules=rules, trust=trust,
                  settings=f.model_dump(exclude_unset=True))


def _problem(err: dict, prefix: str) -> str:
    loc = [str(x) for x in err["loc"]]
    where = f"[{prefix}{loc[0]}] {'.'.join(loc[1:])}" if len(loc) > 1 else f"[{prefix}{loc[0]}]"
    if err["type"] == "extra_forbidden":
        model = PolicyFile if len(loc) == 1 else PolicyFile.model_fields.get(loc[0])
        known = list((model if isinstance(model, type) else model.annotation).model_fields) if model else []
        close = difflib.get_close_matches(loc[-1], known, n=1)
        hint = f" Did you mean '{close[0]}'?" if close else f" Known settings: {', '.join(known)}."
        return f"{where}: unknown setting.{hint}"
    return f"{where}: {err['msg']} (got {err.get('input')!r})."
