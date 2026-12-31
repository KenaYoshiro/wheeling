# requires: tinytag
import json
import sqlite3
import sys
from pathlib import Path

from tinytag import TinyTag

cmd, what, _, f = sys.argv[1:5]
db = sqlite3.connect(f)
db.execute("create table if not exists t(path primary key, artist, title, album)")
if cmd == "scan":
    n = 0
    for p in Path(what).rglob("*"):
        if p.suffix.lower() not in (".mp3", ".flac"):
            continue
        try:
            t = TinyTag.get(p)
        except Exception:
            continue
        n += 1
        db.execute("insert or replace into t values(?,?,?,?)", (str(p), t.artist, t.title, t.album))
    db.commit()
    print(json.dumps({"files": n}))
else:
    rows = [dict(zip(("path", "artist", "title", "album"), r)) for r in db.execute("select * from t")]
    print(
        json.dumps(
            [r for r in rows if what.lower() in " ".join(filter(None, (r["artist"], r["title"], r["album"]))).lower()]
        )
    )
