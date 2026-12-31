# requires: pdfplumber, python-docx
import sys

import pdfplumber
from docx import Document

d = Document()
with pdfplumber.open(sys.argv[2]) as pdf:
    for i, page in enumerate(pdf.pages):
        if i:
            d.add_page_break()
        for line in (page.extract_text() or "").splitlines():
            d.add_paragraph(line)
d.save(sys.argv[3])
