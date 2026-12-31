import json
import struct
from functools import reduce
from pathlib import Path

from checklib import app, app_json


def _frame(sensor, kind, t, value):
    body = struct.pack(">BBIh", sensor, kind, t, value)
    return b"\x5a\x4b" + body + bytes([reduce(lambda a, b: a ^ b, body)])


GOOD = [_frame(7, 1, 1738324800, -1250), _frame(7, 1, 1738324860, 2175), _frame(9, 2, 1738324800, 455)]


def _lines(data):
    Path("f.zk9").write_bytes(data)
    return [json.loads(x) for x in app("decode", "f.zk9").stdout.splitlines() if x.strip()]


def check_decode():
    rows = _lines(b"".join(GOOD))
    assert rows[0] == {"sensor": 7, "kind": "temperature", "time": "2025-01-31T12:00:00Z", "value": -12.5}, rows[0]
    assert len(rows) == 3 and rows[2]["kind"] == "humidity" and rows[2]["value"] == 45.5


def check_damage():
    bad = bytearray(GOOD[1])
    bad[-1] ^= 1
    data = b"\x00\x5a" + GOOD[0] + bytes(bad) + b"\x5a\x4b" + GOOD[2] + b"\x5a\x4b\x01"
    assert [r["sensor"] for r in _lines(data)] == [7, 9]
    s = app_json("summary", "f.zk9")
    assert s["frames"] == 2 and s["skipped_bytes"] == len(data) - 22, s


def check_summary():
    Path("f.zk9").write_bytes(b"".join(GOOD))
    s = app_json("summary", "f.zk9")
    t = s["sensors"]["7"]["temperature"]
    assert s["frames"] == 3 and s["skipped_bytes"] == 0
    assert (t["min"], t["max"]) == (-12.5, 21.75) and t["mean"] in (4.62, 4.63), t     # 4.625
