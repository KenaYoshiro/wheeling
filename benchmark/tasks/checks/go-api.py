import json
from pathlib import Path

from checklib import app, http, server


def _add(base, title, body="b"):
    status, _, out = http("POST", f"{base}/notes", {"title": title, "body": body})
    assert status == 201, (status, out[:200])
    return json.loads(out)["id"]


def check_create_read_update_delete():
    with server("serve", "--db", "n.db") as base:
        n = _add(base, "One", "it's; 100%")
        assert json.loads(http("GET", f"{base}/notes/{n}")[2]) == {"id": n, "title": "One", "body": "it's; 100%"}
        assert http("PUT", f"{base}/notes/{n}", {"title": "Two", "body": "x"})[0] in (200, 204)
        assert json.loads(http("GET", f"{base}/notes/{n}")[2])["title"] == "Two"
        assert http("DELETE", f"{base}/notes/{n}")[0] == 204 and http("GET", f"{base}/notes/{n}")[0] == 404
        assert json.loads(http("GET", f"{base}/notes")[2]) == []


def check_errors():
    with server("serve", "--db", "n.db") as base:
        assert http("POST", f"{base}/notes", {"title": ""})[0] == 400 and http("POST", f"{base}/notes", {})[0] == 400
        assert http("PUT", f"{base}/notes/99", {"title": "a", "body": "b"})[0] == 404
        assert http("DELETE", f"{base}/notes/99")[0] == 404


def check_search():
    with server("serve", "--db", "n.db") as base:
        for t in ("Buy milk", "Call Ana", "100% done"):
            _add(base, t)
        assert [n["title"] for n in json.loads(http("GET", f"{base}/notes?q=MILK")[2])] == ["Buy milk"]
        assert [n["title"] for n in json.loads(http("GET", f"{base}/notes?q=%25")[2])] == ["100% done"]     # not a wildcard


def check_log_and_count():
    with server("serve", "--db", "n.db") as base:
        _add(base, "A")
        http("GET", f"{base}/notes/77")
    lines = [json.loads(x) for x in Path("server.log").read_text().splitlines() if x.startswith("{")]
    assert any(x.get("method") == "GET" and x.get("path") == "/notes/77" and x.get("status") == 404 for x in lines), lines
    assert app("count", "--db", "n.db").stdout.strip() == "1"
