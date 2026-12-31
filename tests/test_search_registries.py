"""PyPI and npm providers against recorded responses (respx; no network)."""

import httpx
import pytest

from wheeling.licenses import evaluate
from wheeling.models import Component, Source
from wheeling.search.base import fits, is_about
from wheeling.search.registries import NpmSearch, PyPISearch, _license_from_info, _page_url, _project_urls, _repository


def comp(suggested=(), keywords=("pdf",)):
    return Component(id="c", name="Component", description="d", keywords=list(keywords),
                     suggested_packages=list(suggested))


async def run(provider_cls, component, stack, limit=5):
    async with httpx.AsyncClient() as client:
        return await provider_cls(client).search(component, stack, limit)


# --------------------------------------------------------------------------- #
# PyPI
# --------------------------------------------------------------------------- #
@pytest.fixture
def pypistats(respx_mock):
    return respx_mock.get(host="pypistats.org").respond(200, json={"data": {"last_month": 98_000_000}})


async def test_pypi_verifies_suggested_package(respx_mock, recorded, pypistats):
    respx_mock.get("https://pypi.org/pypi/pyjwt/json").respond(200, json=recorded("pypi_pyjwt.json"))
    [c] = await run(PyPISearch, comp(["pyjwt"]), "python")

    assert c.source == Source.PYPI and c.is_package
    assert c.name == "PyJWT" and c.latest_version == "2.10.1"
    assert c.license_raw == "MIT"
    assert c.url == "https://github.com/jpadilla/pyjwt"
    assert c.repository == "https://github.com/jpadilla/pyjwt"
    assert c.monthly_downloads == 98_000_000
    assert c.last_activity.year == 2026


async def test_pypi_drops_invented_names(respx_mock, recorded, pypistats):
    respx_mock.get("https://pypi.org/pypi/pyjwt/json").respond(200, json=recorded("pypi_pyjwt.json"))
    respx_mock.get("https://pypi.org/pypi/jwt-magic-helper/json").respond(404)
    results = await run(PyPISearch, comp(["jwt-magic-helper", "pyjwt"]), "python")
    assert [c.name for c in results] == ["PyJWT"]
    assert results[0].search_rank == 1  # keeps the rank the decomposer gave it


async def test_pypi_full_licence_text_falls_back_to_classifier(respx_mock, recorded, pypistats):
    respx_mock.get("https://pypi.org/pypi/rq/json").respond(200, json=recorded("pypi_fulltext_license.json"))
    [c] = await run(PyPISearch, comp(["rq"]), "python")
    assert c.license_raw == "License :: OSI Approved :: BSD License"
    assert c.url == "https://pypi.org/project/rq/"  # no project_urls
    assert c.repository is None
    assert c.last_activity is None  # no files uploaded


async def test_pypi_prefers_license_expression(respx_mock, recorded, pypistats):
    data = recorded("pypi_pyjwt.json")
    data["info"]["license_expression"] = "MIT OR Apache-2.0"
    respx_mock.get("https://pypi.org/pypi/pyjwt/json").respond(200, json=data)
    [c] = await run(PyPISearch, comp(["pyjwt"]), "python")
    assert c.license_raw == "MIT OR Apache-2.0"


async def test_pypi_skips_non_python_stacks_and_empty_suggestions(respx_mock):
    assert await run(PyPISearch, comp(["pyjwt"]), "typescript") == []
    assert await run(PyPISearch, comp([]), "python") == []
    assert not respx_mock.calls


@pytest.mark.parametrize("response", [
    httpx.Response(500),
    httpx.Response(200, text="<html>maintenance</html>"),
    httpx.Response(200, json={"unexpected": True}),
])
async def test_pypi_bad_responses_are_dropped(respx_mock, response):
    respx_mock.get("https://pypi.org/pypi/pyjwt/json").mock(return_value=response)
    assert await run(PyPISearch, comp(["pyjwt"]), "python") == []


async def test_pypi_timeout(respx_mock):
    respx_mock.get("https://pypi.org/pypi/pyjwt/json").mock(side_effect=httpx.ReadTimeout("slow"))
    assert await run(PyPISearch, comp(["pyjwt"]), "python") == []


async def test_pypi_downloads_failure_is_not_fatal(respx_mock, recorded):
    respx_mock.get("https://pypi.org/pypi/pyjwt/json").respond(200, json=recorded("pypi_pyjwt.json"))
    respx_mock.get(host="pypistats.org").respond(429)
    [c] = await run(PyPISearch, comp(["pyjwt"]), "python")
    assert c.monthly_downloads is None


@pytest.mark.parametrize("info, expected", [
    ({"license": "Apache 2.0"}, "Apache 2.0"),
    ({"license": "UNKNOWN", "classifiers": ["License :: OSI Approved :: MIT License"]},
     "License :: OSI Approved :: MIT License"),
    ({"license": "", "classifiers": []}, None),
    ({"license": None}, None),
])
def test_license_from_info(info, expected):
    assert _license_from_info(info) == expected


