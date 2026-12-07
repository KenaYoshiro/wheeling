"""Maven Central (task 3.3): search, deps.dev and POM lookups, dependencies and the Java paths of the
other checks. No network: respx and recorded responses."""

import json

import httpx
import pytest

from wheeling.advisories import OSVClient
from wheeling.dependencies import DependencyLookup
from wheeling.licenses import check_combination, parse
from wheeling.models import Candidate, Component, Decomposition, Source
from wheeling.models import ReuseMode as M
from wheeling.pipeline import build_plan
from wheeling.search import default_providers
from wheeling.search.maven import (
    CENTRAL,
    SEARCHES,
    MavenSearch,
    is_prerelease,
    read_pom,
    scm_repository,
    version_key,
)

DD = "https://api.deps.dev/v3/systems/maven/packages"
CENTRAL_SEARCH, MAVEN_ORG_SEARCH = SEARCHES
ANGUS = "org.eclipse.angus%3Aangus-mail"
ANGUS_DIR = f"{CENTRAL}/org/eclipse/angus/angus-mail"


def comp(suggested=(), keywords=("email",)):
    return Component(id="mail", name="Email", description="d", keywords=list(keywords),
                     suggested_packages=list(suggested))


def pom(group="org.example", artifact="lib", licences=(), parent=None, scm=None, deps=""):
    parent_xml = (f"<parent><groupId>{parent[0]}</groupId><artifactId>{parent[1]}</artifactId>"
                  f"<version>{parent[2]}</version></parent>") if parent else ""
    lic_xml = "".join(f"<license><name>{n}</name></license>" for n in licences)
    return (f'<?xml version="1.0"?><project xmlns="http://maven.apache.org/POM/4.0.0">{parent_xml}'
            f"<groupId>{group}</groupId><artifactId>{artifact}</artifactId>"
            f"{f'<licenses>{lic_xml}</licenses>' if licences else ''}"
            f"{f'<scm><url>{scm}</url></scm>' if scm else ''}<dependencies>{deps}</dependencies></project>")


def dep(g, a, v=None, scope=None, optional=False):
    return (f"<dependency><groupId>{g}</groupId><artifactId>{a}</artifactId>"
            f"{f'<version>{v}</version>' if v else ''}{f'<scope>{scope}</scope>' if scope else ''}"
            f"{'<optional>true</optional>' if optional else ''}</dependency>")


def package(name, *versions):
    """A deps.dev package answer: (version, publishedAt) pairs; the last one is deps.dev's default."""
    return {"packageKey": {"system": "MAVEN", "name": name}, "versions": [
        {"versionKey": {"system": "MAVEN", "name": name, "version": v}, "publishedAt": t,
         "isDefault": i == len(versions) - 1} for i, (v, t) in enumerate(versions)]}


def version(licences, repo=None):
    rel = [{"projectKey": {"id": repo}, "relationType": "SOURCE_REPO"}] if repo else []
    return {"licenses": licences, "relatedProjects": rel}


def project(stars, licence="MIT"):
    return {"starsCount": stars, "openIssuesCount": 3, "license": licence, "description": "A library"}


async def run(component, stack="java", limit=3):
    async with httpx.AsyncClient() as client:
        provider = MavenSearch(client)
        return await provider.search(component, stack, limit), provider


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("v,pre", [("2.1.0-M1", True), ("6.0.0.Beta1", True), ("1.0-SNAPSHOT", True),
                                   ("1.0.0-RC2", True), ("5.0.0-alpha.12", True), ("33.0.0-jre", False),
                                   ("5.6.15.Final", False), ("3.0.0-android", False), ("2.0.5", False)])
def test_is_prerelease(v, pre):
    assert is_prerelease(v) is pre


def test_version_order_and_scm_urls():
    assert max(["4.12.1", "5.5.1", "5.10.0", "5.9.3"], key=version_key) == "5.10.0"
    assert scm_repository("scm:git:https://github.com/LibrePDF/OpenPDF") == "https://github.com/LibrePDF/OpenPDF"
    assert scm_repository("git@github.com:itext/itext7.git") == "https://github.com/itext/itext7"
    assert scm_repository("https://gitlab.com/o/r") is None and scm_repository(None) is None


