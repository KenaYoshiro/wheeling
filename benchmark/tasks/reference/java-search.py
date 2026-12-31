import json
import sqlite3
import sys
from pathlib import Path

i = Path(sys.argv[4])
i.mkdir(exist_ok=True)
f = i / "x.db"
if sys.argv[1] == "index":
    f.unlink(missing_ok=True)
    db = sqlite3.connect(f)
    db.execute("create virtual table d using fts5(path unindexed, t, tokenize='porter unicode61')")
    fs = list(Path(sys.argv[2]).rglob("*.txt"))
    db.executemany("insert into d values(?,?)", [(p.relative_to(sys.argv[2]).as_posix(), p.read_text()) for p in fs])
    db.commit()
    print(json.dumps({"documents": len(fs)}))
else:
    import shlex

    ws = shlex.split(sys.argv[2])
    quote = lambda w: '"' + w.replace('"', "") + '"'
    pos = " OR ".join(quote(w) for w in ws if not w.startswith("-"))
    neg = [quote(w[1:]) for w in ws if w.startswith("-")]
    q = f"({pos})" + "".join(f" NOT {n}" for n in neg)
    n = int(sys.argv[6]) if len(sys.argv) > 5 else 10
    print(
        json.dumps(
            [
                {"path": p, "score": -s}
                for p, s in sqlite3.connect(f).execute(
                    "select path, bm25(d) from d where d match ? order by bm25(d) limit ?", (q, n)
                )
            ]
        )
    )
