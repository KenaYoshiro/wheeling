from __future__ import annotations

import re
from typing import Protocol

from wheeling.models import Candidate, Component

STACK_LANGUAGE = {  # stack -> GitHub language qualifier
    "python": "Python", "typescript": "TypeScript", "javascript": "JavaScript", "node": "JavaScript",
    "go": "Go", "rust": "Rust", "java": "Java", "kotlin": "Kotlin", "ruby": "Ruby", "php": "PHP",
    "csharp": "C#", "swift": "Swift",
}
STACK_REGISTRY = {"python": "pypi", "typescript": "npm", "javascript": "npm", "node": "npm", "rust": "crates",
                  "go": "go", "java": "maven", "kotlin": "maven"}
STACK_ALIASES = {  # what people and agents also write -> stack
    "ts": "typescript", "tsx": "typescript", "react": "typescript", "next": "typescript", "next.js": "typescript",
    "nextjs": "typescript", "vue": "typescript", "svelte": "typescript", "angular": "typescript",
    "deno": "typescript", "bun": "typescript", "js": "javascript", "node.js": "node", "nodejs": "node",
    "py": "python", "django": "python", "flask": "python", "fastapi": "python", "golang": "go", "rs": "rust",
    "c#": "csharp", ".net": "csharp", "dotnet": "csharp", "rails": "ruby", "laravel": "php", "spring": "java",
}


def normalise_stack(stack: str) -> tuple[str, str | None]:
    """The stack wheeling knows ("TypeScript (Node.js)" -> "typescript"), and a warning when the text
    names none or several. Searches need the exact name: with any other they'd skip the package
    registry and look at repositories in every language."""
    if stack.strip().lower() in STACK_LANGUAGE:
        return stack.strip().lower(), None
    found = []
    for word in re.findall(r"[a-z0-9.#+]+", stack.lower()):
        for w in (word, word.rstrip("."), re.sub(r"[\d.]+$", "", word)):     # "python3.12" -> "python"
            if known := (w if w in STACK_LANGUAGE else STACK_ALIASES.get(w)):
                found.append(known)
                break
    if not found:
        return stack, (f"'{stack}' isn't a stack wheeling knows, so no package registry was searched, only "
                       f"repositories in any language: the picks may not fit. Known: {', '.join(STACK_LANGUAGE)}.")
    first = found[0]
    others = {s for s in found if STACK_REGISTRY.get(s, s) != STACK_REGISTRY.get(first, first)}
    if others:
        return first, (f"The stack '{stack}' names several languages; only {first} was searched. Make a separate "
                       f"plan for {', '.join(sorted(others))}.")
    return first, None


class SearchProvider(Protocol):
    """Finds candidates for one component. Implementations must never raise on
    network errors; return [] and let the pipeline continue.

    Providers may also keep an ``issues`` list of human-readable strings. When a search fails
    (rate limit, timeout, server error), append a short note there: the pipeline copies new notes
    into ``BuildPlan.warnings`` so users and agents know the plan is incomplete, rather than
    reading an empty result as "nothing exists"."""

    name: str

    async def search(self, component: Component, stack: str, limit: int = 5) -> list[Candidate]: ...


def query_terms(component: Component, max_terms: int = 3) -> str:
    terms = component.keywords[:max_terms] or [component.name]
    return " ".join(terms)


def is_about(component: Component, text: str) -> bool:
    """Does a search hit's text have to do with the component? For registries whose search always
    returns something: npm answers "tarnhelm card game scoring" with a Lightning Network client.

    True if the text has most words of at least one keyword phrase (one word is enough for phrases of
    one or two). Words match by their beginning, so "parsing" finds "parser"."""
    text = text.lower()
    for phrase in component.keywords or [component.name]:
        words = [w for w in re.findall(r"[^\W_]+", phrase.lower()) if len(w) > 2] or [phrase.lower()]
        hits = sum(w[:max(4, len(w) - 3)] in text for w in words)
        if hits >= (1 if len(words) <= 2 else len(words) // 2 + 1):
            return True
    return False