def test_read_pom():
    p = read_pom(pom(licences=["Apache License, Version 2.0", "MIT"], parent=("org.example", "parent", "1"),
                     scm="https://github.com/o/lib", deps=dep("a", "b", "1.0") + dep("c", "d", "${d.version}")
                     + dep("t", "junit", "5", scope="test") + dep("o", "opt", "1", optional=True)))
    assert (p.group, p.artifact, p.scm, p.parent) == ("org.example", "lib", "https://github.com/o/lib",
                                                      ("org.example", "parent", "1"))
    assert p.licences == ["Apache License, Version 2.0", "MIT"]
    assert p.dependencies == [("a:b", "1.0"), ("c:d", None)]


def test_pom_licence_names_seen_on_maven_central():
    assert parse("GNU General Public License, version 2 (GPL2), with the classpath exception").expression \
        == "GPL-2.0-only WITH Classpath-exception-2.0"
    assert parse("Bouncy Castle Licence").expression == "MIT"


def test_classpath_exception_is_no_conflict_with_apache():
    issues = check_combination([("mail", "GPL-2.0-only WITH Classpath-exception-2.0"), ("http", "Apache-2.0")], "MIT")
    assert [i.severity for i in issues] == ["warning"]
    plain = check_combination([("a", "GPL-2.0-only"), ("b", "Apache-2.0")], "MIT")
    assert "error" in [i.severity for i in plain]


# --------------------------------------------------------------------------- #
# Search
# --------------------------------------------------------------------------- #
async def test_suggested_artifact_is_verified_with_deps_dev_and_its_pom(respx_mock, recorded):
    respx_mock.get(CENTRAL_SEARCH).respond(200, json={"response": {"docs": []}})
    respx_mock.get(f"{DD}/{ANGUS}").respond(200, json=recorded("depsdev_maven_angus_mail_package.json"))
    respx_mock.get(f"{DD}/{ANGUS}/versions/2.0.5").respond(200, json=recorded("depsdev_maven_angus_mail_2.0.5.json"))
    # deps.dev says "non-standard", so the POM is read: it has no licences, its parent has three.
    respx_mock.get(f"{ANGUS_DIR}/2.0.5/angus-mail-2.0.5.pom").respond(
        200, text=pom("org.eclipse.angus", "angus-mail", parent=("org.eclipse.angus", "all", "2.0.5")))
    respx_mock.get(f"{CENTRAL}/org/eclipse/angus/all/2.0.5/all-2.0.5.pom").respond(200, text=pom(
        "org.eclipse.angus", "all", licences=["EPL 2.0", "GPL2 w/ CPE", "EDL 1.0"],
        scm="scm:git:https://github.com/eclipse-ee4j/angus-mail"))
    respx_mock.get("https://api.deps.dev/v3/projects/github.com%2Feclipse-ee4j%2Fangus-mail").respond(
        200, json=project(88, "NOASSERTION"))
    [c], provider = await run(comp(["org.eclipse.angus:angus-mail"]))

    assert c.source == Source.MAVEN and c.is_package and c.name == "org.eclipse.angus:angus-mail"
    assert c.latest_version == "2.0.5"                 # not 2.1.0-M1, deps.dev's default
    assert c.url == "https://central.sonatype.com/artifact/org.eclipse.angus/angus-mail"
    assert c.license_raw == "(EPL 2.0) OR (GPL2 w/ CPE) OR (EDL 1.0)"    # several POM licences: a choice
    assert parse(c.license_raw).expression == "EPL-2.0 OR GPL-2.0-only WITH Classpath-exception-2.0 OR BSD-3-Clause"
    assert c.repository == "https://github.com/eclipse-ee4j/angus-mail" and c.stars == 88
    assert c.monthly_downloads is None and provider.issues == []


