# requires: anyascii, rapidfuzz, openpyxl
import json
import re
import sys
from itertools import combinations

from anyascii import anyascii
from openpyxl import load_workbook
from rapidfuzz import fuzz


def words(s):
    return re.findall("[a-z0-9]+", anyascii(s).lower())


if sys.argv[1] == "slug":
    print("-".join(words(sys.argv[2])))
else:
    names = [r[0] for r in load_workbook(sys.argv[2]).worksheets[0].iter_rows(min_row=2, values_only=True) if r[0]]
    pairs = [[a, b, fuzz.token_sort_ratio(" ".join(words(a)), " ".join(words(b)))] for a, b in combinations(names, 2)]
    print(json.dumps([p for p in pairs if p[2] >= float(sys.argv[4])]))
