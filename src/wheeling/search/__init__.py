import httpx

from wheeling.search.base import SearchProvider
from wheeling.search.crates import CratesSearch
from wheeling.search.forges import CodebergSearch, GitLabSearch
from wheeling.search.github import GitHubSearch
from wheeling.search.golang import GoSearch
from wheeling.search.maven import MavenSearch
from wheeling.search.registries import NpmSearch, PyPISearch


def default_providers(client: httpx.AsyncClient) -> list[SearchProvider]:
    github = GitHubSearch(client)
    return [github, GitLabSearch(client), CodebergSearch(client), PyPISearch(client), NpmSearch(client),
            CratesSearch(client), GoSearch(client, github), MavenSearch(client)]


__all__ = ["SearchProvider", "GitHubSearch", "GitLabSearch", "CodebergSearch", "PyPISearch", "NpmSearch",
           "CratesSearch", "GoSearch", "MavenSearch", "default_providers"]
