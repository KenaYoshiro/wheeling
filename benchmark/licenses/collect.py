"""Collect real licence strings for the labelled dataset (task 2.2).

Writes benchmark/licenses/raw_strings.csv: one row per distinct licence string, exactly as
wheeling's providers would pass it to the normaliser, with where it was seen.

    GITHUB_TOKEN=... python benchmark/licenses/collect.py

Sources:
- PyPI: the most-downloaded projects (hugovk/top-pypi-packages), read like PyPISearch does.
- npm: search results for a spread of common topics (search hits include the licence).
- crates.io: the 200 most-downloaded crates, read from crates.io at 1 request per second.
- Maven Central: well-known artifacts; raw POM licence names via deps.dev `licenseDetails`.
- GitHub: repository licences from a few searches (spdx_id, as GitHubSearch reads it).

Network only; the labelled result lives in tests/data/licenses.csv.
"""

from __future__ import annotations

import asyncio
import csv
import os
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote

import httpx

from wheeling.search.registries import _license_from_info

HERE = Path(__file__).parent
UA = {"User-Agent": "wheeling-licence-dataset (+https://github.com/KenaYoshiro/wheeling)"}
MAX_LEN = 1500  # longer values are whole licence texts; keep a sample, not all of them

PYPI_TOP = 4000
NPM_TOPICS = [
    "pdf", "http", "cli", "logger", "date", "validation", "testing", "react", "vue", "css", "markdown",
    "image", "crypto", "jwt", "oauth", "database", "orm", "mongodb", "redis", "queue", "websocket",
    "graphql", "chart", "map", "audio", "video", "compression", "zip", "csv", "excel", "email", "sms",
    "payment", "i18n", "font", "icon", "editor", "parser", "compiler", "webpack", "eslint", "typescript",
    "test runner", "mock", "proxy", "scraper", "pdf viewer", "barcode", "qr code", "3d", "game", "ai",
    "llm", "machine learning", "blockchain", "ethereum", "serial port", "bluetooth", "ffmpeg", "sqlite",
]
MAVEN = [
    "com.google.guava:guava", "org.apache.commons:commons-lang3", "commons-io:commons-io",
    "com.fasterxml.jackson.core:jackson-databind", "org.slf4j:slf4j-api", "ch.qos.logback:logback-classic",
    "org.apache.logging.log4j:log4j-core", "junit:junit", "org.junit.jupiter:junit-jupiter-api",
    "org.mockito:mockito-core", "org.springframework:spring-core", "org.springframework.boot:spring-boot",
    "org.hibernate.orm:hibernate-core", "mysql:mysql-connector-java", "com.mysql:mysql-connector-j",
    "org.postgresql:postgresql", "com.h2database:h2", "org.xerial:sqlite-jdbc", "org.mariadb.jdbc:mariadb-java-client",
    "com.oracle.database.jdbc:ojdbc11", "org.apache.httpcomponents:httpclient", "com.squareup.okhttp3:okhttp",
    "com.squareup.retrofit2:retrofit", "com.google.code.gson:gson", "org.json:json", "org.yaml:snakeyaml",
    "org.projectlombok:lombok", "org.apache.poi:poi", "org.apache.pdfbox:pdfbox", "com.itextpdf:itextpdf",
    "com.itextpdf:kernel", "org.jsoup:jsoup", "org.bouncycastle:bcprov-jdk18on", "io.netty:netty-all",
    "io.reactivex.rxjava3:rxjava", "org.apache.kafka:kafka-clients", "redis.clients:jedis",
    "org.mongodb:mongodb-driver-sync", "com.zaxxer:HikariCP", "org.flywaydb:flyway-core",
    "org.liquibase:liquibase-core", "io.micrometer:micrometer-core", "org.assertj:assertj-core",
    "org.hamcrest:hamcrest", "org.testng:testng", "org.seleniumhq.selenium:selenium-java",
    "io.rest-assured:rest-assured", "org.apache.maven:maven-core", "org.eclipse.jetty:jetty-server",
    "org.apache.tomcat.embed:tomcat-embed-core", "jakarta.servlet:jakarta.servlet-api",
    "javax.servlet:javax.servlet-api", "javax.xml.bind:jaxb-api", "org.glassfish.jersey.core:jersey-server",
    "org.eclipse.persistence:eclipselink", "org.openjfx:javafx-controls", "com.sun.mail:javax.mail",
    "org.jfree:jfreechart", "net.sf.jasperreports:jasperreports", "org.apache.lucene:lucene-core",
    "org.elasticsearch.client:elasticsearch-rest-high-level-client", "co.elastic.clients:elasticsearch-java",
    "org.apache.spark:spark-core_2.13", "org.scala-lang:scala-library", "org.jetbrains.kotlin:kotlin-stdlib",
    "org.clojure:clojure", "org.antlr:antlr4-runtime", "org.ow2.asm:asm", "net.bytebuddy:byte-buddy",
    "org.javassist:javassist", "com.h3xstream.findsecbugs:findsecbugs-plugin", "org.jacoco:org.jacoco.agent",
    "com.github.spotbugs:spotbugs", "com.puppycrawl.tools:checkstyle", "net.sourceforge.pmd:pmd-java",
    "org.apache.groovy:groovy", "org.codehaus.groovy:groovy", "org.mozilla:rhino", "org.graalvm.js:js",
    "com.ibm.icu:icu4j", "org.apache.tika:tika-core", "org.apache.commons:commons-csv",
    "net.java.dev.jna:jna", "org.xerial.snappy:snappy-java", "com.github.luben:zstd-jni",
    "org.lz4:lz4-java", "org.apache.zookeeper:zookeeper", "org.apache.hadoop:hadoop-common",
    "org.apache.cassandra:cassandra-all", "com.datastax.oss:java-driver-core", "org.neo4j:neo4j",
    "org.jgrapht:jgrapht-core", "org.knowm.xchart:xchart", "com.google.zxing:core",
    "org.apache.xmlgraphics:fop", "org.freemarker:freemarker", "org.thymeleaf:thymeleaf",
    "org.apache.velocity:velocity-engine-core", "com.github.jknack:handlebars", "org.mvel:mvel2",
    "org.drools:drools-core", "org.camunda.bpm:camunda-engine", "org.quartz-scheduler:quartz",
    "com.rabbitmq:amqp-client", "org.apache.activemq:activemq-client", "io.grpc:grpc-core",
    "com.google.protobuf:protobuf-java", "org.apache.thrift:libthrift", "org.apache.avro:avro",
    "com.esotericsoftware:kryo", "org.ehcache:ehcache", "com.github.ben-manes.caffeine:caffeine",
    "org.infinispan:infinispan-core", "com.hazelcast:hazelcast", "org.apache.ignite:ignite-core",
    "mysql:mysql-connector-mxj", "com.microsoft.sqlserver:mssql-jdbc", "com.ibm.db2:jcc",
    "org.hsqldb:hsqldb", "org.apache.derby:derby", "org.firebirdsql.jdbc:jaybird",
]
GITHUB_QUERIES = ["pdf", "license compliance", "game engine", "orm", "pdf library language:java",
                  "spreadsheet", "kernel", "font"]


