# requires: httpx
import hashlib
import json
import sys
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

c = tomllib.load(open(sys.argv[3], "rb"))
out = Path(c["output"])
out.mkdir(parents=True, exist_ok=True)


def get(f):
    err = None
    for _ in range(c.get("retries", 0) + 1):
        try:
            r = httpx.get(f["url"], timeout=30)
        except httpx.TransportError as e:
            err = repr(e)
            continue
        if r.status_code >= 500:
            err = f"HTTP {r.status_code}"
            continue
        if r.status_code != 200:
            err = f"HTTP {r.status_code}"
            break
        if f.get("sha256", s := hashlib.sha256(r.content).hexdigest()) != s:
            err = "checksum"
            break
        (out / f["name"]).write_bytes(r.content)
        return {"name": f["name"], "ok": True, "bytes": len(r.content), "error": None}
    return {"name": f["name"], "ok": False, "bytes": 0, "error": err}


rows = list(ThreadPoolExecutor(c.get("parallel", 4)).map(get, c["file"]))
print(json.dumps(rows))
sys.exit(not all(r["ok"] for r in rows))
