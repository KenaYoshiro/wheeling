"""Smoke (call) tests: one small generated test per pick (task 4.3, ADR 002 section 3).

The LLM gets the package's name, version and README and writes one test of the main documented
use: a pytest function for Python, a ``node:test`` file for JavaScript. Generating happens here on
the host; only the test file goes into the sandbox, where it runs with the network off. A failing
test is regenerated once with the failure output, because the test may be what's wrong.

Every prompt and answer is written to the sandbox folder (``.wheeling/smoke/``), so ``--keep``
shows exactly what the model was asked and said.
"""

from __future__ import annotations

import ast
import asyncio
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

import httpx

from wheeling.decompose import DecomposerError, TextModel
from wheeling.models import BuildPlan

README_CHARS = 12_000                 # enough for the usage section of nearly every README
MAX_LINES = 60                        # the prompt asks for 30; longer answers are rejected
OUTPUT_CHARS = 3_000                  # failure output sent back when regenerating
CONCURRENT = 4                        # LLM calls at once


@dataclass(frozen=True)
class Language:
    name: str
    framework: str
    stdlib: str
    tmp: str
    suffix: str


PYTHON = Language(
    name="Python",
    framework="A plain pytest file: one function named `test_smoke` with no arguments and no fixtures, "
              "using plain `assert`. Don't import pytest. Synchronous code only (use asyncio.run if the "
              "API is async).",
    stdlib="Python",
    tmp="tempfile.mkdtemp()",
    suffix=".py",
)
NODE = Language(
    name="JavaScript",
    framework="A plain JavaScript ES module run with `node --test` (no TypeScript syntax): "
              "`import test from 'node:test'`, `import assert from 'node:assert/strict'`, the package "
              "imported by its name, and one `test('smoke', async () => { ... })`.",
    stdlib="Node.js",
    tmp="fs.mkdtempSync(path.join(os.tmpdir(), 'smoke-'))",
    suffix=".test.mjs",
)
LANGUAGES = {"pypi": PYTHON, "npm": NODE}

PROMPT = """Write one smoke test for the {language} package `{name}` (version {version}), using its \
README below.

The test proves the package works for its main documented use: it makes one real call to the
package's API and checks the result with an assertion.

Rules:
- {framework}
- At most 30 lines. Import only the package itself and the {stdlib} standard library.
- The network is turned off: no HTTP requests, servers, API keys or user input. If the main use
  needs the network or credentials, test an offline part of the API instead (building a request,
  parsing, validating, rendering, serialising...).
- Write files only inside a temporary directory ({tmp}).
- It must finish within a few seconds.
- Use only calls shown in the README, or ones you are certain exist in this version.

Reply with the test file in one fenced code block and nothing else.

README of {name} {version}:
<readme>
{readme}
</readme>
"""

RETRY = """

Your previous test failed in the sandbox.

Test:
```
{test}
```

Output:
```
{output}
```

Write a corrected test. If the output shows a call that doesn't exist or behaves differently,
use another documented call."""


