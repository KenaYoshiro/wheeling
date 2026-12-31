# requires: pypdf[crypto]
import argparse
import sys

from pypdf import PdfReader, PdfWriter

p = argparse.ArgumentParser()
p.add_argument("cmd")
p.add_argument("files", nargs="+")
p.add_argument("--pages")
p.add_argument("--degrees", type=int)
p.add_argument("--password")
a = p.parse_args()
w = PdfWriter()
if a.cmd == "merge":
    for f in a.files[1:]:
        w.append(f)
    w.write(a.files[0])
    sys.exit()
r = PdfReader(a.files[0])
order = range(1, len(r.pages) + 1)
if a.cmd == "extract":
    order = [n for x in a.pages.split(",") for n in range(int(x.split("-")[0]), int(x.split("-")[-1]) + 1)]
    if any(not 1 <= n <= len(r.pages) for n in order):
        sys.exit("no such page")
for n in order:
    pg = w.add_page(r.pages[n - 1])
    if a.degrees:
        pg.rotate(a.degrees)
if a.password:
    w.encrypt(a.password, algorithm="AES-256")
w.write(a.files[1])
