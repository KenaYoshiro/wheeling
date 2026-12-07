import httpx

from wheeling.search.base import SearchProvider
from wheeling.search.crates import CratesSearch
from wheeling.search.github import GitHubSearch
from wheeling.search.registries import NpmSearch, PyPISearch


def default_providers(client: httpx.AsyncClient) -> list[SearchProvider]:
    return [GitHubSearch(client), PyPISearch(client), NpmSearch(client), CratesSearch(client)]


__all__ = ["SearchProvider", "GitHubSearch", "PyPISearch", "NpmSearch", "CratesSearch", "default_providers"]