async def get_json(client: httpx.AsyncClient, url: str, sem: asyncio.Semaphore, **kw):
    async with sem:
        try:
            r = await client.get(url, **kw)
            return r.json() if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None


async def pypi(client, sem, seen):
    top = (await client.get("https://hugovk.github.io/top-pypi-packages/top-pypi-packages-30-days.min.json")).json()
    names = [row["project"] for row in top["rows"][:PYPI_TOP]]
    datas = await asyncio.gather(*(get_json(client, f"https://pypi.org/pypi/{n}/json", sem) for n in names))
    for name, data in zip(names, datas, strict=True):
        if data:
            info = data["info"]
            seen[info.get("license_expression") or _license_from_info(info)].append(("pypi", name))


async def npm(client, sem, seen):
    results = await asyncio.gather(*(get_json(client, "https://registry.npmjs.org/-/v1/search", sem,
                                              params={"text": t, "size": 250}) for t in NPM_TOPICS))
    for res in results:
        for o in (res or {}).get("objects", []):
            p = o["package"]
            lic = p.get("license")
            if isinstance(lic, dict):
                lic = lic.get("type")
            seen[lic].append(("npm", p["name"]))


async def depsdev_batch(client, system: str, keys: list[tuple[str, str]]) -> dict[str, list[str]]:
    reqs = [{"versionKey": {"system": system, "name": n, "version": v}} for n, v in keys]
    out, token = {}, None
    while True:  # the response comes back in pages
        body = {"requests": reqs, **({"pageToken": token} if token else {})}
        data = (await client.post("https://api.deps.dev/v3alpha/versionbatch", json=body)).json()
        for resp in data.get("responses", []):
            v = resp.get("version") or {}
            out[resp["request"]["versionKey"]["name"]] = [d.get("license") for d in v.get("licenseDetails", [])]
        token = data.get("nextPageToken")
        if not token:
            return out


