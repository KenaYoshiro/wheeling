"""Smoke-test generation (task 4.3): reading the model's answer, fetching READMEs, and the
in-container runners, which run here on harmless standard-library tests only."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from wheeling.integrate.smoke import README_CHARS, extract_code, fetch_readme, file_name

SCRIPTS = Path(__file__).parent.parent / "src/wheeling/integrate/scripts"

PY = "import json\n\n\ndef test_smoke():\n    assert json.loads('[1]') == [1]\n"
JS = ("import test from 'node:test';\nimport assert from 'node:assert/strict';\n\n"
      "test('smoke', () => { assert.equal(JSON.parse('[1]')[0], 1); });\n")


# --------------------------------------------------------------------------- #
# Reading the answer
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("answer", [
    f"```python\n{PY}```",
    f"Sure! Here is the test:\n\n```py\n{PY}```\n\nIt checks parsing.",
    f"<think>maybe ```python\nx = 1\n```</think>\n```python\n{PY}```",
    PY,                                                     # no fence at all
])
def test_python_test_is_extracted(answer):
    assert extract_code(answer, "pypi") == PY


@pytest.mark.parametrize("answer", [
    "I can't write a test for this package.",
    "```python\ndef test_smoke(:\n    pass\n```",              # syntax error
    "```python\nimport json\nprint(json.dumps(1))\n```",        # no test function
    "```python\n" + "x = 1\n" * 70 + "def test_smoke():\n    pass\n```",   # far too long
    "",
])
def test_unusable_python_answers(answer):
    assert extract_code(answer, "pypi") is None


def test_javascript_test_is_extracted():
    assert extract_code(f"```javascript\n{JS}```", "npm") == JS
    assert extract_code("```js\nconsole.log(1)\n```", "npm") is None


def test_file_names():
    assert file_name("PyJWT", "pypi") == "test_smoke_pyjwt.py"
    assert file_name("fastapi-mail", "pypi") == "test_smoke_fastapi_mail.py"
    assert file_name("@sindresorhus/slugify", "npm") == "sindresorhus_slugify.test.mjs"


# --------------------------------------------------------------------------- #
# READMEs
# --------------------------------------------------------------------------- #
async def test_pypi_readme_of_the_version(respx_mock):
    respx_mock.get("https://pypi.org/pypi/rq/3.0.1/json").respond(json={"info": {"description": "# RQ\n" * 5000}})
    async with httpx.AsyncClient() as c:
        text = await fetch_readme(c, "pypi", "rq", "3.0.1")
    assert text.startswith("# RQ") and len(text) == README_CHARS


async def test_pypi_readme_falls_back_to_the_latest(respx_mock):
    respx_mock.get("https://pypi.org/pypi/rq/9.9/json").respond(404)
    respx_mock.get("https://pypi.org/pypi/rq/json").respond(json={"info": {"description": "Use rq."}})
    async with httpx.AsyncClient() as c:
        assert await fetch_readme(c, "pypi", "rq", "9.9") == "Use rq."


async def test_pypi_without_a_readme(respx_mock):
    respx_mock.get("https://pypi.org/pypi/x/json").respond(json={"info": {"description": "UNKNOWN"}})
    async with httpx.AsyncClient() as c:
        assert await fetch_readme(c, "pypi", "x", None) is None


async def test_npm_readme_of_a_scoped_package(respx_mock):
    route = respx_mock.get("https://registry.npmjs.org/@scope%2Fpkg").respond(json={"readme": "# pkg"})
    async with httpx.AsyncClient() as c:
        assert await fetch_readme(c, "npm", "@scope/pkg", "1.0.0") == "# pkg"
    assert route.called


@pytest.mark.parametrize("response", [
    httpx.Response(200, json={"readme": "ERROR: No README data found!"}),
    httpx.Response(404),
    httpx.Response(200, text="not json"),
])
async def test_npm_without_a_readme(respx_mock, response):
    respx_mock.get("https://registry.npmjs.org/zod").mock(return_value=response)
    async with httpx.AsyncClient() as c:
        assert await fetch_readme(c, "npm", "zod", None) is None


async def test_unreachable_registry(respx_mock):
    respx_mock.get("https://pypi.org/pypi/x/json").mock(side_effect=httpx.ConnectError("down"))
    async with httpx.AsyncClient() as c:
        assert await fetch_readme(c, "pypi", "x", None) is None


async def test_other_sources_have_no_readme():
    assert await fetch_readme(None, "crates", "clap", None) is None


# --------------------------------------------------------------------------- #
# The runners (normally inside the sandbox)
# --------------------------------------------------------------------------- #
def _run(runner: list[str], tmp_path: Path, tests: dict[str, str], suffix: str, timeout="5") -> dict:
    paths = {}
    for name, code in tests.items():
        f = tmp_path / f"{name}{suffix}"
        f.write_text(code)
        paths[name] = str(f)
    (tmp_path / "spec.json").write_text(json.dumps({"tests": paths}))
    subprocess.run([*runner, str(tmp_path / "spec.json"), str(tmp_path / "out.json"), timeout],
                   check=True, timeout=60)
    return json.loads((tmp_path / "out.json").read_text())


def test_python_runner(tmp_path):
    results = _run([sys.executable, str(SCRIPTS / "py_smoke.py")], tmp_path, {
        "good": PY,
        "wrong": "def test_smoke():\n    assert 1 + 1 == 3, 'maths'\n",
        "empty": "x = 1\n",
        "slow": "import time\n\n\ndef test_smoke():\n    time.sleep(10)\n",
        "writes": "from pathlib import Path\n\n\ndef test_smoke():\n    Path('out.txt').write_text('x')\n",
    }, ".py", timeout="1")
    assert results["good"] == {"ok": True, "seconds": results["good"]["seconds"], "output": ""}
    assert not results["wrong"]["ok"] and "AssertionError: maths" in results["wrong"]["output"]
    assert "defines no test function" in results["empty"]["output"]
    assert results["slow"]["output"] == "The smoke test took longer than 1 s."
    assert results["writes"]["ok"]                    # the working folder is a fresh one in /tmp
    assert not (Path.cwd() / "out.txt").exists()


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_node_runner(tmp_path):
    results = _run(["node", str(SCRIPTS / "node_smoke.mjs")], tmp_path, {
        "good": JS,
        "wrong": JS.replace("1); });", "2); });"),
    }, ".test.mjs")
    assert results["good"]["ok"] and results["good"]["output"] == ""
    assert not results["wrong"]["ok"] and "Expected values to be strictly equal" in results["wrong"]["output"]
