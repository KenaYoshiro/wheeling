"""Stack names as people and agents write them (found in a live run: "TypeScript (Node.js)" skipped npm)."""

import pytest

from wheeling.models import Component, Decomposition
from wheeling.pipeline import build_plan
from wheeling.search.base import STACK_ALIASES, STACK_LANGUAGE, normalise_stack


@pytest.mark.parametrize("text, stack", [
    ("python", "python"), (" Python ", "python"), ("Python 3.12", "python"), ("python3.12", "python"),
    ("TypeScript (Node.js)", "typescript"), ("Node.js + TypeScript", "node"), ("ts", "typescript"),
    ("Next.js", "typescript"), ("Node.js.", "node"), ("Vue3", "typescript"), ("JavaScript", "javascript"),
    ("FastAPI", "python"), ("Golang 1.23", "go"), ("Java/Spring", "java"), ("Kotlin, Java", "kotlin"),
    ("C#", "csharp"), (".NET 9", "csharp"), ("Ruby on Rails", "ruby"),
])
def test_known_stacks_however_written(text, stack):
    assert normalise_stack(text) == (stack, None)


def test_every_alias_leads_to_a_known_stack():
    assert set(STACK_ALIASES.values()) <= set(STACK_LANGUAGE)


@pytest.mark.parametrize("text", ["cobol", "", "C++", "Javanese"])
def test_an_unknown_stack_is_kept_with_a_warning(text):
    stack, warning = normalise_stack(text)
    assert stack == text and "isn't a stack wheeling knows" in warning and "typescript" in warning


def test_two_languages_search_the_first_and_say_so():
    stack, warning = normalise_stack("Python backend with a React frontend")
    assert stack == "python" and "only python was searched" in warning and "plan for typescript" in warning


async def test_providers_and_the_plan_get_the_known_name():
    seen = []

    class Provider:
        name = "fake"

        async def search(self, component, stack, limit=5):
            seen.append(stack)
            return []
    parts = [Component(id="a", name="A", description="a")]
    plan = await build_plan(Decomposition(idea="x", stack="TypeScript (Node.js)", components=parts), "MIT",
                            providers=[Provider()])
    assert seen == ["typescript"] and plan.stack == "typescript" and plan.warnings == []
    plan = await build_plan(Decomposition(idea="x", stack="cobol", components=parts), "MIT", providers=[Provider()])
    assert "isn't a stack" in plan.warnings[0]


@pytest.mark.parametrize("raw", ["git+https://github.com/o/r.git", "git://github.com/o/r.git",
                                 "git+ssh://git@github.com/o/r.git", "https://github.com/o/r"])
def test_npm_repository_links_open_in_a_browser(raw):
    from wheeling.search.registries import npm_repository
    assert npm_repository({"repository": {"url": raw}}) == "https://github.com/o/r"


async def test_npm_search_hits_have_browsable_links(respx_mock):
    import httpx

    from wheeling.search.registries import NpmSearch
    respx_mock.get(url__startswith="https://registry.npmjs.org/-/v1/search").respond(200, json={"objects": [
        {"package": {"name": "router", "version": "1.0.0", "links": {"repository": "git+https://github.com/o/r.git"}}}]})
    respx_mock.get(url__startswith="https://api.npmjs.org/").respond(200, json={"downloads": 5})
    async with httpx.AsyncClient() as client:
        [c] = await NpmSearch(client).search(Component(id="a", name="Router", description="a"), "typescript")
    assert c.url == c.repository == "https://github.com/o/r"