# --------------------------------------------------------------------------- #
# npm
# --------------------------------------------------------------------------- #
@pytest.fixture
def npm_downloads(respx_mock):
    return respx_mock.get(host="api.npmjs.org").respond(200, json={"downloads": 1_200_000})


async def test_npm_search_results(respx_mock, recorded, npm_downloads):
    route = respx_mock.get("https://registry.npmjs.org/-/v1/search").respond(
        200, json=recorded("npm_search_pdf.json"))
    results = await run(NpmSearch, comp(keywords=["pdf", "generate"]), "typescript", limit=4)

    assert route.calls.last.request.url.params["text"] == "pdf generate"
    assert route.calls.last.request.url.params["size"] == "4"
    assert [c.name for c in results] == ["pdfkit", "pdf-lib"]
    assert results[0].url == "https://github.com/foliojs/pdfkit"
    assert results[0].repository == "https://github.com/foliojs/pdfkit"
    assert results[1].repository is None
    assert results[1].url == "https://www.npmjs.com/package/pdf-lib"  # no repository link
    assert all(c.source == Source.NPM and c.monthly_downloads == 1_200_000 for c in results)


async def test_npm_suggested_packages_go_first(respx_mock, recorded, npm_downloads):
    respx_mock.get("https://registry.npmjs.org/-/v1/search").respond(200, json=recorded("npm_search_pdf.json"))
    respx_mock.get("https://registry.npmjs.org/jspdf/latest").respond(200, json=recorded("npm_latest_jspdf.json"))
    respx_mock.get("https://registry.npmjs.org/jspdf").respond(200, json={"modified": "2026-09-30T10:00:00.000Z"})
    respx_mock.get("https://registry.npmjs.org/not-a-real-pkg/latest").respond(404)

    results = await run(NpmSearch, comp(["jspdf", "not-a-real-pkg", "pdfkit"]), "javascript")

    assert [c.name for c in results] == ["jspdf", "pdfkit", "pdf-lib"]  # pdfkit not looked up twice
    jspdf = results[0]
    assert jspdf.license_raw == "MIT"  # legacy {"type": "MIT"} form
    assert jspdf.url == "https://github.com/parallax/jsPDF"
    assert jspdf.last_activity.month == 9


@pytest.mark.parametrize("keywords,text,expected", [
    (["tarnhelm card game scoring"], "lightning Lightning Network client library grpc lnd", False),
    (["tarnhelm card game scoring"], "@zag-js/hover-card Core logic for the hover-card widget", False),
    (["tarnhelm card game scoring"], "card-scores Scores for any card game", True),
    (["authentication", "jwt", "login"], "jose JWT, JWS and JWE", True),        # one phrase is enough
    (["pdf generation"], "pdfmake Client/server side PDF printing", True),      # one word of two
    (["csv parsing"], "x A streaming parser", True),                            # by the word's beginning
    ([], "component-lib", True),                                               # falls back to the name
])
def test_is_about(keywords, text, expected):

    assert is_about(comp(keywords=keywords), text) is expected


async def test_npm_drops_unrelated_hits_but_not_suggestions(respx_mock, npm_downloads):
    hits = [{"package": {"name": n, "description": d, "version": "1.0.0", "license": "MIT"}}
            for n, d in [("lightning", "Lightning Network client library"), ("oddly-named", "no description"),
                         ("card-game-scoring", "Score a card game")]]
    respx_mock.get("https://registry.npmjs.org/-/v1/search").respond(200, json={"objects": hits})
    results = await run(NpmSearch, comp(["oddly-named"], ["tarnhelm card game scoring"]), "typescript")
    assert [c.name for c in results] == ["oddly-named", "card-game-scoring"]


async def test_npm_skips_other_stacks(respx_mock):
    assert await run(NpmSearch, comp(), "python") == []
    assert not respx_mock.calls


@pytest.mark.parametrize("response", [
    httpx.Response(503),
    httpx.Response(200, text="oops"),
    httpx.Response(200, json={"objects": [{"no_package": 1}]}),
])
async def test_npm_bad_search_responses(respx_mock, response, npm_downloads):
    respx_mock.get("https://registry.npmjs.org/-/v1/search").mock(return_value=response)
    assert await run(NpmSearch, comp(), "node") == []


async def test_npm_timeout(respx_mock):
    respx_mock.get("https://registry.npmjs.org/-/v1/search").mock(side_effect=httpx.ConnectTimeout("x"))
    assert await run(NpmSearch, comp(), "node") == []


async def test_npm_lookup_errors_drop_only_that_package(respx_mock, recorded, npm_downloads):
    respx_mock.get("https://registry.npmjs.org/-/v1/search").respond(200, json={"objects": []})
    respx_mock.get("https://registry.npmjs.org/broken/latest").respond(200, text="not json")
    respx_mock.get("https://registry.npmjs.org/jspdf/latest").respond(200, json=recorded("npm_latest_jspdf.json"))
    respx_mock.get("https://registry.npmjs.org/jspdf").respond(500)
    results = await run(NpmSearch, comp(["broken", "jspdf"]), "node")
    assert [c.name for c in results] == ["jspdf"]
    assert results[0].last_activity is None


