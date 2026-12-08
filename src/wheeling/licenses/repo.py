"""Does a package's declared licence match the LICENSE file in its repository? (task 2.4)

Registries carry licence *metadata*, written by hand and sometimes out of date. The LICENSE file
in the repository is the actual grant. When the two disagree, wheeling applies both (the stricter
reading) and says so, until someone checks which is right.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from wheeling.licenses.spdx import base, parse

_GITHUB = re.compile(r"github\.com[/:]([\w.-]+)/([\w.-]+?)(?:\.git)?(?:([/#?])(.*))?$", re.I)
_POINTERS = {"LicenseRef-see-license", "LicenseRef-file"}  # "SEE LICENSE IN …", "LICENSE.txt"


@dataclass
class RepoLicense:
    repo: str                   # "owner/name"
    spdx_id: str | None         # what GitHub detects; None = no licence file; "NOASSERTION" = unidentified
    subfolder: bool = False     # the package lives in a subfolder (monorepo); GitHub reads the root


@dataclass
class CrossCheck:
    effective: str | None       # the licence string to evaluate
    status: str                 # match | filled | mismatch | no-file | unidentified
    message: str | None = None


def github_repo(url: str | None) -> tuple[str, str, bool] | None:
    """('owner', 'name', in_subfolder) for a GitHub URL, else None."""
    m = _GITHUB.search(url or "")
    if not m:
        return None
    owner, name, sep, rest = m.groups()
    subfolder = sep == "/" and bool(re.match(r"(tree|blob)/[^/]+/.+", rest or ""))
    return owner, name, subfolder


_FORGE = re.compile(r"(?:https?://|git@|ssh://git@|^)(?:www\.)?(gitlab\.com|codeberg\.org)[/:]([^?#\s]+)", re.I)
_GITLAB_SUB = re.compile(r"(tree|blob)/[^/]+/.+")
_CODEBERG_SUB = re.compile(r"src/(branch|tag|commit)/[^/]+/.+")


@dataclass(frozen=True)
class Repo:
    """A repository on one of the forges wheeling reads: github.com, gitlab.com or codeberg.org."""

    host: str
    owner: str               # GitLab groups nest: "group/subgroup"
    name: str
    subfolder: bool = False  # the URL points into a subfolder (monorepo)

    @property
    def path(self) -> str:
        return f"{self.owner}/{self.name}"

    @property
    def key(self) -> tuple[str, str]:
        return self.host, self.path.lower()

    @property
    def url(self) -> str:
        return f"https://{self.host}/{self.path}"

    def raw(self, file: str) -> str:
        """A file on the default branch. No API limit on any of the three."""
        if self.host == "github.com":
            return f"https://raw.githubusercontent.com/{self.path}/HEAD/{file}"
        if self.host == "gitlab.com":
            return f"https://gitlab.com/{self.path}/-/raw/HEAD/{file}"
        return f"https://codeberg.org/{self.path}/raw/HEAD/{file}"   # redirects to the default branch


def forge_repo(url: str | None) -> Repo | None:
    """The repository a GitHub, GitLab or Codeberg URL points to, else None."""
    if gh := github_repo(url):
        return Repo("github.com", gh[0], gh[1], gh[2])
    m = _FORGE.search(url or "")
    if not m:
        return None
    host, path = m.group(1).lower(), m.group(2).rstrip("/")
    if host == "gitlab.com":
        path, _, rest = path.partition("/-/")
        parts = path.split("/")
        sub = bool(_GITLAB_SUB.match(rest))
    else:
        parts = path.split("/")
        parts, rest = parts[:2], "/".join(parts[2:])
        sub = bool(_CODEBERG_SUB.match(rest))
    parts[-1] = parts[-1].removesuffix(".git")
    if len(parts) < 2 or not all(parts):
        return None
    return Repo(host, "/".join(parts[:-1]), parts[-1], sub)


def _family(lic: str) -> str:
    return re.sub(r"-(only|or-later)$|\+$", "", base(lic))


def cross_check(registry_raw: str | None, repo: RepoLicense) -> CrossCheck:
    reg = parse(registry_raw)
    where = f"{repo.repo} (repository root; this package lives in a subfolder)" if repo.subfolder else repo.repo

    if repo.spdx_id is None:
        msg = (f"GitHub finds no licence file in {where}; the licence comes from the registry only. "
               "Check it before you ship.") if reg.alternatives else None
        return CrossCheck(registry_raw, "no-file", msg)
    if repo.spdx_id.upper() in ("NOASSERTION", "OTHER"):
        what = f"says the same as the registry ({reg.expression})" if reg.alternatives else "allows reuse"
        return CrossCheck(registry_raw, "unidentified",
                          f"{where} has a licence file GitHub can't identify; read it to check it {what}.")

    found = parse(repo.spdx_id).expression or repo.spdx_id
    ids = {lic for alt in reg.alternatives for lic in alt}
    if not ids or ids <= _POINTERS:
        said = "gives no licence" if not ids else "only points to a licence file"
        return CrossCheck(found, "filled",
                          f"The registry {said}; the LICENSE file in {where} is {found}, so wheeling uses that.")
    if {_family(i) for i in ids} & {_family(found)}:
        return CrossCheck(registry_raw, "match")
    return CrossCheck(f"({reg.expression}) AND ({found})", "mismatch",
                      f"Licence mismatch: the registry says {reg.expression}, but the LICENSE file in {where} "
                      f"is {found}. wheeling applies both until you check which is right.")
