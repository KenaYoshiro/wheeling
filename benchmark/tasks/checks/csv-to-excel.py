import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from checklib import app

N = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def _book():
    Path("stock.csv").write_text('code,name,price,since\n00420,"Bolt, 5""\nlong",12.5,2025-03-01\n77,Nut,-3,2024-12-31\n')
    Path("staff.csv").write_text("name\nZoë\n", encoding="utf-8")
    app("convert", "o.xlsx", "stock.csv", "staff.csv")
    return zipfile.ZipFile("o.xlsx")


def _cells(z, sheet=1):
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        shared = ["".join(t.text or "" for t in si.iter(N + "t")) for si in ET.fromstring(z.read("xl/sharedStrings.xml"))]
    out = {}
    for c in ET.fromstring(z.read(f"xl/worksheets/sheet{sheet}.xml")).iter(N + "c"):
        v, kind = c.find(N + "v"), c.get("t", "n")
        text = "".join(t.text or "" for t in c.iter(N + "t")) if kind == "inlineStr" else (v.text if v is not None else None)
        out[c.get("r")] = (kind, shared[int(text)] if kind == "s" else text, int(c.get("s", 0)))
    return out


def check_sheets():
    z = _book()
    names = [s.get("name") for s in ET.fromstring(z.read("xl/workbook.xml")).iter(N + "sheet")]
    assert names == ["stock", "staff"] and _cells(z, 2)["A2"][1] == "Zoë", names


def check_text_and_numbers():
    c = _cells(_book())
    assert c["A2"][0] != "n" and c["A2"][1] == "00420", c["A2"]
    assert c["B2"][1].replace("_x000a_", "\n").replace("\r", "") == 'Bolt, 5"\nlong', c["B2"]
    assert c["C2"][0] == "n" and float(c["C2"][1]) == 12.5 and float(c["C3"][1]) == -3 and c["A3"][0] == "n"


def check_dates():
    z = _book()
    kind, value, style = _cells(z)["D2"]
    assert kind == "n" and float(value) == 45717, (kind, value)
    styles = ET.fromstring(z.read("xl/styles.xml"))
    fmt = int(list(styles.find(N + "cellXfs"))[style].get("numFmtId"))
    custom = {int(f.get("numFmtId")): f.get("formatCode") for f in styles.iter(N + "numFmt")}
    assert 14 <= fmt <= 22 or re.search("y", custom.get(fmt, ""), re.I), (fmt, custom)


def check_header():
    z = _book()
    styles = ET.fromstring(z.read("xl/styles.xml"))
    font = int(list(styles.find(N + "cellXfs"))[_cells(z)["A1"][2]].get("fontId"))
    assert list(styles.find(N + "fonts"))[font].find(N + "b") is not None, "header isn't bold"
    pane = next(ET.fromstring(z.read("xl/worksheets/sheet1.xml")).iter(N + "pane"), None)
    assert pane is not None and pane.get("state") == "frozen" and float(pane.get("ySplit")) == 1


def check_missing_file():
    _book()
    assert app("convert", "o.xlsx", "nope.csv", ok=False).returncode != 0
