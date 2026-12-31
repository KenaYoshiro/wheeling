import csv
import html
import sys
from collections import Counter

prod, month = Counter(), Counter()
for r in csv.DictReader(open(sys.argv[2], newline="")):
    prod[r["product"]] += float(r["amount"])
    month[r["date"][:7]] += float(r["amount"])
t = html.escape(sys.argv[5])
m = max(month.values())
bars = "".join(
    f'<rect x="{i * 40}" y="{100 - v / m * 100}" width="30" height="{v / m * 100}"/>'
    for i, (_, v) in enumerate(sorted(month.items()))
)
rows = "".join(f"<tr><td>{html.escape(p)}</td><td>{v:,.2f}</td></tr>" for p, v in prod.most_common())
open(sys.argv[3], "w").write(f"<title>{t}</title><h1>{t}</h1><svg>{bars}</svg><table>{rows}</table>")
