"""Decomposers (task 2.10): the OpenAI-compatible client, JSON parsing and provider selection. No network."""

import json
import re
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from wheeling import cli
from wheeling.decompose import (
    OPENAI_URL,
    AnthropicDecomposer,
    DecomposerError,
    OpenAIDecomposer,
    load_components,
    make_decomposer,
    make_model,
    parse_llm_json,
)

OLLAMA = "http://localhost:11434/v1"
ANSWER = {"components": [
    {"id": "pdf", "name": "PDF rendering", "description": "Render invoices", "keywords": ["pdf", "invoice"],
     "suggested_packages": ["weasyprint"], "must_have": True},
    {"id": "mail", "name": "Email", "description": "Send them", "keywords": ["smtp"]},
]}


def completion(content: str) -> dict:
    return {"id": "x", "object": "chat.completion",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}]}


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for var in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "WHEELING_MODEL", "WHEELING_PROVIDER",
                "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(var, raising=False)


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("text", [
    json.dumps(ANSWER),
    f"```json\n{json.dumps(ANSWER)}\n```",
    f"Here you go:\n{json.dumps(ANSWER)}\nGood luck!",
    f"<think>The user wants {{components}}... let me think {{hard}}.</think>\n{json.dumps(ANSWER)}",
])
def test_parse_llm_json(text):
    d = parse_llm_json(text, "invoices", "python")
    assert [c.id for c in d.components] == ["pdf", "mail"] and d.stack == "python"
    assert d.components[1].must_have is True and d.components[1].suggested_packages == []


def test_parse_llm_json_without_json():
    with pytest.raises(ValueError, match="no JSON object"):
        parse_llm_json("I can't help with that.", "x", "python")


def test_load_components_flags_win(tmp_path):
    f = tmp_path / "c.yaml"
    f.write_text("idea: from file\nstack: typescript\ncomponents:\n  - {id: a, name: A, description: a}\n")
    assert load_components(f).stack == "typescript"
    d = load_components(f, idea="from flag", stack="python")
    assert (d.idea, d.stack) == ("from flag", "python")


# --------------------------------------------------------------------------- #
# OpenAI-compatible client
# --------------------------------------------------------------------------- #
def test_openai_request(respx_mock):
    route = respx_mock.post(f"{OPENAI_URL}/chat/completions").respond(200, json=completion(json.dumps(ANSWER)))
    d = OpenAIDecomposer(model="some-model", api_key="sk-test").decompose("An invoicing app", "python")
    assert len(d.components) == 2
    req = route.calls.last.request
    body = json.loads(req.content)
    assert req.headers["Authorization"] == "Bearer sk-test"
    assert body["model"] == "some-model" and body["response_format"] == {"type": "json_object"}
    assert "An invoicing app" in body["messages"][0]["content"] and "Stack: python" in body["messages"][0]["content"]


def test_plain_completion_has_no_json_mode(respx_mock):
    """The smoke-test writer asks for code, not JSON."""
    route = respx_mock.post(f"{OLLAMA}/chat/completions").respond(200, json=completion("```python\nx\n```"))
    model = make_model("openai", "qwen3", OLLAMA)
    assert model.complete("Write a test") == "```python\nx\n```"
    body = json.loads(route.calls.last.request.content)
    assert "response_format" not in body and body["messages"][0]["content"] == "Write a test"


def test_anthropic_needs_a_key():
    with pytest.raises(DecomposerError, match="Set ANTHROPIC_API_KEY"):
        AnthropicDecomposer()


def test_anthropic_with_a_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    assert AnthropicDecomposer().model == "claude-sonnet-5-5"


