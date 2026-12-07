from __future__ import annotations

from typing import Protocol

from wheeling.models import Candidate, Component

STACK_LANGUAGE = {  # stack -> GitHub language qualifier
    "python": "Python", "typescript": "TypeScript", "javascript": "JavaScript", "node": "JavaScript",
    "go": "Go", "rust": "Rust", "java": "Java", "kotlin": "Kotlin", "ruby": "Ruby", "php": "PHP",
    "csharp": "C#", "swift": "Swift",
}
STACK_REGISTRY = {"python": "pypi", "typescript": "npm", "javascript": "npm", "node": "npm", "rust": "crates",
                  "go": "go", "java": "maven", "kotlin": "maven"}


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
