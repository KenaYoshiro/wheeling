from pathlib import Path

from checklib import app_json

DOCS = {"run.txt": "She runs every morning before work.", "sub/cook.txt": "Cooking recipes: slow cooker stews for a cold morning.",
        "both.txt": "He was running late this morning and skipped cooking.", "cat.txt": "The black cat sleeps on a white sofa.",
        "white.txt": "A white cat, and a black dog.", "skip.md": "running morning"}


def _index():
    for name, text in DOCS.items():
        path = Path("docs") / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return app_json("index", "docs", "--index", "idx")


def _search(q, *more):
    return [r["path"] for r in app_json("search", q, "--index", "idx", *more)]


def check_word_forms():
    assert _index() == {"documents": 5}
    assert set(_search("Running")) == {"run.txt", "both.txt"} and set(_search("cooked")) == {"sub/cook.txt", "both.txt"}


def check_ranking():
    _index()
    found = _search("running morning cooking")
    assert found[0] == "both.txt" and set(found) == {"both.txt", "run.txt", "sub/cook.txt"}, found
    assert len(_search("morning", "--limit", "2")) == 2


def check_phrases_and_exclusion():
    _index()
    assert _search('"black cat"') == ["cat.txt"]
    assert _search("cat -sofa") == ["white.txt"]


def check_reindex():
    _index()
    Path("docs/run.txt").unlink()
    app_json("index", "docs", "--index", "idx")
    assert _search("running") == ["both.txt"]
