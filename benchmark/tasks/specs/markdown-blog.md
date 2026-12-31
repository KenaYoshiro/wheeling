A static blog generator: `build SRC OUT --url https://blog.example` reads every `*.md` file in SRC and writes a site to OUT.

- Each post starts with YAML front matter: `title`, `date` (YYYY-MM-DD) and optionally `draft: true`. Drafts are left out
  everywhere.
- `OUT/NAME.html` for every post `NAME.md`: the title in the page's `<title>`, the body as HTML (GitHub-flavoured
  Markdown, including tables), and fenced code blocks with a language highlighted at build time (coloured with `<span>`
  elements, no JavaScript needed).
- `OUT/index.html` links to every post, newest first.
- `OUT/feed.xml` is a valid RSS 2.0 or Atom feed of the posts, with absolute links.