def file_name(name: str, source: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_").lower() or "pick"
    lang = LANGUAGES[source]
    return f"test_smoke_{safe}{lang.suffix}" if lang is PYTHON else f"{safe}{lang.suffix}"


def extract_code(text: str, source: str) -> str | None:
    """The test file in the model's answer, or None when there isn't a usable one."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    blocks = re.findall(r"```[\w+.-]*[ \t]*\n(.*?)```", text, re.S)
    code = (blocks[0] if blocks else text).strip()
    if not code or len(code.splitlines()) > MAX_LINES:
        return None
    if LANGUAGES[source] is PYTHON:
        try:
            tree = ast.parse(code)
        except SyntaxError:
            return None
        if not any(isinstance(n, ast.FunctionDef) and n.name.startswith("test") for n in tree.body):
            return None
    elif "node:test" not in code or "test(" not in code:
        return None
    return code + "\n"


async def fetch_readme(client: httpx.AsyncClient, source: str, name: str, version: str | None) -> str | None:
    """The README the registry shows for this version (PyPI's description, npm's readme)."""
    try:
        if source == "pypi":
            urls = ([f"https://pypi.org/pypi/{name}/{version}/json"] if version else []) + \
                   [f"https://pypi.org/pypi/{name}/json"]
            for url in urls:
                r = await client.get(url)
                if r.status_code == 200:
                    text = (r.json().get("info") or {}).get("description")
                    if text and text.strip() and text.strip() != "UNKNOWN":
                        return text[:README_CHARS]
            return None
        if source == "npm":
            r = await client.get(f"https://registry.npmjs.org/{quote(name, safe='@')}")
            if r.status_code == 200:
                text = r.json().get("readme")
                if text and text.strip() and not text.startswith("ERROR: No README"):
                    return text[:README_CHARS]
    except (httpx.HTTPError, ValueError, AttributeError):
        return None
    return None


class TestWriter(Protocol):
    """Writes a smoke test for a pick: (test, None), or (None, why there's none)."""

    __test__ = False   # not a pytest class

    async def write(self, source: str, name: str, version: str | None, *, log: Path | None = None,
                    previous: str | None = None, output: str | None = None) -> tuple[str | None, str | None]: ...


class GivenTests:
    """Smoke tests written by someone else, e.g. the coding agent calling wheeling over MCP: one per
    package name. A failing test isn't rewritten (there's nobody to ask), so it fails the pick."""

    def __init__(self, tests: dict[str, str]):
        self.tests = {k.lower(): v for k, v in tests.items()}

    async def write(self, source: str, name: str, version: str | None, *, log: Path | None = None,
                    previous: str | None = None, output: str | None = None) -> tuple[str | None, str | None]:
        if previous is not None:
            return None, "Given tests aren't rewritten."
        given = self.tests.get(name.lower())
        if given is None:
            return None, f"no smoke test was given for {name}."
        code = extract_code(given, source)
        if code is None:
            return None, f"the smoke test given for {name} isn't a usable test file."
        return code, None


def saved_tests(plan: BuildPlan) -> dict[str, str]:
    """The smoke tests that passed in earlier runs of this plan, by lower-case package name."""
    return {a.candidate.partition(":")[2].lower(): a.smoke_test
            for cp in plan.components if cp.integration
            for a in cp.integration.attempts if a.ok and a.smoke_test}


class SmokeWriter:
    """Writes smoke tests with an LLM. ``write`` returns (test, None) or (None, why there's none)."""

    def __init__(self, model: TextModel, client: httpx.AsyncClient):
        self.model = model
        self.client = client
        self._readmes: dict[tuple[str, str], str | None] = {}
        self._limit = asyncio.Semaphore(CONCURRENT)

    async def readme(self, source: str, name: str, version: str | None) -> str | None:
        key = (source, name)
        if key not in self._readmes:
            self._readmes[key] = await fetch_readme(self.client, source, name, version)
        return self._readmes[key]

    async def write(self, source: str, name: str, version: str | None, *, log: Path | None = None,
                    previous: str | None = None, output: str | None = None) -> tuple[str | None, str | None]:
        lang = LANGUAGES[source]
        readme = await self.readme(source, name, version)
        if not readme:
            return None, f"{name} has no README on {source} to write a call test from."
        prompt = PROMPT.format(language=lang.name, name=name, version=version or "latest",
                               framework=lang.framework, stdlib=lang.stdlib, tmp=lang.tmp, readme=readme)
        if previous is not None:
            prompt += RETRY.format(test=previous.strip(), output=(output or "no output")[-OUTPUT_CHARS:])
        async with self._limit:
            try:
                answer = await asyncio.to_thread(self.model.complete, prompt)
            except DecomposerError as e:
                return None, f"The LLM couldn't write a call test: {e}"
        if log is not None:
            log.parent.mkdir(parents=True, exist_ok=True)
            with log.open("a") as f:
                f.write(f"===== prompt\n{prompt}\n\n===== answer\n{answer}\n\n")
        code = extract_code(answer, source)
        if code is None:
            return None, "The LLM's answer had no usable test file."
        return code, None
