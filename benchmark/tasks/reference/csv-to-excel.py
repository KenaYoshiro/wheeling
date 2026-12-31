# requires: openpyxl
import csv
import re
import sys
from datetime import date
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font


def conv(x):
    if re.fullmatch(r"-?(0|[1-9]\d*)(\.\d+)?", x):
        return float(x)
    return date.fromisoformat(x) if re.fullmatch(r"\d{4}-\d\d-\d\d", x) else x


wb = Workbook()
wb.remove(wb.active)
for f in map(Path, sys.argv[3:]):
    ws = wb.create_sheet(f.stem)
    ws.freeze_panes = "A2"
    for i, row in enumerate(csv.reader(f.open(newline="", encoding="utf-8"))):
        ws.append([conv(x) if i else x for x in row])
    for c in ws[1]:
        c.font = Font(bold=True)
wb.save(sys.argv[2])
