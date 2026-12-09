"""Vendoring with notices (task 4.6): copy a `vendor` pick's source into ``third_party/<name>/``.

For each vendor pick (a GitHub, GitLab or Codeberg repository):

1. the commit its default branch (or the branch in its URL) points to is looked up, so what's
   copied is pinned;
2. that commit's archive is downloaded and read **in memory only**: regular files, no links, no
   absolute or ``..`` paths, size limits. Nothing in it is ever run;
3. the source files of the project's stack are copied byte for byte (so licence headers stay as
   they are), without tests, docs, examples or build scripts, together with the repository's
   LICENSE, COPYING and NOTICE files;
4. ``third_party/vendor.lock.json`` records the provenance: repository, commit, licence, and for
   every file its path in the repository, its SHA-256 and its licence header lines.

``check_vendored`` is the header check: every vendored file is either unchanged, or still carries
the licence header lines it came with, and every package keeps a licence file.
"""

from __future__ import annotations

import fnmatch
import hashlib
import io
import os
import re
import tarfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from urllib.parse import quote

import httpx
from pydantic import BaseModel, Field

from wheeling.licenses.detect import LICENSE_FILE, NOTICE_FILE
from wheeling.licenses.repo import Repo, forge_repo
from wheeling.models import BuildPlan, ComponentPlan, ReuseMode

FOLDER = "third_party"
LOCK = "vendor.lock.json"
MAX_ARCHIVE = 50 * 1024 * 1024          # bytes downloaded
MAX_FILES = 400                          # files copied per package
MAX_BYTES = 8 * 1024 * 1024              # bytes copied per package
HEADER_LINES = 30                        # where a licence header is looked for

EXTENSIONS = {
    "python": (".py", ".pyi"),
    "typescript": (".ts", ".tsx", ".mts", ".cts", ".js", ".mjs", ".cjs", ".jsx"),
    "javascript": (".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx"),
    "go": (".go",),
    "rust": (".rs",),
    "java": (".java",),
    "kotlin": (".kt", ".kts"),
    "c": (".c", ".h"),
    "cpp": (".cpp", ".cc", ".cxx", ".hpp", ".hh", ".h"),
}
SKIP_DIRS = {"test", "tests", "testing", "__tests__", "spec", "specs", "doc", "docs", "example", "examples",
             "sample", "samples", "bench", "benches", "benchmark", "benchmarks", "script", "scripts", "fixtures",
             "testdata", "tools", "ci", "hack", "node_modules", "vendor", "third_party", "build", "dist", "target",
             "site-packages"}
SKIP_FILES = re.compile(r"^(setup\.py|conftest\.py|noxfile\.py|tasks\.py|fabfile\.py|test_.*|.*_test\.\w+|"
                        r".*\.(test|spec)\.\w+|.*\.(config|conf)\.[mc]?[jt]s)$", re.I)
_HEADER = re.compile(r"\bcopyright\b|spdx-license-identifier|\(c\)|©|licen[cs]ed under|licen[cs]e:", re.I)
_REF = {
    "github.com": re.compile(r"/(?:tree|blob)/([^/]+)(?:/(.+))?$"),
    "gitlab.com": re.compile(r"/-/(?:tree|blob)/([^/]+)(?:/(.+))?$"),
    "codeberg.org": re.compile(r"/src/(?:branch|tag|commit)/([^/]+)(?:/(.+))?$"),
}


class VendorError(Exception):
    """A pick couldn't be vendored: the message says why."""


class VendoredFile(BaseModel):
    source: str = Field(description="Path in the repository")
    path: str = Field(description="Path in the project, under third_party/<name>/")
    sha256: str
    header: list[str] = Field(default_factory=list, description="Licence header lines it came with")


class VendoredPackage(BaseModel):
    component: str
    name: str
    url: str
    repository: str = Field(description="host/owner/name")
    subfolder: str | None = None
    commit: str
    license: str | None
    vendored_at: str
    folder: str
    files: list[VendoredFile]
    licence_files: list[str] = Field(default_factory=list)


class VendorLock(BaseModel):
    version: int = 1
    packages: list[VendoredPackage] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# Choosing files (pure)
