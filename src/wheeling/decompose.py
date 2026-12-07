"""Stage 1: break an idea into searchable components.

Two decomposers ship today:
- ``AnthropicDecomposer`` asks Claude to split the idea (needs ANTHROPIC_API_KEY
  and ``pip install wheeling[llm]``).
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

import yaml

from wheeling.models import Component, Decomposition

DEFAULT_MODEL = os.getenv("WHEELING_MODEL", "claude-sonnet-5-5")

PROMPT = """You are a senior software architect. Break the project idea below into the
independent technical components it needs, so each can be searched for in open-source
ecosystems before anyone writes code.

Rules:
- 3 to 12 components. Each must be something a library or repo could plausibly provide
  (e.g. "PDF generation", "OAuth login", "background job queue"). Skip glue code and UI copy.
- keywords: 2-4 short search terms a developer would type into GitHub search.
- suggested_packages: up to 4 well-known {stack} packages you are confident exist. Leave the
  list empty if unsure; every name will be verified and invented names are discarded.
- must_have: false for nice-to-have features.

Stack: {stack}
Idea: {idea}

Reply with JSON only, no prose:
{{"components": [{{"id": "slug", "name": "...", "description": "...", "keywords": ["..."],
"suggested_packages": ["..."], "must_have": true}}]}}"""


class Decomposer(Protocol):
    def decompose(self, idea: str, stack: str) -> Decomposition: ...


class AnthropicDecomposer:
    def __init__(self, model: str = DEFAULT_MODEL, api_key: str | None = None):
        try:
            import anthropic
        except ImportError as e:  # pragma: no cover
            raise RuntimeError("Install the LLM extra: pip install 'wheeling[llm]'") from e
        self.client = anthropic.Anthropic(api_key=api_key)
        self.model = model

    def decompose(self, idea: str, stack: str) -> Decomposition:
        msg = self.client.messages.create(
            model=self.model, max_tokens=4000,
            messages=[{"role": "user", "content": PROMPT.format(idea=idea, stack=stack)}],
        )
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        return parse_llm_json(text, idea, stack)


def parse_llm_json(text: str, idea: str, stack: str) -> Decomposition:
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
