import re
from pathlib import Path

from checklib import app, has

RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>News &amp; more</title><link>https://n.example</link>
<item><title>Older</title><link>https://n.example/1</link><pubDate>Mon, 03 Feb 2025 23:30:00 -0500</pubDate>
<description>&lt;p&gt;Read &lt;a href="https://n.example/x"&gt;this&lt;/a&gt; &lt;strong&gt;now&lt;/strong&gt;&lt;/p&gt;&lt;ul&gt;&lt;li&gt;one&lt;/li&gt;&lt;li&gt;two&lt;/li&gt;&lt;/ul&gt;</description></item>
<item><title>Newer</title><link>https://n.example/2</link><pubDate>Thu, 06 Feb 2025 08:00:00 GMT</pubDate>
<description><![CDATA[<script>alert('boo')</script><em>Fresh</em> news]]></description></item>
<item><title>Ancient</title><link>https://n.example/0</link><pubDate>Mon, 03 Feb 2025 10:00:00 GMT</pubDate>
<description>old</description></item></channel></rss>"""
ATOM = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>Atom blog</title>
<entry><title>Entry</title><link href="https://a.example/e"/><updated>2025-02-05T10:00:00Z</updated>
<summary type="html">&lt;b&gt;Bold&lt;/b&gt; claim</summary></entry></feed>"""


def _digest(since="2025-02-04"):
    Path("r.xml").write_text(RSS)
    Path("a.xml").write_text(ATOM)
    return app("digest", "r.xml", "a.xml", "--since", since).stdout


def _titles(out):
    """The headings without backslash escapes: "News \\& more" is the same Markdown as "News & more"."""
    return "\n".join(re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", x) for x in out.splitlines() if x.startswith("#"))


def check_headings_and_order():
    out = _titles(_digest())
    has(out, "## News & more", "## Atom blog", "### [Newer](https://n.example/2)", "### [Older](https://n.example/1)",
        "### [Entry](https://a.example/e)")
    assert out.index("Newer") < out.index("Older")


def check_dates_are_compared_in_utc():
    out = _digest()            # "Older" is 4 February 04:30 in UTC
    assert "Older" in out and "Ancient" not in out


def check_markdown():
    out = _digest()
    has(out, "[this](https://n.example/x)", "**now**", "**Bold**")
    assert any(b in out for b in ("* one", "- one", "+ one")) and ("*Fresh*" in out or "_Fresh_" in out), out
    assert "alert(" not in out and "<p>" not in out


def check_empty_feeds_left_out():
    out = _titles(_digest("2025-02-06"))
    assert "## News & more" in out and "Atom blog" not in out