# --------------------------------------------------------------------------- #
def ref_and_subfolder(url: str, host: str) -> tuple[str | None, str | None]:
    """The branch (or tag, or commit) and the folder a repository URL points into, if any."""
    m = _REF[host].search(url.split("?")[0].split("#")[0].rstrip("/"))
    return (m.group(1), m.group(2)) if m else (None, None)


def header_lines(text: str) -> list[str]:
    """The licence header: copyright, SPDX and licence lines near the top of a file."""
    lines = text.splitlines()[:HEADER_LINES]
    return [ln.strip() for ln in lines if _HEADER.search(ln) and len(ln.strip()) <= 300]


def select(paths: list[str], stack: str, subfolder: str | None = None,
           include: list[str] | None = None) -> tuple[list[str], list[str]]:
    """(source files, licence files) worth copying, out of a repository's file paths.

    ``include`` globs (matched against the path in the repository) replace the default choice of
    source files. Licence files come from the repository root and the subfolder."""
    exts = EXTENSIONS.get(stack.lower(), ())
    prefix = f"{subfolder.strip('/')}/" if subfolder else ""
    licences = [p for p in paths if "/" not in p or (prefix and p.startswith(prefix) and "/" not in p[len(prefix):])]
    licences = sorted({p for p in licences if LICENSE_FILE.match(PurePosixPath(p).name)
                       or NOTICE_FILE.match(PurePosixPath(p).name)})
    sources = []
    for p in paths:
        if p in licences or not p.startswith(prefix):
            continue
        if include:
            if any(fnmatch.fnmatch(p, g) for g in include):
                sources.append(p)
            continue
        parts = PurePosixPath(p[len(prefix):]).parts
        if any(d.startswith(".") or d.lower() in SKIP_DIRS for d in parts[:-1]):
            continue
        name = parts[-1]
        if name.startswith(".") or SKIP_FILES.match(name) or not name.lower().endswith(exts):
            continue
        sources.append(p)
    return sorted(sources), licences


class Archive:
    """A repository archive (.tar.gz) held in memory: its regular files, by path without the
    archive's top folder. Links, devices, absolute paths and ``..`` are left out (the archive is
    untrusted), and content is read only for the files chosen."""

    def __init__(self, data: bytes):
        try:
            self._tar = tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")  # noqa: SIM115 - kept for reads
            members = self._tar.getmembers()
        except (tarfile.TarError, OSError, EOFError) as e:
            raise VendorError(f"The repository archive couldn't be read ({e}).") from None
        self.files: dict[str, tarfile.TarInfo] = {}
        for m in members:
            if not m.isreg():
                continue                                      # links, folders, devices
            parts = PurePosixPath(m.name).parts
            if len(parts) < 2 or m.name.startswith("/") or ".." in parts:
                continue
            self.files["/".join(parts[1:])] = m               # drop "<repo>-<commit>/"

    def read(self, path: str) -> bytes:
        f = self._tar.extractfile(self.files[path])
        return f.read() if f else b""