async def test_search_hits_need_a_starred_repository(respx_mock, recorded):
    route = respx_mock.get(CENTRAL_SEARCH).respond(200, json=recorded("maven_search_email.json"))
    names = [d["id"] for d in recorded("maven_search_email.json")["response"]["docs"]]
    for i, name in enumerate(names):
        q = name.replace(":", "%3A")
        respx_mock.get(f"{DD}/{q}").respond(200, json=package(name, ("1.0.0", "2026-01-01T00:00:00Z")))
        respx_mock.get(f"{DD}/{q}/versions/1.0.0").respond(200, json=version(["MIT"], f"github.com/o/r{i}"))
        respx_mock.get(f"https://api.deps.dev/v3/projects/github.com%2Fo%2Fr{i}").respond(200, json=project(i * 10))
    cands, _ = await run(comp(), limit=3)

    assert route.calls.last.request.url.params["q"] == "email"
    assert [(c.name, c.stars) for c in cands] == [(names[3], 30), (names[2], 20)]   # 0 and 10 stars: noise


async def test_multi_word_keywords_are_anded_and_bare_names_match_hits(respx_mock):
    route = respx_mock.get(CENTRAL_SEARCH).respond(200, json={"response": {"docs": [
        {"g": "com.zaxxer", "a": "HikariCP"}]}})
    respx_mock.get(f"{DD}/com.zaxxer%3AHikariCP").respond(200, json=package("com.zaxxer:HikariCP", (
        "7.1.0", "2026-06-01T00:00:00Z")))
    respx_mock.get(f"{DD}/com.zaxxer%3AHikariCP/versions/7.1.0").respond(
        200, json=version(["Apache-2.0"], "github.com/brettwooldridge/hikaricp"))
    respx_mock.get(url__startswith="https://api.deps.dev/v3/projects/").respond(200, json=project(21000))
    [c], _ = await run(comp(["hikaricp"], keywords=["jdbc connection pool"]))
    assert route.calls[0].request.url.params["q"] == "jdbc AND connection AND pool"
    assert c.name == "com.zaxxer:HikariCP" and c.search_rank == 0 and c.license_raw == "Apache-2.0"


async def test_latest_is_the_highest_stable_version_not_the_newest_upload(respx_mock):
    respx_mock.get(CENTRAL_SEARCH).respond(200, json={"response": {"docs": []}})
    name = "com.squareup.okhttp3%3Aokhttp"
    respx_mock.get(f"{DD}/{name}").respond(200, json=package(
        "com.squareup.okhttp3:okhttp", ("5.5.1", "2026-09-01T00:00:00Z"), ("4.12.1", "2026-10-01T00:00:00Z"),
        ("6.0.0-alpha1", "2026-11-01T00:00:00Z")))
    respx_mock.get(f"{DD}/{name}/versions/5.5.1").respond(200, json=version(["Apache-2.0"]))
    respx_mock.get(url__regex=r"\.pom$").respond(404)
    [c], _ = await run(comp(["com.squareup.okhttp3:okhttp"]))
    assert c.latest_version == "5.5.1" and c.repository is None


async def test_unknown_to_deps_dev_falls_back_to_maven_central(respx_mock):
    respx_mock.get(CENTRAL_SEARCH).respond(200, json={"response": {"docs": []}})
    respx_mock.get(url__startswith=DD).respond(404)
    respx_mock.get(f"{CENTRAL}/org/example/lib/maven-metadata.xml").respond(200, text=(
        "<metadata><versioning><release>3.0.0-RC1</release><versions><version>2.9.0</version>"
        "<version>2.10.1</version><version>3.0.0-RC1</version></versions>"
        "<lastUpdated>20261001120000</lastUpdated></versioning></metadata>"))
    respx_mock.get(f"{CENTRAL}/org/example/lib/2.10.1/lib-2.10.1.pom").respond(
        200, text=pom(licences=["The Apache Software License, Version 2.0"], scm="https://github.com/o/lib"))
    respx_mock.get(url__startswith="https://api.deps.dev/v3/projects/").respond(200, json=project(500))
    respx_mock.get(f"{CENTRAL}/org/example/nope/maven-metadata.xml").respond(404)
    [c], _ = await run(comp(["org.example:lib", "org.example:nope", "not-a-coordinate"]))
    assert (c.latest_version, c.license_raw, c.repository) == (
        "2.10.1", "The Apache Software License, Version 2.0", "https://github.com/o/lib")
    assert (c.last_activity.year, c.last_activity.month) == (2026, 10)


