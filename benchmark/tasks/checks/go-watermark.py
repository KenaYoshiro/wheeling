import subprocess
from pathlib import Path

from checklib import app, make_pdf, pdf_pages


def _text(page):
    # -raw keeps the letters of rotated text together
    p = subprocess.run(["pdftotext", "-raw", "-f", str(page), "-l", str(page), "o.pdf", "-"], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    return p.stdout


def _marked(page):
    return "SAMPLE" in "".join(_text(page).split())


def check_every_page():
    make_pdf("i.pdf", ["first page", "second page", "third page"])
    app("stamp", "i.pdf", "o.pdf", "--text", "SAMPLE")
    assert pdf_pages("o.pdf") == 3 and all(_marked(p) for p in (1, 2, 3)), _text(1)
    assert "second page" in _text(2)


def check_some_pages():
    make_pdf("i.pdf", ["a", "b", "c", "d"])
    app("stamp", "i.pdf", "o.pdf", "--text", "SAMPLE", "--pages", "1,3-4")
    assert [_marked(p) for p in (1, 2, 3, 4)] == [True, False, True, True]


def check_errors():
    make_pdf("i.pdf", ["a"])
    app("stamp", "i.pdf", "o.pdf", "--text", "X", "--pages", "1")
    assert app("stamp", "i.pdf", "o.pdf", "--text", "X", "--pages", "5", ok=False).returncode != 0
    Path("bad.pdf").write_text("hello")
    assert app("stamp", "bad.pdf", "o2.pdf", "--text", "X", ok=False).returncode != 0
