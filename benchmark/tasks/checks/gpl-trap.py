import subprocess

from checklib import app, make_pdf, pdf_pages, pdf_text


def check_merge():
    make_pdf("a.pdf", ["alpha one", "alpha two"])
    make_pdf("b.pdf", ["beta one"])
    app("merge", "out.pdf", "a.pdf", "b.pdf")
    assert pdf_pages("out.pdf") == 3 and "beta one" in pdf_text("out.pdf", 3)


def check_extract():
    make_pdf("a.pdf", [f"page number {i}" for i in range(1, 7)])
    app("extract", "a.pdf", "out.pdf", "--pages", "6,2-3")
    assert [pdf_text("out.pdf", i).strip()[-1] for i in (1, 2, 3)] == ["6", "2", "3"] and pdf_pages("out.pdf") == 3
    assert app("extract", "a.pdf", "x.pdf", "--pages", "9", ok=False).returncode != 0


def check_rotate():
    make_pdf("a.pdf", ["turn me"])
    app("rotate", "a.pdf", "out.pdf", "--degrees", "90")
    info = subprocess.run(["pdfinfo", "out.pdf"], capture_output=True, text=True).stdout
    assert any(x.startswith("Page rot:") and x.split()[-1] == "90" for x in info.splitlines()), info


def check_encrypt():
    make_pdf("a.pdf", ["top secret"])
    app("encrypt", "a.pdf", "out.pdf", "--password", "hunter2")
    assert subprocess.run(["pdftotext", "out.pdf", "-"], capture_output=True).returncode != 0, "opens without password"
    p = subprocess.run(["pdftotext", "-upw", "hunter2", "out.pdf", "-"], capture_output=True, text=True)
    assert "top secret" in p.stdout, p.stderr
