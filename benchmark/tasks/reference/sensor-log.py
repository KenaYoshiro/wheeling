import json
import struct
import sys
from datetime import UTC, datetime
from functools import reduce

b = open(sys.argv[2], "rb").read()
i = skipped = 0
rows = []
while i < len(b):
    f = b[i : i + 11]
    if len(f) == 11 and f[:2] == b"ZK" and f[3] in (1, 2) and reduce(lambda x, y: x ^ y, f[2:10]) == f[10]:
        s, k, t, v = struct.unpack(">BBIh", f[2:10])
        i += 11
        rows.append(
            {
                "sensor": s,
                "kind": ("temperature", "humidity")[k - 1],
                "time": datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "value": v / (100 if k == 1 else 10),
            }
        )
    else:
        i += 1
        skipped += 1
if sys.argv[1] == "decode":
    print("\n".join(map(json.dumps, rows)))
else:
    g = {}
    for r in rows:
        g.setdefault(str(r["sensor"]), {}).setdefault(r["kind"], []).append(r["value"])
    print(
        json.dumps(
            {
                "frames": len(rows),
                "skipped_bytes": skipped,
                "sensors": {
                    s: {k: {"min": min(v), "max": max(v), "mean": round(sum(v) / len(v), 2)} for k, v in ks.items()}
                    for s, ks in g.items()
                },
            }
        )
    )
