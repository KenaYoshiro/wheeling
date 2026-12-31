import re
import zipfile
from pathlib import Path

from checklib import app, make_pdf


def _convert():
    make_pdf("in.pdf", ["Quarterly report", "Sales grew in March", "Outlook"])
    app("convert", "in.pdf", "out.docx")
    with zipfile.ZipFile("out.docx") as z:
        return z.read("word/document.xml").decode()


def check_text_in_order():
    text = re.sub(r"<[^>]+>", "", re.sub(r"</w:p>", "\n", _convert()))
    places = [text.find(t) for t in ("Quarterly report", "Sales grew in March", "Outlook")]
    assert -1 not in places and places == sorted(places), text[:300]


def check_page_breaks():
    xml = _convert()
    first, second = xml.index("Quarterly"), xml.index("Sales")
    assert re.search(r'w:type="page"|pageBreakBefore|<w:sectPr|lastRenderedPageBreak', xml[first:second]), "no page break"


def check_not_a_pdf():
    _convert()
    Path("bad.pdf").write_text("hello")
    assert app("convert", "bad.pdf", "bad.docx", ok=False).returncode != 0 and not Path("bad.docx").exists()
