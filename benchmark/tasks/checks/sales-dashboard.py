import html
import re
from pathlib import Path

from checklib import app, has

CSV = ('date,product,region,amount\n2025-01-03,"Lamp, small",North,1200.25\n2025-01-20,"Lamp, small",South,34.25\n'
       '2025-02-11,"12"" <b>shelf</b>",North,5000\n2025-03-01,"Chair\nblue",North,99.9\n')


def _page():
    Path("s.csv").write_text(CSV)
    app("render", "s.csv", "o.html", "--title", "Sales & more")
    return Path("o.html").read_text()


def check_title():
    page = _page()
    title = re.search(r"<title>(.*?)</title>", page, re.S)
    assert title and html.unescape(title[1]).strip() == "Sales & more" and "Sales & more" not in title[1], page[:300]


def check_chart():
    page = _page()
    assert "<svg" in page or "<canvas" in page


def check_table():
    page = _page()
    table = page[page.index("<table"):page.index("</table>")]
    has(table, "1,234.50", "5,000.00", "99.90", "Lamp, small")
    assert table.index("5,000.00") < table.index("1,234.50") < table.index("99.90")
    assert "<b>shelf" not in table and "<b>shelf</b>" in html.unescape(table)


def check_offline():
    page = _page()
    remote = re.findall(r"""<(?:script|link|img|iframe)[^>]+(?:src|href)=["']?(?:https?:)?//[^"'> ]+""", page)
    assert not remote, remote