async def crates(client, sem, seen):
    """Raw `license` strings straight from crates.io (deps.dev normalises their order)."""
    names = []
    for page in (1, 2):
        r = await client.get("https://crates.io/api/v1/crates",
                             params={"sort": "downloads", "per_page": 100, "page": page})
        names += [c["name"] for c in r.json()["crates"]]
        await asyncio.sleep(1)
    for name in names:  # crates.io asks for at most 1 request per second
        data = await get_json(client, f"https://crates.io/api/v1/crates/{name}", sem)
        versions = (data or {}).get("versions") or []
        if versions:
            seen[versions[0].get("license")].append(("crates.io", name))
        await asyncio.sleep(1)


async def maven(client, sem, seen):
    async def default_version(name):
        d = await get_json(client, f"https://api.deps.dev/v3/systems/maven/packages/{quote(name, safe='')}", sem)
        return next((v["versionKey"]["version"] for v in (d or {}).get("versions", []) if v.get("isDefault")), None)

    versions = await asyncio.gather(*(default_version(n) for n in MAVEN))
    keys = [(n, v) for n, v in zip(MAVEN, versions, strict=True) if v]
    for name, lics in (await depsdev_batch(client, "MAVEN", keys)).items():
        for lic in lics or [None]:
            seen[lic].append(("maven", name))


async def github(client, sem, seen):
    token = os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
    headers = {"Accept": "application/vnd.github+json", **({"Authorization": f"Bearer {token}"} if token else {})}
    for q in GITHUB_QUERIES:
        data = await get_json(client, "https://api.github.com/search/repositories", sem, headers=headers,
                              params={"q": q, "per_page": 100})
        for item in (data or {}).get("items", []):
            lic = (item.get("license") or {}).get("spdx_id")
            seen[None if lic in (None, "NOASSERTION") else lic].append(("github", item["full_name"]))


async def main() -> None:
    seen: dict[str | None, list[tuple[str, str]]] = defaultdict(list)
    sem = asyncio.Semaphore(16)
    async with httpx.AsyncClient(timeout=30, follow_redirects=True, headers=UA) as client:
        for fn in (pypi, npm, crates, maven, github):
            before = len(seen)
            await fn(client, sem, seen)
            print(f"{fn.__name__}: +{len(seen) - before} distinct strings (total {len(seen)})")

    rows = []
    for raw, hits in seen.items():
        raw_s = "" if raw is None else raw
        if len(raw_s) > MAX_LEN:
            continue
        sources = sorted({s for s, _ in hits})
        rows.append({"raw": raw_s, "sources": "|".join(sources), "count": len(hits),
                     "examples": "|".join(dict.fromkeys(n for _, n in hits))[:200]})
    rows.sort(key=lambda r: (-r["count"], r["raw"]))
    with open(HERE / "raw_strings.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["raw", "sources", "count", "examples"])
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {len(rows)} distinct strings to raw_strings.csv")


if __name__ == "__main__":
    asyncio.run(main())
