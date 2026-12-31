# requires: markdown-it-py, pygments, pyyaml
import html
import sys
from pathlib import Path

import yaml
from markdown_it import MarkdownIt
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name

src, out, url = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[5]
md = MarkdownIt(
    "gfm-like",
    {
        "linkify": False,
        "highlight": lambda c, l, _: (
            "<pre>" + highlight(c, get_lexer_by_name(l), HtmlFormatter(nowrap=True, noclasses=True)) + "</pre>"
            if l
            else ""
        ),
    },
)
posts = []
for f in src.glob("*.md"):
    _, head, body = f.read_text().split("---\n", 2)
    m = yaml.safe_load(head)
    if not m.get("draft"):
        posts.append((str(m["date"]), html.escape(m["title"]), f.stem, md.render(body)))
posts.sort(reverse=True)
out.mkdir(exist_ok=True)
for d, t, n, b in posts:
    (out / f"{n}.html").write_text(f"<title>{t}</title>{b}")
(out / "index.html").write_text("".join(f'<a href="{n}.html">{t}</a>' for _, t, n, _ in posts))
(out / "feed.xml").write_text(
    "<rss version='2.0'><channel><title>b</title>"
    + "".join(f"<item><title>{t}</title><link>{url}/{n}.html</link></item>" for _, t, n, _ in posts)
    + "</channel></rss>"
)
