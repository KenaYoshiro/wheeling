import contextlib
import hashlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from checklib import app

DATA = bytes(range(256)) * 2000


@contextlib.contextmanager
def _site():
    seen = {"flaky": 0, "now": 0, "most": 0}
    lock = threading.Lock()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            with lock:
                seen["now"] += 1
                seen["most"] = max(seen["most"], seen["now"])
                flaky = self.path == "/flaky" and seen["flaky"] < 2
                seen["flaky"] += self.path == "/flaky"
            time.sleep(0.4 if self.path.startswith("/slow") else 0)
            status = 503 if flaky else 404 if self.path == "/missing" else 200
            self.send_response(status)
            body = DATA if status == 200 else b"no"
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            with lock:
                seen["now"] -= 1

    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}", seen
    s.shutdown()


def _fetch(files, **top):
    settings = {"output": '"d"', "parallel": 4, "retries": 2} | top
    text = "".join(f"{k} = {v}\n" for k, v in settings.items())
    for f in files:
        text += "\n[[file]]\n" + "".join(f'{k} = "{v}"\n' for k, v in f.items())
    Path("c.toml").write_text(text)
    p = app("fetch", "--config", "c.toml", ok=False)
    return p.returncode, json.loads(p.stdout)


def check_downloads():
    with _site() as (base, _):
        code, rows = _fetch([{"url": f"{base}/{n}", "name": n, "sha256": hashlib.sha256(DATA).hexdigest()} for n in "ab"])
    assert code == 0 and [(r["name"], r["ok"], r["bytes"], r["error"]) for r in rows] == \
        [("a", True, len(DATA), None), ("b", True, len(DATA), None)], rows
    assert Path("d/a").read_bytes() == DATA


def check_failures():
    with _site() as (base, _):
        code, rows = _fetch([{"url": f"{base}/missing", "name": "m"}, {"url": f"{base}/x", "name": "x", "sha256": "0" * 64},
                             {"url": f"{base}/y", "name": "y"}])
    assert code != 0 and [r["ok"] for r in rows] == [False, False, True] and rows[0]["error"], rows
    assert [p.name for p in Path("d").iterdir()] == ["y"]


def check_retries():
    with _site() as (base, _):
        assert _fetch([{"url": f"{base}/flaky", "name": "f"}])[0] == 0


def check_parallel():
    with _site() as (base, seen):
        _fetch([{"url": f"{base}/slow{i}", "name": str(i)} for i in range(8)], parallel=3)
    assert 2 <= seen["most"] <= 3, seen
