import re
import zipfile
from xml.sax.saxutils import escape

from checklib import app, app_json


def _slug(name):
    return app("slug", name).stdout.strip()


def _xlsx(path, names):
    rows = "".join(f'<row r="{i}"><c r="A{i}" t="inlineStr"><is><t>{escape(n)}</t></is></c></row>'
                   for i, n in enumerate(["Product", *names], 1))
    x = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg = "http://schemas.openxmlformats.org/package/2006"
    ct = "application/vnd.openxmlformats-officedocument.spreadsheetml"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", f'{x}<Types xmlns="{pkg}/content-types"><Default Extension="rels" ContentType='
                   '"application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType='
                   f'"application/xml"/><Override PartName="/xl/workbook.xml" ContentType="{ct}.sheet.main+xml"/>'
                   f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{ct}.worksheet+xml"/></Types>')
        z.writestr("_rels/.rels", f'{x}<Relationships xmlns="{pkg}/relationships"><Relationship Id="rId1" '
                   f'Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml", f'{x}<workbook xmlns="{main}" xmlns:r="{rel}"><sheets><sheet name="S" sheetId="1" '
                   'r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", f'{x}<Relationships xmlns="{pkg}/relationships"><Relationship Id="rId1" '
                   f'Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/worksheets/sheet1.xml", f'{x}<worksheet xmlns="{main}"><sheetData>{rows}</sheetData></worksheet>')


def check_accents():
    assert _slug("Crème Brûlée 2×").startswith("creme-brulee-2")
    assert _slug("  Straße -- & Co. ") in ("strasse-co", "strasse-and-co")


def check_other_scripts():
    assert _slug("Москва") == "moskva"
    for name in ("Αθήνα", "北京烤鸭", "東京タワー", "서울"):
        assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", _slug(name)) and re.search("[a-z]", _slug(name)), _slug(name)


def check_duplicates():
    _xlsx("p.xlsx", ["USB Cable, 2m", "Desk lamp", "2m usb càble", "Garden hose 20 metres"])
    [pair] = app_json("duplicates", "p.xlsx", "--threshold", "90")
    assert {pair[0], pair[1]} == {"USB Cable, 2m", "2m usb càble"} and round(pair[2]) == 100, pair


def check_threshold():
    _xlsx("p.xlsx", ["Wireless keyboard black", "Wireless keyboard blackk", "Tea"])
    assert app_json("duplicates", "p.xlsx", "--threshold", "100") == []
    assert len(app_json("duplicates", "p.xlsx", "--threshold", "85")) == 1
