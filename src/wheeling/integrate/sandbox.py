"""Containers to run untrusted code in (task 4.2, ADR 002).

Nothing a pick brings (its code, install scripts, generated tests) runs on the host. Every
command runs in a fresh, hardened container that sees one folder of the host (the sandbox's
``workdir``, mounted at /work) and nothing else:

- no host environment variables (only the fixed ones below), no home folder, no Docker socket;
- networking only when asked for (installing); ``--network none`` otherwise;
- non-root user, all capabilities dropped, no privilege escalation, read-only root filesystem
  with a small /tmp, and limits on memory, CPUs and processes;
- a ``wheeling=1`` label, so leftovers can always be found (``docker ps -a --filter label=wheeling``),
  plus labels naming the sandbox, the host and the process that started it.

Cleanup (task 4.8): a timeout or a cancellation (Ctrl-C, an agent cancelling a tool call) kills the
running container; ``close`` removes the sandbox's containers and folder. What a run that died
leaves behind (its process is gone) is removed by ``cleanup_stale``, which every integration run
calls first, and by ``wheeling cleanup``.

Docker by default; ``WHEELING_CONTAINER=podman`` uses Podman (same commands).
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import socket
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Protocol

LABEL = "wheeling=1"
OWNER_FILE = ".wheeling-owner"  # in the sandbox folder: "<host> <pid>"
STALE_FOLDER_SECONDS = 24 * 3600  # a sandbox folder with no owner file this old is a leftover
TAIL = 20_000                 # characters of output kept from one command
PULL_SECONDS = 600            # first pull of a base image, not counted against the install limit
ENV = {                       # the only environment a container gets
    "HOME": "/tmp",
    "UV_CACHE_DIR": "/work/.cache/uv",
    "UV_PYTHON_DOWNLOADS": "never",
    "UV_NO_PROGRESS": "1",
    "npm_config_cache": "/work/.cache/npm",
    "npm_config_update_notifier": "false",
    "PIP_DISABLE_PIP_VERSION_CHECK": "1",
    "PYTHONDONTWRITEBYTECODE": "1",
    "NO_COLOR": "1",
}


# Where Docker Desktop, Homebrew and Podman put their commands. A shell may not have them on its
# PATH, and an MCP server started by a desktop app usually doesn't.
RUNTIME_FOLDERS = ("~/.docker/bin", "/usr/local/bin", "/opt/homebrew/bin", "/opt/podman/bin",
                   "/Applications/Docker.app/Contents/Resources/bin")


class SandboxUnavailable(Exception):
    """No container runtime to run picks in. The message says how to get one."""


@dataclass
class Limits:
    install_seconds: float = 300.0   # the whole install phase
    import_seconds: float = 30.0     # one import check
    call_seconds: float = 30.0       # one smoke (call) test
    run_seconds: float = 900.0       # a whole integration run: no new fallback round after this
    fallbacks: int = 3               # alternatives tried per component after its pick fails
    memory: str = "2g"
    cpus: float = 2.0
    pids: int = 256
    tmp_size: str = "512m"

    @classmethod
    def from_settings(cls, settings: dict | None) -> Limits:
        """Limits from the policy file's [integration] table (already checked by wheeling.policy)."""
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in (settings or {}).items() if k in names})


@dataclass
class RunResult:
    exit_code: int | None            # None: killed after the timeout
    output: str
    seconds: float

    @property
    def ok(self) -> bool:
        return self.exit_code == 0

    @property
    def timed_out(self) -> bool:
        return self.exit_code is None


class Sandbox(Protocol):
    """Runs commands in isolation. ``workdir`` is the host folder the commands see as /work."""

    workdir: Path
    limits: Limits

    async def run(self, image: str, command: list[str], *, network: bool, timeout: float) -> RunResult: ...

    def close(self) -> None: ...


def _owner() -> str:
    return f"{socket.gethostname()} {os.getpid()}"


