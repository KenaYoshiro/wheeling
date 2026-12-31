"""Runs a task's hidden checks against a finished project (benchmark/compare.py, inside a container).

    python3 checklib.py checks/<id>.py /app    # prints {"check name": null or "what went wrong"}

Checks are the ``check_*`` functions of a file, run in order, each in its own empty folder. They only
use the project's ``run.sh``, so they don't care which language or packages it's written in. Standard
library only. The coding agent never sees these files.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path
from types import ModuleType

APP = Path("/app")
TIMEOUT = 60
NAMED = True       # is the command's name the first argument? (see main)


def _call(args: tuple[object, ...]) -> list[str]:
    return [str(APP / "run.sh"), *map(str, args if NAMED else args[1:])]


def app(*args: object, ok: bool = True) -> subprocess.CompletedProcess[str]:
    """``./run.sh args`` from the check's folder. With ``ok`` a failure is a failed check."""
    p = subprocess.run(_call(args), capture_output=True, text=True, timeout=TIMEOUT)
    if ok and p.returncode != 0:
        raise AssertionError(f"run.sh {' '.join(map(str, args))} exited {p.returncode}: "
                             f"{(p.stderr or p.stdout)[-400:]}")
    return p


def app_json(*args: object):
    out = app(*args).stdout
    try:
        return json.loads(out)
    except ValueError:
        raise AssertionError(f"not JSON: {out[:300]!r}") from None


@contextlib.contextmanager
def server(*args: object):
    """``./run.sh args --port P`` running in the background; yields its address."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with open("server.log", "wb") as log:
        p = subprocess.Popen([*_call(args), "--port", str(port)], stdout=log, stderr=log,
                             start_new_session=True)
        try:
            for _ in range(TIMEOUT * 5):
                with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), 1):
                    break
                if p.poll() is not None:
                    raise AssertionError(f"the server stopped: {Path('server.log').read_text()[-400:]}")
                time.sleep(0.2)
            else:
                raise AssertionError("the server never listened on its port")
            yield f"http://127.0.0.1:{port}"
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(p.pid, signal.SIGTERM)
            with contextlib.suppress(subprocess.TimeoutExpired):
                p.wait(5)
            with contextlib.suppress(ProcessLookupError):
                os.killpg(p.pid, signal.SIGKILL)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def http(method: str, url: str, body: object = None) -> tuple[int, dict[str, str], bytes]:
    """(status, headers in lower case, body), without following redirects."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data, {"Content-Type": "application/json"} if data else {}, method=method)
    try:
        r = urllib.request.build_opener(_NoRedirect).open(req, timeout=TIMEOUT)
    except urllib.error.HTTPError as e:
        r = e
    return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()


def make_pdf(path: str, pages: list[str]) -> None:
    """A small valid PDF with one line of text per page."""
    n = len(pages)
    objs = ["<< /Type /Catalog /Pages 2 0 R >>",
            f"<< /Type /Pages /Count {n} /Kids [{' '.join(f'{4 + 2 * i} 0 R' for i in range(n))}] >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    for i, text in enumerate(pages):
        stream = f"BT /F1 18 Tf 72 700 Td ({text}) Tj ET"
        objs += [f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {5 + 2 * i} 0 R "
                 "/Resources << /Font << /F1 3 0 R >> >> >>",
                 f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream"]
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    Path(path).write_bytes(out)


def pdf_text(path: str, page: int | None = None) -> str:
    pages = ["-f", str(page), "-l", str(page)] if page else []
    p = subprocess.run(["pdftotext", "-layout", *pages, path, "-"], capture_output=True, text=True, timeout=TIMEOUT)
    assert p.returncode == 0, f"{path} isn't a readable PDF: {p.stderr[:200]}"
    return p.stdout


def pdf_pages(path: str) -> int:
    p = subprocess.run(["pdfinfo", path], capture_output=True, text=True, timeout=TIMEOUT)
    assert p.returncode == 0, f"{path} isn't a readable PDF: {p.stderr[:200]}"
    return int(next(x.split()[1] for x in p.stdout.splitlines() if x.startswith("Pages:")))


def read_qr(path: str) -> str:
    p = subprocess.run(["zbarimg", "-q", "--raw", path], capture_output=True, text=True, timeout=TIMEOUT)
    assert p.returncode == 0, f"no code found in {path}"
    return p.stdout.strip()


def has(text: str, *parts: str) -> None:
    for part in parts:
        assert part in text, f"{part!r} not in: {text[:400]!r}"


def main(checks_file: str, project: str) -> dict[str, str | None]:
    """For a program with one command, `tempo FILE.wav` can also be read as "the program is called tempo", and then
    it's run as `./run.sh FILE.wav`. If no check passes with the command's name, they're run without it."""
    global APP, NAMED
    APP = Path(project).resolve()
    sys.modules["checklib"] = sys.modules[__name__]
    spec = importlib.util.spec_from_file_location("checks", checks_file)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    NAMED = True
    results = _run(module)
    if None not in results.values():
        NAMED = False
        without = _run(module)
        if None in without.values():
            return without
    return results


def _run(module: ModuleType) -> dict[str, str | None]:
    results: dict[str, str | None] = {}
    for name, fn in vars(module).items():
        if not name.startswith("check_"):
            continue
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                fn()
                results[name.removeprefix("check_")] = None
            except Exception as e:  # noqa: BLE001  (whatever goes wrong is a failed check)
                line = traceback.extract_tb(e.__traceback__)[-1].line or ""
                results[name.removeprefix("check_")] = (f"{type(e).__name__}: {e}" if str(e) else line)[:600]
            os.chdir("/")
    return results


if __name__ == "__main__":
    print(json.dumps(main(*sys.argv[1:3])))
