import html
import xml.etree.ElementTree as ET
from pathlib import Path

from checklib import app, has

FENCE = "```"


def _build():
    src = Path("src")
    src.mkdir()
    (src / "old.md").write_text("---\ntitle: 'Old: a post & more'\ndate: 2024-01-05\n---\n\nHello *world*.\n")
    (src / "new.md").write_text(f"---\ntitle: New post\ndate: 2025-03-01\n---\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n"
                                f"{FENCE}python\ndef f(x):\n    return 'a' + x\n{FENCE}\n")
    (src / "secret.md").write_text("---\ntitle: Secret\ndate: 2025-04-01\ndraft: true\n---\n\nnot yet\n")
    app("build", "src", "out", "--url", "https://blog.example")
    return Path("out")


def check_posts():
    out = _build()
    old = (out / "old.html").read_text()
    has(old, "<em>world</em>")
    title = old.split("</title>")[0]
    assert "Old: a post & more" in html.unescape(title) and "post & more" not in title, old[:300]
    has((out / "new.html").read_text(), "<table", "<td")


def check_highlighting():
    code = (_build() / "new.html").read_text().split("<pre", 1)[1].split("</pre>")[0]
    assert code.count("<span") >= 3, code[:300]


def check_index_newest_first_without_drafts():
    out = _build()
    index = (out / "index.html").read_text()
    has(index, "new.html", "old.html")
    assert index.index("new.html") < index.index("old.html")
    assert "Secret" not in index and "secret" not in index and not (out / "secret.html").exists()


def check_feed():
    text = (_build() / "feed.xml").read_text()
    root = ET.fromstring(text)
    items = [e for e in root.iter() if e.tag.rsplit("}")[-1] in ("item", "entry")]
    assert len(items) == 2, len(items)
    titles = {c.text for i in items for c in i if c.tag.rsplit("}")[-1] == "title"}
    assert titles == {"Old: a post & more", "New post"}, titles
    has(text, "https://blog.example/new.html")
