import json
from pathlib import Path

from checklib import app, app_json, has, pdf_pages, pdf_text


def _order(i, customer, date, *lines):
    return {"id": i, "customer": customer, "date": date,
            "lines": [{"product": p, "quantity": q, "price": x} for p, q, x in lines]}


def _report(orders):
    Path("o.json").write_text(json.dumps(orders, ensure_ascii=False), encoding="utf-8")
    return app_json("report", "o.json", "o.pdf")


def check_totals():
    orders = [_order(2, "Bo", "2025-03-02", ("Pen", 3, "0.10")), _order(1, "Zoë Kim", "2025-03-01", ("Lamp", 2, "19.99")),
              _order(3, "Cy", "2025-02-01")]
    assert _report(orders) == {"orders": 3, "total": "40.28"}
    text = pdf_text("o.pdf")
    has(text, "Zoë Kim", "39.98", "0.30", "0.00", "Total: 40.28", "2025-03-02")
    assert text.index("Cy") < text.index("Zoë Kim") < text.index("Bo")


def check_many_pages():
    out = _report([_order(i, f"Customer-{i:03d}", "2025-01-01", ("P", 1, "1.00")) for i in range(1, 201)])
    text = pdf_text("o.pdf")
    missing = [i for i in range(1, 201) if f"Customer-{i:03d}" not in text]
    assert out["total"] == "200.00" and pdf_pages("o.pdf") > 1 and not missing, missing[:5]


def check_invalid_json():
    _report([_order(1, "A", "2025-01-01")])
    Path("bad.json").write_text("[{")
    assert app("report", "bad.json", "o.pdf", ok=False).returncode != 0
