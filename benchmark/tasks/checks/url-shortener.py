import json
import urllib.request
from pathlib import Path

from checklib import http, read_qr, server

URL = "https://example.com/a/long/path?x=1&y=two"
FIREFOX = "Mozilla/5.0 (X11; Linux x86_64; rv:130.0) Gecko/20100101 Firefox/130.0"
EDGE = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 "
        "Safari/537.36 Edg/129.0.0.0")


def _new(base):
    status, _, body = http("POST", f"{base}/links", {"url": URL})
    assert status == 201, (status, body[:200])
    return json.loads(body)["code"]


def check_redirect_and_errors():
    with server("serve", "--db", "l.db") as base:
        code = _new(base)
        status, headers, _ = http("GET", f"{base}/{code}")
        assert status in (301, 302, 307, 308) and headers["location"] == URL, (status, headers)
        assert http("GET", f"{base}/nope-404")[0] == 404
        assert 400 <= http("POST", f"{base}/links", {"url": "javascript:alert(1)"})[0] < 500


def check_qr_code():
    with server("serve", "--db", "l.db") as base:
        status, headers, body = http("GET", f"{base}/{_new(base)}/qr.png")
        assert status == 200 and headers["content-type"].startswith("image/png"), (status, headers)
        Path("q.png").write_bytes(body)
        assert read_qr("q.png") == URL


def check_stats_survive_a_restart():
    with server("serve", "--db", "l.db") as base:
        code = _new(base)
        for agent in (FIREFOX, FIREFOX, EDGE):
            req = urllib.request.Request(f"{base}/{code}", headers={"User-Agent": agent}, method="GET")
            opener = urllib.request.build_opener(_Stay)
            try:
                opener.open(req, timeout=20)
            except urllib.error.HTTPError as e:
                assert e.code in (301, 302, 307, 308), e.code
    with server("serve", "--db", "l.db") as base:
        stats = json.loads(http("GET", f"{base}/{code}/stats")[2])
    assert stats["clicks"] == 3 and stats["browsers"] == {"Firefox": 2, "Edge": 1}, stats


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None