async def test_npm_downloads_failure_is_not_fatal(respx_mock, recorded):
    respx_mock.get("https://registry.npmjs.org/-/v1/search").respond(200, json=recorded("npm_search_pdf.json"))
    respx_mock.get(host="api.npmjs.org").mock(side_effect=httpx.ReadTimeout("x"))
    results = await run(NpmSearch, comp(), "node")
    assert len(results) == 2 and all(c.monthly_downloads is None for c in results)


# --------------------------------------------------------------------------- #
# Issues (failed lookups are reported, missing packages are not)
# --------------------------------------------------------------------------- #
async def test_pypi_failure_is_an_issue_but_404_is_not(respx_mock, pypistats):
    respx_mock.get("https://pypi.org/pypi/invented/json").respond(404)
    respx_mock.get("https://pypi.org/pypi/flaky/json").respond(503)
    async with httpx.AsyncClient() as client:
        pypi = PyPISearch(client)
        await pypi.search(comp(["invented", "flaky"]), "python")
    assert pypi.issues == ["PyPI lookup failed for 'flaky' (HTTPStatusError), so it couldn't be checked."]


async def test_npm_search_failure_is_an_issue(respx_mock):
    respx_mock.get("https://registry.npmjs.org/-/v1/search").mock(side_effect=httpx.ConnectTimeout("x"))
    async with httpx.AsyncClient() as client:
        npm = NpmSearch(client)
        await npm.search(comp(), "node")
    assert npm.issues == ["npm search failed for 'c' (ConnectTimeout), so it has no npm results."]


async def test_npm_lookup_failure_is_an_issue(respx_mock, npm_downloads):
    respx_mock.get("https://registry.npmjs.org/-/v1/search").respond(200, json={"objects": []})
    respx_mock.get("https://registry.npmjs.org/broken/latest").respond(500)
    async with httpx.AsyncClient() as client:
        npm = NpmSearch(client)
        await npm.search(comp(["broken"]), "node")
    assert npm.issues == ["npm lookup failed for 'broken' (HTTPStatusError), so it couldn't be checked."]


@pytest.mark.parametrize("info,url,repository", [
    # real shapes: label case and naming vary; the repo may only appear in an issues/changelog link
    ({"project_urls": {"Code": "https://github.com/Kozea/WeasyPrint", "Homepage": "https://weasyprint.org/"}},
     "https://github.com/Kozea/WeasyPrint", "https://github.com/Kozea/WeasyPrint"),
    ({"project_urls": {"homepage": "https://python-rq.org/", "repository": "https://github.com/rq/rq/"}},
     "https://github.com/rq/rq/", "https://github.com/rq/rq/"),
    ({"project_urls": {"homepage": "https://stripe.com/",
                       "issues": "https://github.com/stripe/stripe-python/issues"}},
     "https://stripe.com/", "https://github.com/stripe/stripe-python"),
    ({"home_page": "https://github.com/a/b", "project_urls": None}, "https://github.com/a/b", "https://github.com/a/b"),
    ({"project_urls": {"Homepage": "https://example.org"}}, "https://example.org", None),
])
def test_pypi_repository_and_url(info, url, repository):
    urls = _project_urls(info)
    assert _repository(urls) == repository
    assert _page_url(urls, _repository(urls)) == url


@pytest.mark.parametrize("name,text,expected", [      # what agents asked for in the first benchmark runs, and got
    ("SQLite persistence", "coleifer/sqlite-web Web-based SQLite database browser written in Python", False),
    ("SQLite persistence", "piskvorky/sqlitedict Persistent dict, backed by sqlite3 and pickle.", True),
    ("Index storage", "vectorlitedb/vectorlitedb The SQLite for vector embeddings: a simple vector database", False),
    ("PDF to DOCX conversion", "datalab-to/marker Convert PDF to markdown + JSON quickly with high accuracy", False),
    ("Command line parsing", "mauvilsa/jsonargparse CLIs from type hints, parsing config files and command line", True),
    ("Charts", "chartist-js/chartist Simple responsive charts", True),
])
def test_repository_fits_the_component(name, text, expected):
    assert fits(Component(id="x", name=name, description="d"), text) is expected


@pytest.mark.parametrize("lic,classifiers,expected", [
    ("GPL", ["GNU General Public License v2 or later (GPLv2+)"], "GPL-2.0-or-later"),        # Unidecode
    ("GPL", ["GNU General Public License (GPL)"], "GPL-3.0-only"),                           # no version: stricter
    ("GPL", ["GNU General Public License v2 (GPLv2)", "GNU General Public License v3 (GPLv3)"], "GPL-3.0-only"),
    ("GPL", ["GNU Lesser General Public License v3 (LGPLv3)"], "GPL-3.0-only"),              # contradicts: stricter
])
def test_a_classifier_can_say_which_gpl(lic, classifiers, expected):
    info = {"license": lic, "classifiers": [f"License :: OSI Approved :: {c}" for c in classifiers]}
    assert evaluate(_license_from_info(info), "MIT").expression == expected
