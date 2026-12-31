import os
from pathlib import Path

from checklib import app_json


def _tree():
    for name, data in {"a.txt": b"x" * 100, "sub/b.txt": b"x" * 100, "sub/deep/c.txt": b"x" * 100, "big1": b"y" * 5000,
                       "sub/big2": b"y" * 5000, "same-size": b"z" * 100, "e1": b"", "e2": b"", "r.log": b"q" * 300,
                       "sub/s.log": b"q" * 300, "cache/t": b"w" * 200, "cache/in/u": b"w" * 200}.items():
        path = Path("t") / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    os.symlink("a.txt", "t/link.txt")


def check_groups():
    _tree()
    out = app_json("scan", "t")
    groups = {g["size"]: g["files"] for g in out["groups"]}
    assert groups == {5000: ["big1", "sub/big2"], 300: ["r.log", "sub/s.log"], 200: ["cache/in/u", "cache/t"],
                      100: ["a.txt", "sub/b.txt", "sub/deep/c.txt"]}, out
    assert [g["size"] for g in out["groups"]][:2] == [5000, 300]        # the other two waste the same
    assert out["wasted"] == 5000 + 300 + 200 + 200, out["wasted"]


def check_filters():
    _tree()
    out = app_json("scan", "t", "--min-size", "150", "--exclude", "*.log", "--exclude", "cache/**")
    assert [g["size"] for g in out["groups"]] == [5000], out


def check_nearly_identical():
    Path("t").mkdir()
    Path("t/a").write_bytes(b"k" * 300_000 + b"1")
    Path("t/b").write_bytes(b"k" * 300_000 + b"2")
    assert app_json("scan", "t") == {"groups": [], "wasted": 0}