def test_local_server_from_the_environment_needs_no_key(respx_mock, monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", OLLAMA + "/")
    monkeypatch.setenv("WHEELING_MODEL", "qwen3")
    route = respx_mock.post(f"{OLLAMA}/chat/completions").respond(200, json=completion(json.dumps(ANSWER)))
    OpenAIDecomposer().decompose("x", "python")
    assert "Authorization" not in route.calls.last.request.headers
    assert json.loads(route.calls.last.request.content)["model"] == "qwen3"


def test_server_without_json_mode_is_retried_without_it(respx_mock):
    route = respx_mock.post(f"{OLLAMA}/chat/completions")
    route.side_effect = [httpx.Response(400, json={"error": {"message": "response_format is not supported"}}),
                         httpx.Response(200, json=completion(json.dumps(ANSWER)))]
    OpenAIDecomposer(model="m", base_url=OLLAMA).decompose("x", "python")
    assert route.call_count == 2 and "response_format" not in json.loads(route.calls.last.request.content)


@pytest.mark.parametrize("response,message", [
    (httpx.Response(401, json={"error": {"message": "bad key"}}), "rejected the API key (HTTP 401)"),
    (httpx.Response(404, json={"error": {"message": "model 'nope' not found"}}), "HTTP 404: model 'nope' not found"),
    (httpx.Response(500, text="boom"), "HTTP 500: boom"),
    (httpx.Response(200, json={"unexpected": True}), "didn't return a chat completion"),
    (httpx.Response(200, json=completion("Sorry, no.")), "wasn't the component list"),
    (httpx.Response(200, json=completion('{"parts": []}')), "wasn't the component list"),
])
def test_server_errors_are_explained(respx_mock, response, message):
    respx_mock.post(f"{OLLAMA}/chat/completions").mock(return_value=response)
    with pytest.raises(DecomposerError, match=re.escape(message)):
        OpenAIDecomposer(model="m", base_url=OLLAMA).decompose("x", "python")


@pytest.mark.parametrize("exc,message", [(httpx.ConnectError("refused"), "is the server running"),
                                         (httpx.ReadTimeout("slow"), "took too long")])
def test_unreachable_server(respx_mock, exc, message):
    respx_mock.post(f"{OLLAMA}/chat/completions").mock(side_effect=exc)
    with pytest.raises(DecomposerError, match=message):
        OpenAIDecomposer(model="m", base_url=OLLAMA).decompose("x", "python")


def test_model_is_required():
    with pytest.raises(DecomposerError, match="--model or WHEELING_MODEL"):
        OpenAIDecomposer(base_url=OLLAMA)


def test_openai_itself_needs_a_key():
    with pytest.raises(DecomposerError, match="OPENAI_API_KEY"):
        OpenAIDecomposer(model="m")


def test_provider_selection(monkeypatch):
    assert isinstance(make_decomposer("openai", "m", OLLAMA), OpenAIDecomposer)
    monkeypatch.setenv("WHEELING_PROVIDER", "OpenAI")
    assert isinstance(make_decomposer(model="m", base_url=OLLAMA), OpenAIDecomposer)
    with pytest.raises(DecomposerError, match="Unknown provider 'gemini'"):
        make_decomposer("gemini")


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
runner = CliRunner()


def test_cli_decompose_with_openai_provider(respx_mock, tmp_path):
    respx_mock.post(f"{OLLAMA}/chat/completions").respond(200, json=completion(json.dumps(ANSWER)))
    out = tmp_path / "components.json"
    r = runner.invoke(cli.app, ["decompose", "An invoicing app", "--provider", "openai", "--model", "qwen3",
                                "--base-url", OLLAMA, "--out", str(out)])
    assert r.exit_code == 0, r.output
    assert [c["id"] for c in json.loads(Path(out).read_text())["components"]] == ["pdf", "mail"]


def test_cli_plan_with_openai_provider(respx_mock, tmp_path, monkeypatch):
    respx_mock.post(f"{OLLAMA}/chat/completions").respond(200, json=completion(json.dumps(ANSWER)))
    seen = {}

    async def fake_build_plan(d, target_license="MIT", **kw):
        from wheeling.models import BuildPlan
        seen["components"] = [c.id for c in d.components]
        return BuildPlan(idea=d.idea, stack=d.stack, target_license=target_license, components=[])

    monkeypatch.setattr(cli, "build_plan", fake_build_plan)
    monkeypatch.chdir(tmp_path)
    r = runner.invoke(cli.app, ["plan", "An invoicing app", "--provider", "openai", "-m", "qwen3",
                                "--base-url", OLLAMA])
    assert r.exit_code == 0, r.output
    assert seen["components"] == ["pdf", "mail"]


def test_cli_explains_a_missing_model():
    r = runner.invoke(cli.app, ["decompose", "x", "--provider", "openai", "--base-url", OLLAMA])
    assert r.exit_code == 1 and "Error: Name a model with --model or WHEELING_MODEL" in r.output