async def test_hung_search_server_falls_back_to_the_other(respx_mock):
    respx_mock.get(CENTRAL_SEARCH).mock(side_effect=httpx.ReadTimeout("hung"))
    other = respx_mock.get(MAVEN_ORG_SEARCH).respond(200, json={"response": {"docs": []}})
    cands, provider = await run(comp())
    assert cands == [] and other.called and provider.issues == []


async def test_search_failure_is_an_issue(respx_mock):
    respx_mock.get(CENTRAL_SEARCH).respond(503)
    respx_mock.get(MAVEN_ORG_SEARCH).mock(side_effect=httpx.ReadTimeout("hung"))
    cands, provider = await run(comp())
    assert cands == []
    assert provider.issues == ["Maven Central search failed for 'mail' (ReadTimeout), so it has no Maven results."]


async def test_lookup_failure_is_an_issue(respx_mock):
    respx_mock.get(CENTRAL_SEARCH).respond(200, json={"response": {"docs": []}})
    respx_mock.get(f"{DD}/org.example%3Alib").respond(500)
    cands, provider = await run(comp(["org.example:lib"]))
    assert cands == [] and "Maven Central lookup failed for 'org.example:lib'" in provider.issues[0]


@pytest.mark.parametrize("stack", ["python", "go"])
async def test_only_for_java_and_kotlin(respx_mock, stack):
    route = respx_mock.route()
    cands, _ = await run(comp(["org.example:lib"]), stack=stack)
    assert cands == [] and not route.called


def test_registered_by_default():
    assert any(isinstance(p, MavenSearch) for p in default_providers(httpx.AsyncClient()))


# --------------------------------------------------------------------------- #
# Dependencies
# --------------------------------------------------------------------------- #
async def test_maven_licences_from_the_batch_are_a_choice(respx_mock):
    respx_mock.get(f"{DD}/org.example%3Alib/versions/1.0:dependencies").respond(200, json={"nodes": [
        {"versionKey": {"system": "MAVEN", "name": "org.example:lib", "version": "1.0"}, "relation": "SELF"},
        {"versionKey": {"system": "MAVEN", "name": "a:b", "version": "2.0"}, "relation": "DIRECT"}]})
    respx_mock.post("https://api.deps.dev/v3alpha/versionbatch").respond(200, json={"responses": [
        {"request": {"versionKey": {"name": "a:b", "version": "2.0"}},
         "version": {"versionKey": {"name": "a:b", "version": "2.0"}, "licenses": ["EPL-2.0", "MIT"]}}]})
    async with httpx.AsyncClient() as client:
        result = await DependencyLookup(client).check(Source.MAVEN, "org.example:lib", "1.0")
    assert result.source == "deps.dev" and result.dependencies[0].license == "EPL-2.0 OR MIT"


async def test_registry_fallback_reads_the_pom(respx_mock):
    respx_mock.get(url__regex=r":dependencies$").respond(404)
    respx_mock.get(f"{DD}/org.example%3Alib").respond(404)
    respx_mock.get(f"{CENTRAL}/org/example/lib/1.0/lib-1.0.pom").respond(200, text=pom(deps=dep(
        "a", "b", "2.0") + dep("c", "d", "${d.version}") + dep("t", "junit", "5", scope="test")))
    respx_mock.get(f"{DD}/a%3Ab/versions/2.0").respond(200, json=version(["MIT"], "github.com/a/b"))
    respx_mock.get(f"{DD}/c%3Ad").respond(200, json=package("c:d", ("4.0", "2026-01-01T00:00:00Z")))
    respx_mock.get(f"{DD}/c%3Ad/versions/4.0").respond(200, json=version(["Apache-2.0"]))
    respx_mock.get(url__regex=r"/[^/]+\.pom$").respond(404)     # no repository in deps.dev: the POM is asked
    async with httpx.AsyncClient() as client:
        result = await DependencyLookup(client).check(Source.MAVEN, "org.example:lib", "1.0")
    assert result.source == "registry"
    assert [(d.name, d.version, d.license, d.repository) for d in result.dependencies] == [
        ("a:b", "2.0", "MIT", "https://github.com/a/b"), ("c:d", "4.0", "Apache-2.0", None)]