def _find_runtime(runtime: str) -> bool:
    """Is the runtime installed? One found outside the PATH has its folder added at the end of this
    process's PATH: Docker also has to find its credential helper there to download images."""
    if shutil.which(runtime):
        return True
    for folder in map(os.path.expanduser, RUNTIME_FOLDERS):
        if shutil.which(runtime, path=folder):
            os.environ["PATH"] = os.pathsep.join(filter(None, [os.environ.get("PATH"), folder]))
            return True
    return False


def _new_workdir() -> Path:
    path = Path(tempfile.mkdtemp(prefix="wheeling-"))
    (path / OWNER_FILE).write_text(_owner())
    return path


@dataclass
class DockerSandbox:
    runtime: str = field(default_factory=lambda: os.getenv("WHEELING_CONTAINER") or "docker")
    limits: Limits = field(default_factory=Limits)
    workdir: Path = field(default_factory=_new_workdir)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    @property
    def labels(self) -> list[str]:
        return [LABEL, f"wheeling.sandbox={self.id}", f"wheeling.host={socket.gethostname()}",
                f"wheeling.pid={os.getpid()}"]

    @staticmethod
    async def check(runtime: str | None = None) -> str:
        """The runtime to use; raises SandboxUnavailable when it isn't installed or not running."""
        runtime = runtime or os.getenv("WHEELING_CONTAINER") or "docker"
        if not _find_runtime(runtime):
            raise SandboxUnavailable(
                f"wheeling runs picks only inside a container, and '{runtime}' isn't installed. Install Docker "
                "(https://docs.docker.com/get-docker/; on macOS also: brew install colima docker && colima start) "
                "or Podman (then set WHEELING_CONTAINER=podman).")
        code, output = await _exec([runtime, "info", "--format", "{{.ServerVersion}}"], 30)
        if code != 0 and "permission denied" in output.lower():
            raise SandboxUnavailable(
                f"'{runtime}' is running but this user may not use it (permission denied on its socket). Add "
                "yourself to the docker group (sudo usermod -aG docker $USER, then log in again), or use rootless "
                "Docker or Podman (WHEELING_CONTAINER=podman).")
        if code != 0:
            raise SandboxUnavailable(f"'{runtime}' is installed but not running (start Docker Desktop, colima or "
                                     f"the Podman machine): {output.strip()[-300:]}")
        return runtime

    def command(self, image: str, command: list[str], *, network: bool, name: str) -> list[str]:
        """The full `docker run` command line: every isolation flag in one place."""
        lim = self.limits
        user = [f"--user={os.getuid()}:{os.getgid()}"] if hasattr(os, "getuid") else []
        if Path(self.runtime).name.startswith("podman"):
            user.append("--userns=keep-id")      # rootless Podman: files in /work stay the user's
        env = [f"--env={k}={v}" for k, v in ENV.items()]
        labels = [f"--label={lb}" for lb in self.labels]
        return [self.runtime, "run", "--rm", f"--name={name}", *labels, "--pull=never",
                f"--network={'bridge' if network else 'none'}", *user,
                "--read-only", f"--tmpfs=/tmp:rw,exec,size={lim.tmp_size}",
                "--cap-drop=ALL", "--security-opt=no-new-privileges",
                f"--memory={lim.memory}", f"--cpus={lim.cpus:g}", f"--pids-limit={lim.pids}",
                f"--volume={self.workdir.resolve()}:/work", "--workdir=/work",
                *env, image, *command]

    async def ensure_image(self, image: str) -> None:
        """Pull the image unless it's already here (not counted against the install limit)."""
        code, _ = await _exec([self.runtime, "image", "inspect", image], 30)
        if code == 0:
            return
        code, output = await _exec([self.runtime, "pull", image], PULL_SECONDS)
        if code != 0:
            raise SandboxUnavailable(f"Couldn't download the base image {image} (offline, or the registry is "
                                     f"down?): {output.strip()[-300:]}")

    async def run(self, image: str, command: list[str], *, network: bool, timeout: float) -> RunResult:
        name = f"wheeling-{uuid.uuid4().hex[:12]}"
        start = time.monotonic()
        code, output = await _exec(self.command(image, command, network=network, name=name), timeout,
                                   on_timeout=[self.runtime, "rm", "-f", name])
        return RunResult(code, output, round(time.monotonic() - start, 2))

    def close(self) -> None:
        """Remove the sandbox's containers (normally gone already: they run with --rm) and folder."""
        _remove_containers(self.runtime, [f"label=wheeling.sandbox={self.id}"])
        shutil.rmtree(self.workdir, ignore_errors=True)


