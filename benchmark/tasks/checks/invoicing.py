from checklib import app, app_json, has, pdf_text


def _create():
    return app_json("create", "--db", "d.db", "--client", "José Müller", "--item", "Design work:2:50.25",
                    "--item", "Hosting:1:19.99", "--tax", "19")


def check_totals():
    assert _create() == {"id": 1, "total": "143.38"}         # 120.49 * 1.19 = 143.3831
    assert app_json("create", "--db", "d.db", "--client", "B", "--item", "X:3:0.35", "--tax", "10") \
        == {"id": 2, "total": "1.16"}                          # 1.155 rounds half up; floats give 1.15


def check_list_and_pay():
    _create()
    app("pay", "--db", "d.db", 1)
    [row] = app_json("list", "--db", "d.db")
    assert row["paid"] is True and row["client"] == "José Müller" and row["total"] == "143.38", row


def check_unknown_invoice_is_an_error():
    _create()
    assert app("pay", "--db", "d.db", 99, ok=False).returncode != 0


def check_pdf():
    _create()
    app("pdf", "--db", "d.db", 1, "out.pdf")
    has(pdf_text("out.pdf"), "José Müller", "Design work", "Hosting", "143.38")
