"""Stage 1: break an idea into searchable components.

Three ways to get components:
- ``AnthropicDecomposer`` asks Claude to split the idea (needs ANTHROPIC_API_KEY
  and ``pip install wheeling[llm]``).
- ``OpenAIDecomposer`` uses any OpenAI-compatible chat completions API: OpenAI
  itself, or a local or self-hosted server such as Ollama, LM Studio or vLLM
  (``OPENAI_BASE_URL``). No extra dependency.
- ``load_components`` reads a hand-written YAML/JSON file, so the tool is usable
  with no LLM at all and benchmarks are reproducible.

Add another provider by implementing the ``Decomposer`` protocol.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Protocol

import httpx
import yaml

from wheeling.models import Component, Decomposition

DEFAULT_MODEL = "claude-sonnet-5-5"   # Anthropic; WHEELING_MODEL overrides it
OPENAI_URL = "https://api.openai.com/v1"
PROVIDERS = ("anthropic", "openai")

PROMPT = """You are a senior software architect. Break the project idea below into the
independent technical components it needs, so each can be searched for in open-source
ecosystems before anyone writes code.

Rules:
- 3 to 12 components. Each must be something a library or repo could plausibly provide
  (e.g. "PDF generation", "OAuth login", "background job queue"). Skip glue code and UI copy.
- keywords: 2-4 short search terms a developer would type into GitHub search.
- suggested_packages: up to 4 well-known {stack} packages you are confident exist. Leave the
  list empty if unsure; every name will be verified and invented names are discarded.
  For Go, give full module paths (github.com/spf13/cobra); for Java and Kotlin, groupId:artifactId
  (com.squareup.okhttp3:okhttp).
- must_have: false for nice-to-have features.

Stack: {stack}
Idea: {idea}

Reply with JSON only, no prose:
{{"components": [{{"id": "slug", "name": "...", "description": "...", "keywords": ["..."],
"suggested_packages": ["..."], "must_have": true}}]}}"""


class Decomposer(Protocol):
    def decompose(self, idea: str, stack: str) -> Decomposition: ...


class TextModel(Protocol):
    """A chat model that answers one prompt with text. Both decomposers are one; the smoke-test
    writer (integrate/smoke.py) uses the same clients."""

    def complete(self, prompt: str) -> str: ...


class DecomposerError(RuntimeError):
    """The LLM couldn't be used: the message says what to fix."""


class AnthropicDecomposer:
    def __init__(self, model: str | None = None, api_key: str | None = None):
        try:
            import anthropic
        except ImportError:  # pragma: no cover
            raise DecomposerError("The Anthropic provider needs the LLM extra: pip install 'wheeling[llm]'. "
                                  "Or use --provider openai.") from None
        api_key = api_key or os.getenv("ANTHROPIC_API_KEY")
        if not api_key and not os.getenv("ANTHROPIC_AUTH_TOKEN"):
            raise DecomposerError("Set ANTHROPIC_API_KEY, or use --provider openai (works with local servers "
                                  "such as Ollama).")
        self._errors = (anthropic.APIError,)
        self.client = anthropic.Anthropic(api_key=api_key)
        self.model = model or os.getenv("WHEELING_MODEL") or DEFAULT_MODEL

    def complete(self, prompt: str) -> str:
        try:
            msg = self.client.messages.create(model=self.model, max_tokens=4000,
                                              messages=[{"role": "user", "content": prompt}])
        except self._errors as e:  # pragma: no cover - needs the API
            raise DecomposerError(f"Claude API error: {e}") from None
        return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")

    def decompose(self, idea: str, stack: str) -> Decomposition:
        return parse_llm_json(self.complete(PROMPT.format(idea=idea, stack=stack)), idea, stack)


