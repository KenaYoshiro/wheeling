# requires: pypdf, reportlab
import io
import sys

from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen.canvas import Canvas

i, o, _, text = sys.argv[2:6]
r = PdfReader(i, strict=True)
w = PdfWriter(r)
n = len(r.pages)
pages = (
    [k for x in sys.argv[7].split(",") for k in range(int(x.split("-")[0]), int(x.split("-")[-1]) + 1)]
    if len(sys.argv) > 6
    else range(1, n + 1)
)
for k in pages:
    if not 1 <= k <= n:
        sys.exit("no such page")
    p = w.pages[k - 1]
    b = io.BytesIO()
    W, H = float(p.mediabox.width), float(p.mediabox.height)
    c = Canvas(b, (W, H))
    c.translate(W / 2, H / 2)
    c.rotate(45)
    c.setFont("Helvetica", 90)
    c.setFillGray(0.5, 0.5)
    c.drawCentredString(0, 0, text)
    c.save()
    p.merge_page(PdfReader(b).pages[0])
w.write(o)