def _remove_containers(runtime: str, filters: list[str] | None = None, ids: list[str] | None = None) -> int:
    """Force-remove containers by label filter or id; the number removed. Never raises."""
    try:
        if ids is None:
            args = [runtime, "ps", "-aq", *(f"--filter={f}" for f in filters or [])]
            ids = subprocess.run(args, capture_output=True, text=True, timeout=30).stdout.split()
        if ids:
            subprocess.run([runtime, "rm", "-f", *ids], capture_output=True, timeout=60)
        return len(ids)
    except (OSError, subprocess.SubprocessError):
        return 0


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (PermissionError, OSError):
        return True           # exists, owned by someone else (or can't tell: keep it)
    return True


def _stale(host: str | None, pid: str | None) -> bool:
    """Left by a run on this host whose process is gone."""
    if host != socket.gethostname():
        return False
    try:
        return pid is not None and pid.isdigit() and int(pid) != os.getpid() and not _alive(int(pid))
    except ValueError:
        return False


@dataclass
class Cleanup:
    containers: int = 0
    folders: int = 0

    def __bool__(self) -> bool:
        return bool(self.containers or self.folders)


def cleanup_stale(runtime: str | None = None, everything: bool = False) -> Cleanup:
    """Remove the containers and sandbox folders that runs which died left behind (``everything``:
    every wheeling container and sandbox folder, running or not)."""
    runtime = runtime or os.getenv("WHEELING_CONTAINER") or "docker"
    done = Cleanup()
    if _find_runtime(runtime):
        fmt = '{{.ID}} {{.Label "wheeling.host"}} {{.Label "wheeling.pid"}}'
        try:
            out = subprocess.run([runtime, "ps", "-a", "--filter", f"label={LABEL.split('=')[0]}", "--format", fmt],
                                 capture_output=True, text=True, timeout=30).stdout
        except (OSError, subprocess.SubprocessError):
            out = ""
        ids = []
        for line in out.splitlines():
            parts = line.split() + [None, None]   # labels may be missing (older wheeling)
            if parts[0] and (everything or _stale(parts[1], parts[2])):
                ids.append(parts[0])
        done.containers = _remove_containers(runtime, ids=ids)
    for folder in Path(tempfile.gettempdir()).glob("wheeling-*"):
        if not folder.is_dir():
            continue
        owner = folder / OWNER_FILE
        try:
            host, pid = owner.read_text().split()[:2]
            leftover = _stale(host, pid)
        except (OSError, ValueError):
            with contextlib.suppress(OSError):
                leftover = time.time() - folder.stat().st_mtime > STALE_FOLDER_SECONDS
        if everything or leftover:
            shutil.rmtree(folder, ignore_errors=True)
            done.folders += not folder.exists()
    return done


async def _exec(args: list[str], timeout: float, on_timeout: list[str] | None = None) -> tuple[int | None, str]:
    """(exit code, output tail); exit code None when it ran out of time and was killed."""
    try:
        proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.STDOUT)
    except OSError as e:
        return 127, str(e)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
        return proc.returncode, out.decode(errors="replace")[-TAIL:]
    except asyncio.CancelledError:
        # Ctrl-C or a cancelled tool call: the container mustn't outlive us.
        if on_timeout:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                subprocess.run(on_timeout, capture_output=True, timeout=30)
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
        raise
    except TimeoutError:
        if on_timeout:
            await _exec(on_timeout, 30)
        if proc.returncode is None:
            proc.kill()
        out, _ = await proc.communicate()
        return None, out.decode(errors="replace")[-TAIL:]