class OpenAIDecomposer:
    """Any OpenAI-compatible ``/chat/completions`` endpoint.

    ``base_url`` defaults to OPENAI_BASE_URL, then OpenAI's API. ``api_key`` defaults to
    OPENAI_API_KEY; local servers (Ollama: ``http://localhost:11434/v1``) usually need none.
    There's no default model: name the one your server serves (``--model`` or WHEELING_MODEL).
    """

    def __init__(self, model: str | None = None, base_url: str | None = None, api_key: str | None = None,
                 timeout: float = 180, client: httpx.Client | None = None):
        self.model = model or os.getenv("WHEELING_MODEL")
        self.base_url = (base_url or os.getenv("OPENAI_BASE_URL") or OPENAI_URL).rstrip("/")
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        if not self.model:
            raise DecomposerError("Name a model with --model or WHEELING_MODEL (for example the name your "
                                  "server lists under /models).")
        if not self.api_key and self.base_url == OPENAI_URL:
            raise DecomposerError("Set OPENAI_API_KEY, or point OPENAI_BASE_URL (--base-url) at a local server "
                                  "such as Ollama.")
        self.client = client or httpx.Client(timeout=timeout)

    def complete(self, prompt: str, json_mode: bool = False) -> str:
        body: dict = {"model": self.model, "temperature": 0.2, "messages": [{"role": "user", "content": prompt}]}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        r = self._post(body)
        if r.status_code == 400 and "response_format" in r.text:
            body.pop("response_format")      # some servers don't support JSON mode; the prompt asks for JSON anyway
            r = self._post(body)
        if r.status_code in (401, 403):
            raise DecomposerError(f"{self.base_url} rejected the API key (HTTP {r.status_code}).")
        if r.status_code != 200:
            raise DecomposerError(f"{self.base_url} answered HTTP {r.status_code}: {_message(r)}")
        try:
            return r.json()["choices"][0]["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError):
            raise DecomposerError(f"{self.base_url} didn't return a chat completion.") from None

    def decompose(self, idea: str, stack: str) -> Decomposition:
        text = self.complete(PROMPT.format(idea=idea, stack=stack), json_mode=True)
        try:
            return parse_llm_json(text, idea, stack)
        except (ValueError, KeyError, TypeError) as e:
            raise DecomposerError(f"The model's answer wasn't the component list wheeling asked for ({e}).") from None

    def _post(self, body: dict) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        try:
            return self.client.post(f"{self.base_url}/chat/completions", json=body, headers=headers)
        except httpx.TimeoutException:
            raise DecomposerError(f"{self.base_url} took too long to answer; local models can be slow, "
                                  "try a smaller one.") from None
        except httpx.HTTPError as e:
            raise DecomposerError(f"Couldn't reach {self.base_url} ({type(e).__name__}); is the server "
                                  "running?") from None


def _message(r: httpx.Response) -> str:
    try:
        err = r.json().get("error")
        return str(err.get("message") if isinstance(err, dict) else err or r.text[:200])
    except (ValueError, AttributeError):
        return r.text[:200]


def make_decomposer(provider: str | None = None, model: str | None = None,
                    base_url: str | None = None) -> Decomposer:
    """The decomposer for ``provider`` (default: WHEELING_PROVIDER, then anthropic)."""
    provider = (provider or os.getenv("WHEELING_PROVIDER") or "anthropic").lower()
    if provider == "anthropic":
        return AnthropicDecomposer(model)
    if provider == "openai":
        return OpenAIDecomposer(model, base_url)
    raise DecomposerError(f"Unknown provider '{provider}': use one of {', '.join(PROVIDERS)}.")


def make_model(provider: str | None = None, model: str | None = None, base_url: str | None = None) -> TextModel:
    """The same clients as ``make_decomposer``, for prompts other than decomposing."""
    return make_decomposer(provider, model, base_url)  # type: ignore[return-value]


def parse_llm_json(text: str, idea: str, stack: str) -> Decomposition:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)   # reasoning models (e.g. via Ollama)
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        raise ValueError("Decomposer returned no JSON object")
    data = json.loads(match.group(0))
    return Decomposition(idea=idea, stack=stack, components=[Component(**c) for c in data["components"]])


def load_components(path: str | Path, idea: str | None = None, stack: str | None = None) -> Decomposition:
    """Load a decomposition from YAML or JSON. CLI flags override file values."""
    data = yaml.safe_load(Path(path).read_text())
    return Decomposition(
        idea=idea or data.get("idea", ""),
        stack=stack or data.get("stack", "python"),
        components=[Component(**c) for c in data["components"]],
    )
