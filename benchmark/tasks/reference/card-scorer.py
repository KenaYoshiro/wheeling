import json
import re
import sys
from collections import Counter


def score(h):
    cs = h.split(",")
    if len(cs) > 9 or len(set(cs)) != len(cs) or not all(re.fullmatch("[RGB][1-9]|S", c) for c in cs):
        sys.exit(f"bad hand {h!r}")
    col = [(c[0], int(c[1])) for c in cs if c != "S"]
    pts = sum(r for _, r in col)
    bonus = 0
    if "S" in cs and col:
        pts += max(r for _, r in col)
    bonus += sum({2: 5, 3: 20}.get(n, 0) for n in Counter(r for _, r in col).values())
    for c in "RGB":
        runs = "".join("x" if (c, r) in col else " " for r in range(1, 10)).split()
        bonus += sum(4 * len(x) for x in runs if len(x) >= 3)
    flush = 15 if len(col) >= 4 and len({c for c, _ in col}) == 1 else 0
    return max(0, pts + flush - 3) if not bonus else pts + bonus + flush


print(json.dumps([score(h) for h in sys.argv[2:]]))