async def test_vendored_maven_project_reads_its_pom(respx_mock):
    respx_mock.get("https://raw.githubusercontent.com/o/tool/HEAD/pom.xml").respond(
        200, text=pom("org.example", "tool", deps=dep("a", "b", "2.0")))
    respx_mock.get(f"{DD}/org.example%3Atool").respond(404)
    respx_mock.get(f"{CENTRAL}/org/example/tool/maven-metadata.xml").respond(404)
    respx_mock.get(f"{DD}/a%3Ab/versions/2.0").respond(200, json=version(["MIT"]))
    respx_mock.get(url__regex=r"/[^/]+\.pom$").respond(404)     # no repository in deps.dev: the POM is asked
    async with httpx.AsyncClient() as client:
        result = await DependencyLookup(client).check_repo("o", "tool", "maven")
    assert (result.source, result.manifest) == ("repository", "pom.xml")
    assert [(d.name, d.license) for d in result.dependencies] == [("a:b", "MIT")]


async def test_vendored_repository_of_a_published_artifact_uses_its_release(respx_mock):
    respx_mock.get("https://raw.githubusercontent.com/o/lib/HEAD/pom.xml").respond(200, text=pom())
    respx_mock.get(f"{DD}/org.example%3Alib").respond(200, json=package("org.example:lib", (
        "1.0", "2026-01-01T00:00:00Z")))
    respx_mock.get(f"{DD}/org.example%3Alib/versions/1.0").respond(200, json=version(["MIT"], "github.com/o/lib"))
    graph = respx_mock.get(f"{DD}/org.example%3Alib/versions/1.0:dependencies").respond(200, json={"nodes": [
        {"versionKey": {"system": "MAVEN", "name": "org.example:lib", "version": "1.0"}, "relation": "SELF"}]})
    async with httpx.AsyncClient() as client:
        result = await DependencyLookup(client).check_repo("o", "lib", "maven")
    assert graph.called and result.source == "deps.dev" and result.version == "1.0"


# --------------------------------------------------------------------------- #
# Advisories and the pipeline
# --------------------------------------------------------------------------- #
async def test_advisories_use_the_maven_ecosystem(respx_mock):
    route = respx_mock.post("https://api.osv.dev/v1/query").respond(200, json={"vulns": []})
    async with httpx.AsyncClient() as client:
        await OSVClient(client).advisories(Source.MAVEN, "org.apache.logging.log4j:log4j-core", "2.14.1")
    assert json.loads(route.calls.last.request.content)["package"] == {
        "name": "org.apache.logging.log4j:log4j-core", "ecosystem": "Maven"}


class FakeProvider:
    name = "fake"

    def __init__(self, cands):
        self.cands = cands

    async def search(self, component, stack, limit=5):
        return self.cands


@pytest.mark.parametrize("stack,mode", [("java", M.DEPEND), ("kotlin", M.DEPEND), ("go", M.VENDOR)])
async def test_artifacts_are_dependencies_in_a_jvm_stack(stack, mode):
    c = Candidate(source=Source.MAVEN, name="com.zaxxer:HikariCP", url="https://central.sonatype.com/artifact/x",
                  license_raw="Apache-2.0", stars=21000, is_package=True, latest_version="7.1.0")
    d = Decomposition(idea="x", stack=stack, components=[comp()])
    plan = await build_plan(d, "MIT", providers=[FakeProvider([c])], check_repo_licences=False,
                            check_advisories=False, check_dependencies=False)
    assert plan.components[0].pick.reuse_mode == mode
