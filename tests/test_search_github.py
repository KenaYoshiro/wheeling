"""GitHub provider against recorded responses (respx; no network)."""

import logging

import httpx
import pytest

from wheeling.models import Component, Source
from wheeling.search.github import GitHubSearch

COMP = Component(id="pdf", name="PDF rendering", description="Render PDFs", keywords=["pdf", "render"])


@pytest.fixture
def route(respx_mock):
    return respx_mock.get(host="api.github.com", path="/search/repositories")


async def search(stack="python", token=None, limit=5):
    async with httpx.AsyncClient() as client:
        return await GitHubSearch(client, token=token).search(COMP, stack, limit)


OTHER = Component(id="email", name="Email", description="Send email", keywords=["smtp"])


async def test_parses_results(route, recorded):
    route.respond(200, json=recorded("github_search_pdf.json"))
    results = await search()

    assert [c.name for c in results] == ["Kozea/WeasyPrint", "someone/pdf-thing", "nolicense/pdfgen"]
    top = results[0]
    assert top.source == Source.GITHUB and not top.is_package
    assert top.license_raw == "BSD-3-Clause"
    assert top.stars == 7900 and top.last_activity.year == 2026
    assert [c.search_rank for c in results] == [0, 1, 2]


async def test_noassertion_and_missing_licence_become_none(route, recorded):
    route.respond(200, json=recorded("github_search_pdf.json"))
    results = await search()
    assert results[1].license_raw is None  # "NOASSERTION" = GitHub couldn't tell
    assert results[2].license_raw is None and results[2].last_activity is None
    assert results[1].description == ""


async def test_query_has_filters_language_and_limit(route):
    route.respond(200, json={"items": []})
    await search(stack="typescript", limit=3)
    params = route.calls.last.request.url.params
    assert params["q"] == "pdf render archived:false fork:false language:TypeScript"
    assert params["per_page"] == "3"


async def test_unknown_stack_has_no_language_qualifier(route):
    route.respond(200, json={"items": []})
    await search(stack="cobol")
    assert "language:" not in route.calls.last.request.url.params["q"]


async def test_token_sent_as_bearer(route):
    route.respond(200, json={"items": []})
    await search(token="ghp_test")
    assert route.calls.last.request.headers["authorization"] == "Bearer ghp_test"


async def test_token_read_from_environment(route, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "from-env")
    route.respond(200, json={"items": []})
    await search()
    assert route.calls.last.request.headers["authorization"] == "Bearer from-env"


async def test_no_token_no_auth_header(route):
    route.respond(200, json={"items": []})
    await search()
    assert "authorization" not in route.calls.last.request.headers


async def test_primary_rate_limit_403(route, caplog):
    route.respond(403, headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "9999999999"},
                  json={"message": "API rate limit exceeded for 1.2.3.4."})
    with caplog.at_level(logging.WARNING):
        assert await search() == []
    assert "rate limit" in caplog.text and "resets in" in caplog.text and "GITHUB_TOKEN" in caplog.text


async def test_secondary_rate_limit_retry_after(route, caplog):
    route.respond(403, headers={"retry-after": "60"}, json={"message": "You have exceeded a secondary rate limit."})
    with caplog.at_level(logging.WARNING):
        assert await search(token="t") == []
    assert "resets in 60 s" in caplog.text and "GITHUB_TOKEN" not in caplog.text


async def test_429_is_rate_limit(route, caplog):
    route.respond(429)
    with caplog.at_level(logging.WARNING):
        assert await search() == []
    assert "rate limit" in caplog.text


async def test_403_without_rate_limit_signs(route, caplog):
    route.respond(403, json={"message": "Resource not accessible"})
    with caplog.at_level(logging.WARNING):
        assert await search() == []
    assert "HTTP 403" in caplog.text and "rate limit" not in caplog.text


async def test_422_invalid_query(route, caplog):
    route.respond(422, json={"message": "Validation Failed"})
    with caplog.at_level(logging.WARNING):
        assert await search() == []
    assert "rejected the search query" in caplog.text and "Validation Failed" in caplog.text


async def test_server_error(route):
    route.respond(502, text="<html>Bad gateway</html>")
    assert await search() == []


async def test_timeout(route):
    route.side_effect = httpx.ConnectTimeout("timed out")
    assert await search() == []


async def test_invalid_json(route):
    route.respond(200, text="not json")
    assert await search() == []


async def test_malformed_item_is_skipped(route, recorded):
    good = recorded("github_search_pdf.json")["items"][0]
    route.respond(200, json={"items": [{"id": 9, "html_url": "x"}, good, {"full_name": "a/b", "html_url": "u",
                                                                          "pushed_at": "yesterday"}]})
    results = await search()
    assert [c.name for c in results] == ["Kozea/WeasyPrint"]


async def test_after_rate_limit_later_searches_skip_github(route):
    route.respond(403, headers={"x-ratelimit-remaining": "0", "retry-after": "30"})
    async with httpx.AsyncClient() as client:
        gh = GitHubSearch(client)
        assert await gh.search(COMP, "python") == []
        assert await gh.search(OTHER, "python") == []
    assert route.call_count == 1  # the second search didn't spend a request
    assert len(gh.issues) == 2
    assert "rate-limited for 'pdf'" in gh.issues[0] and "rate-limited for 'email'" in gh.issues[1]
    assert "GITHUB_TOKEN" in gh.issues[0]


async def test_rate_limit_window_expires(route, monkeypatch):
    route.respond(429, headers={"retry-after": "0"})
    async with httpx.AsyncClient() as client:
        gh = GitHubSearch(client, token="t")
        await gh.search(COMP, "python")
        route.respond(200, json={"items": []})
        await gh.search(OTHER, "python")
    assert route.call_count == 2
    assert "GITHUB_TOKEN" not in gh.issues[0]


@pytest.mark.parametrize("response, reason", [
    (httpx.Response(502), "HTTP 502"),
    (httpx.Response(422, json={"message": "Validation Failed"}), "query rejected"),
    (httpx.Response(200, text="nope"), "invalid JSON"),
])
async def test_failures_are_recorded_as_issues(route, response, reason):
    route.mock(return_value=response)
    async with httpx.AsyncClient() as client:
        gh = GitHubSearch(client)
        await gh.search(COMP, "python")
    assert gh.issues == [f"GitHub search failed for 'pdf' ({reason}), so it has no GitHub results."]


async def test_timeout_recorded_as_issue(route):
    route.side_effect = httpx.ReadTimeout("slow")
    async with httpx.AsyncClient() as client:
        gh = GitHubSearch(client)
        await gh.search(COMP, "python")
    assert "ReadTimeout" in gh.issues[0]


async def test_success_records_no_issue(route, recorded):
    route.respond(200, json=recorded("github_search_pdf.json"))
    async with httpx.AsyncClient() as client:
        gh = GitHubSearch(client)
        await gh.search(COMP, "python")
    assert gh.issues == []
