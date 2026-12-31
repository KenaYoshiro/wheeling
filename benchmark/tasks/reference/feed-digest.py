# requires: feedparser, markdownify
import calendar
import sys
from datetime import UTC, datetime

import feedparser
from markdownify import markdownify

i = sys.argv.index("--since")
since = datetime.fromisoformat(sys.argv[i + 1]).replace(tzinfo=UTC).timestamp()
for f in sys.argv[2:i]:
    d = feedparser.parse(f)
    es = [(calendar.timegm(e.get("published_parsed") or e.updated_parsed), e) for e in d.entries]
    es = sorted((x for x in es if x[0] >= since), key=lambda x: -x[0])
    if es:
        print(f"## {d.feed.title}\n")
    for _, e in es:
        print(f"### [{e.title}]({e.link})\n\n{markdownify(e.summary).strip()}\n")