# --------------------------------------------------------------------------- #
# Forges
# --------------------------------------------------------------------------- #
class Forge:
    """Commit lookup and archive download on github.com, gitlab.com and codeberg.org."""

    def __init__(self, client: httpx.AsyncClient, github_token: str | None = None, gitlab_token: str | None = None):
        self.client = client
        self.github_token = github_token if github_token is not None else (
            os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN"))
        self.gitlab_token = gitlab_token if gitlab_token is not None else os.getenv("GITLAB_TOKEN")

    def _headers(self, repo: Repo) -> dict[str, str]:
        if repo.host == "github.com" and self.github_token:
            return {"Authorization": f"Bearer {self.github_token}"}
        if repo.host == "gitlab.com" and self.gitlab_token:
            return {"PRIVATE-TOKEN": self.gitlab_token}
        return {}

    def _api(self, repo: Repo) -> str:
        if repo.host == "github.com":
            return f"https://api.github.com/repos/{repo.path}"
        if repo.host == "gitlab.com":
            return f"https://gitlab.com/api/v4/projects/{quote(repo.path, safe='')}"
        return f"https://codeberg.org/api/v1/repos/{repo.path}"

    async def _json(self, url: str, repo: Repo) -> dict:
        try:
            r = await self.client.get(url, headers=self._headers(repo))
        except httpx.HTTPError as e:
            raise VendorError(f"Couldn't reach {repo.host} ({type(e).__name__}).") from None
        if r.status_code == 404:
            raise VendorError(f"{repo.url} or its branch wasn't found.")
        if r.status_code != 200:
            raise VendorError(f"{repo.host} answered HTTP {r.status_code} for {repo.url}.")
        try:
            data = r.json()
        except ValueError:
            raise VendorError(f"{repo.host} didn't answer with JSON.") from None
        return data if isinstance(data, dict) else {}

    async def commit(self, repo: Repo, ref: str | None = None) -> str:
        """The commit ``ref`` (default: the default branch) points to."""
        api = self._api(repo)
        if re.fullmatch(r"[0-9a-f]{40}", ref or ""):
            return ref  # type: ignore[return-value]
        if ref is None:
            ref = (await self._json(api, repo)).get("default_branch")
            if not ref:
                raise VendorError(f"{repo.url} has no default branch (an empty repository?).")
        if repo.host == "github.com":
            data = await self._json(f"{api}/commits/{quote(ref, safe='')}", repo)
            sha = data.get("sha")
        else:
            data = await self._json(f"{api}/repository/branches/{quote(ref, safe='')}" if repo.host == "gitlab.com"
                                    else f"{api}/branches/{quote(ref, safe='')}", repo)
            sha = (data.get("commit") or {}).get("id")
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise VendorError(f"Couldn't find the commit of {ref} in {repo.url}.")
        return sha

    def archive_url(self, repo: Repo, sha: str) -> str:
        if repo.host == "github.com":
            return f"https://api.github.com/repos/{repo.path}/tarball/{sha}"
        if repo.host == "gitlab.com":
            return f"{self._api(repo)}/repository/archive.tar.gz?sha={sha}"
        return f"{self._api(repo)}/archive/{sha}.tar.gz"

    async def archive(self, repo: Repo, sha: str) -> bytes:
        url = self.archive_url(repo, sha)
        chunks, size = [], 0
        try:
            async with self.client.stream("GET", url, headers=self._headers(repo), follow_redirects=True) as r:
                if r.status_code != 200:
                    raise VendorError(f"Downloading {repo.url} at {sha[:12]} failed (HTTP {r.status_code}).")
                async for chunk in r.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_ARCHIVE:
                        raise VendorError(f"{repo.url} is larger than {MAX_ARCHIVE // 2**20} MB; vendor only the "
                                          "files you need with --include.")
                    chunks.append(chunk)
        except httpx.HTTPError as e:
            raise VendorError(f"Couldn't download {repo.url} ({type(e).__name__}).") from None
        return b"".join(chunks)


# --------------------------------------------------------------------------- #
# Vendoring
# --------------------------------------------------------------------------- #
def vendor_picks(plan: BuildPlan, only: list[str] | None = None) -> list[ComponentPlan]:
    return [cp for cp in plan.components if cp.pick and cp.pick.reuse_mode == ReuseMode.VENDOR
            and (not only or cp.component.id in only)]


def folder_name(repo: Repo, taken: dict[str, str]) -> str:
    """third_party/<name>: the repository name, or owner-name when another repository has it."""
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", repo.name).strip("-.") or "package"
    key = f"{repo.host}/{repo.path}"
    if taken.get(name, key) != key:
        name = re.sub(r"[^A-Za-z0-9._-]+", "-", f"{repo.owner}-{repo.name}").strip("-.")
    return name


def load_lock(root: Path) -> VendorLock:
    path = root / FOLDER / LOCK
    if not path.exists():
        return VendorLock()
    return VendorLock.model_validate_json(path.read_text())


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


async def vendor_component(cp: ComponentPlan, stack: str, root: Path, forge: Forge, lock: VendorLock,
                           include: list[str] | None = None, force: bool = False) -> VendoredPackage:
    """Copy one vendor pick into ``root/third_party/<name>/`` and record it in ``lock``."""
    assert cp.pick is not None
    c = cp.pick.candidate
    repo = forge_repo(c.url) or forge_repo(c.repository)
    if repo is None:
        raise VendorError(f"{c.name}: only GitHub, GitLab and Codeberg repositories can be vendored ({c.url}).")
    ref, subfolder = ref_and_subfolder(c.url, repo.host)
    key = f"{repo.host}/{repo.path}"
    previous = next((p for p in lock.packages if p.repository == key), None)
    taken = {p.folder.split("/")[-1]: p.repository for p in lock.packages}
    name = previous.folder.split("/")[-1] if previous else folder_name(repo, taken)
    dest = root / FOLDER / name
    if previous and not force:
        changed = [f.path for f in previous.files
                   if not (root / f.path).exists() or _sha((root / f.path).read_bytes()) != f.sha256]
        if changed:
            raise VendorError(f"{c.name}: {len(changed)} vendored file(s) were changed (e.g. {changed[0]}); pass "
                              "--force to replace them.")
    elif dest.exists() and any(dest.iterdir()) and not force:
        raise VendorError(f"{c.name}: {dest} already exists and isn't in {LOCK}; pass --force to replace it.")

    sha = await forge.commit(repo, ref)
    archive = Archive(await forge.archive(repo, sha))
    sources, licences = select(list(archive.files), stack, subfolder, include)
    if not licences:
        raise VendorError(f"{c.name}: {repo.url} has no LICENSE, COPYING or NOTICE file at {sha[:12]}; "
                          "it can't be vendored with its notices.")
    if not sources:
        hint = " Check the --include patterns." if include else " Choose files with --include."
        where = f"{repo.url}/{subfolder}" if subfolder else repo.url
        raise VendorError(f"{c.name}: no {stack} source files found in {where}.{hint}")
    if len(sources) > MAX_FILES:
        raise VendorError(f"{c.name}: {len(sources)} files is more than {MAX_FILES}; vendor only what you need "
                          "with --include.")
    total = sum(archive.files[p].size for p in sources)
    if total > MAX_BYTES:
        raise VendorError(f"{c.name}: {total // 1024} KB of source is more than {MAX_BYTES // 2**20} MB; vendor "
                          "only what you need with --include.")

    if previous:
        for f in previous.files + [VendoredFile(source="", path=p, sha256="") for p in previous.licence_files]:
            (root / f.path).unlink(missing_ok=True)
    prefix = f"{subfolder.strip('/')}/" if subfolder else ""
    files, licence_paths = [], []
    for p in sources:
        data = archive.read(p)
        rel = f"{FOLDER}/{name}/{p[len(prefix):]}"
        out = root / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        files.append(VendoredFile(source=p, path=rel, sha256=_sha(data),
                                  header=header_lines(data.decode("utf-8", "replace"))))
    for p in licences:
        rel = f"{FOLDER}/{name}/{PurePosixPath(p).name}"
        if rel in licence_paths:
            rel = f"{FOLDER}/{name}/{p.replace('/', '_')}"
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(archive.read(p))
        licence_paths.append(rel)

    entry = VendoredPackage(component=cp.component.id, name=c.name, url=c.url, repository=key, subfolder=subfolder,
                            commit=sha, license=cp.pick.license.expression,
                            vendored_at=datetime.now(UTC).replace(microsecond=0).isoformat(),
                            folder=f"{FOLDER}/{name}", files=files, licence_files=licence_paths)
    lock.packages = [p for p in lock.packages if p.repository != key] + [entry]
    return entry


def save_lock(root: Path, lock: VendorLock) -> Path:
    path = root / FOLDER / LOCK
    path.parent.mkdir(parents=True, exist_ok=True)
    lock.packages.sort(key=lambda p: p.folder)
    path.write_text(lock.model_dump_json(indent=2) + "\n")
    return path


def check_vendored(root: Path) -> list[str]:
    """Problems with the vendored files under ``root``: empty means every file is unchanged or keeps
    its licence header, and every package keeps a licence file."""
    lock = load_lock(root)
    problems = []
    for p in lock.packages:
        if not any((root / f).exists() for f in p.licence_files):
            problems.append(f"{p.folder}: its LICENSE/NOTICE file is missing.")
        for f in p.files:
            path = root / f.path
            if not path.exists():
                problems.append(f"{f.path}: missing (remove it from {LOCK} if it's no longer used).")
                continue
            data = path.read_bytes()
            if _sha(data) == f.sha256:
                continue
            top = data.decode("utf-8", "replace").splitlines()[:HEADER_LINES + 10]
            lost = [h for h in f.header if not any(h in ln for ln in top)]
            if lost:
                problems.append(f"{f.path}: changed and lost its licence header ({lost[0]!r}).")
    return problems
