import httpx

from salvage.search.base import SearchProvider
from salvage.search.github import GitHubSearch
from salvage.search.registries import NpmSearch, PyPISearch


def default_providers(client: httpx.AsyncClient) -> list[SearchProvider]:
    return [GitHubSearch(client), PyPISearch(client), NpmSearch(client)]


__all__ = ["SearchProvider", "GitHubSearch", "PyPISearch", "NpmSearch", "default_providers"]
