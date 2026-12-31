import argparse
import fnmatch
import hashlib
import json
import os
import sys
from collections import defaultdict

p = argparse.ArgumentParser()
p.add_argument("cmd")
p.add_argument("dir")
p.add_argument("--min-size", type=int, default=1)
p.add_argument("--exclude", action="append", default=[])
a = p.parse_args()
g = defaultdict(list)
for root, _, files in os.walk(a.dir):
    for f in files:
        path = os.path.join(root, f)
        rel = os.path.relpath(path, a.dir).replace(os.sep, "/")
        if os.path.islink(path) or any(fnmatch.fnmatch(rel, e) for e in a.exclude):
            continue
        n = os.path.getsize(path)
        if n < max(1, a.min_size):
            continue
        try:
            g[n, hashlib.sha256(open(path, "rb").read()).digest()].append(rel)
        except OSError as e:
            print(e, file=sys.stderr)
r = sorted(
    ({"size": n, "files": sorted(f)} for (n, _), f in g.items() if len(f) > 1),
    key=lambda x: (-x["size"] * (len(x["files"]) - 1), x["files"]),
)
print(json.dumps({"groups": r, "wasted": sum(x["size"] * (len(x["files"]) - 1) for x in r)}))
