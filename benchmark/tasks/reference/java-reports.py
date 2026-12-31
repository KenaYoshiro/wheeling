# requires: fpdf2
import json
import sys
from decimal import Decimal

from fpdf import FPDF

o = sorted(json.load(open(sys.argv[2], encoding="utf-8")), key=lambda x: x["date"])
f = FPDF()
f.add_page()
f.set_font("Helvetica", size=11)
g = Decimal("0.00")


def line(t):
    f.cell(0, 8, t, new_x="LMARGIN", new_y="NEXT")


for x in o:
    t = sum((x2["quantity"] * Decimal(x2["price"]) for x2 in x["lines"]), Decimal("0.00"))
    g += t
    line(f"{x['id']}  {x['customer']}  {x['date']}  {t:.2f}")
line(f"Total: {g:.2f}")
f.output(sys.argv[3])
print(json.dumps({"orders": len(o), "total": f"{g:.2f}"}))
