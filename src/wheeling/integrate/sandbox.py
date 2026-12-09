"""Containers to run untrusted code in (task 4.2, ADR 002).

Nothing a pick brings (its code, install scripts, generated tests) runs on the host. Every
command runs in a fresh, hardened container that sees one folder of the host (the sandbox's
``workdir``, mounted at /work) and nothing else:

- no host environment variables (only the fixed ones below), no home folder, no Docker socket;
- networking only when asked for (installing); ``--network none`` otherwise;
- non-root user, all capabilities dropped, no privilege escalation, read-only root filesystem
  with a small /tmp, and limits on memory, CPUs and processes;
- a ``wheeling=1`` label, so leftovers can always be found (``docker ps -a --filter label=wheeling``).

Docker by default; ``WHEELING_CONTAINER=podman`` uses Podman (same commands).
"""

from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

LABEL = "wheeling=1"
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


@dataclass
class DockerSandbox:
    runtime: str = field(default_factory=lambda: os.getenv("WHEELING_CONTAINER") or "docker")
    limits: Limits = field(default_factory=Limits)
    workdir: Path = field(default_factory=lambda: Path(tempfile.mkdtemp(prefix="wheeling-")))

    @staticmethod
    async def check(runtime: str | None = None) -> str:
        """The runtime to use; raises SandboxUnavailable when it isn't installed or not running."""
        runtime = runtime or os.getenv("WHEELING_CONTAINER") or "docker"
        if shutil.which(runtime) is None:
            raise SandboxUnavailable(
                f"wheeling runs picks only inside a container, and '{runtime}' isn't installed. Install Docker "
                "(https://docs.docker.com/get-docker/; on macOS also: brew install colima docker && colima start) "
                "or Podman (then set WHEELING_CONTAINER=podman).")
        code, output = await _exec([runtime, "info", "--format", "{{.ServerVersion}}"], 30)
        if code != 0:
            raise SandboxUnavailable(f"'{runtime}' is installed but not running (start Docker Desktop, colima or "
                                     f"the Podman machine): {output.strip()[-300:]}")
        return runtime

    def command(self, image: str, command: list[str], *, network: bool, name: str) -> list[str]:
        """The full `docker run` command line: every isolation flag in one place."""
        lim = self.limits
        user = [f"--user={os.getuid()}:{os.getgid()}"] if hasattr(os, "getuid") else []
        env = [f"--env={k}={v}" for k, v in ENV.items()]
        return [self.runtime, "run", "--rm", f"--name={name}", f"--label={LABEL}", "--pull=never",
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
            raise SandboxUnavailable(f"Couldn't pull {image}: {output.strip()[-300:]}")

    async def run(self, image: str, command: list[str], *, network: bool, timeout: float) -> RunResult:
        name = f"wheeling-{uuid.uuid4().hex[:12]}"
        start = time.monotonic()
        code, output = await _exec(self.command(image, command, network=network, name=name), timeout,
                                   on_timeout=[self.runtime, "kill", name])
        return RunResult(code, output, round(time.monotonic() - start, 2))

    def close(self) -> None:
        shutil.rmtree(self.workdir, ignore_errors=True)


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
    except TimeoutError:
        if on_timeout:
            await _exec(on_timeout, 30)
        if proc.returncode is None:
            proc.kill()
        out, _ = await proc.communicate()
        return None, out.decode(errors="replace")[-TAIL:]
