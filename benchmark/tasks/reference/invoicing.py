# requires: fpdf2
import argparse
import json
import sqlite3
import sys
from decimal import ROUND_HALF_UP, Decimal

from fpdf import FPDF

p = argparse.ArgumentParser()
s = p.add_subparsers(dest="cmd")
for c in ("create", "list", "pay", "pdf"):
    q = s.add_parser(c)
    q.add_argument("--db")
    if c == "create":
        q.add_argument("--client")
        q.add_argument("--item", action="append")
        q.add_argument("--tax", default="0")
    if c in ("pay", "pdf"):
        q.add_argument("id", type=int)
    if c == "pdf":
        q.add_argument("out")
a = p.parse_args()
db = sqlite3.connect(a.db)
db.execute("create table if not exists i(id integer primary key, client, items, total, paid default 0)")
if a.cmd == "create":
    items = [x.rsplit(":", 2) for x in a.item]
    total = sum(Decimal(q) * Decimal(u) for _, q, u in items) * (1 + Decimal(a.tax) / 100)
    total = str(total.quantize(Decimal("0.01"), ROUND_HALF_UP))
    c = db.execute("insert into i(client, items, total) values(?,?,?)", (a.client, json.dumps(items), total))
    db.commit()
    print(json.dumps({"id": c.lastrowid, "total": total}))
elif a.cmd == "list":
    print(
        json.dumps(
            [
                {"id": i, "client": c, "total": t, "paid": bool(d)}
                for i, c, t, d in db.execute("select id,client,total,paid from i")
            ]
        )
    )
else:
    row = db.execute("select client, items, total from i where id=?", (a.id,)).fetchone()
    if not row:
        sys.exit("no such invoice")
    if a.cmd == "pay":
        db.execute("update i set paid=1 where id=?", (a.id,))
        db.commit()
    else:
        f = FPDF()
        f.add_page()
        f.set_font("Helvetica", size=12)
        for line in [row[0], *(" ".join(x) for x in json.loads(row[1])), "Total " + row[2]]:
            f.cell(0, 10, line, new_x="LMARGIN", new_y="NEXT")
        f.output(a.out)
