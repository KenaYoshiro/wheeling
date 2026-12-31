`digest FEED.xml [FEED2.xml ...] --since YYYY-MM-DD` reads RSS 2.0 and Atom files and prints one Markdown digest:

- a `## ` heading per feed with its title;
- under it every entry published on or after the date (UTC), newest first, as a `### ` heading with the title linked to
  the entry: `### [Title](https://...)`;
- then the entry's summary converted from HTML to Markdown: links, bold, italics and lists are kept, scripts are dropped.

Feeds with no entries since the date are left out.
