import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _isolate_cache(tmp_path, monkeypatch):
    """Tests never touch the user's real cache, and the cache is off unless a test turns it on."""
    monkeypatch.setenv("WHEELING_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("WHEELING_NO_CACHE", "1")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)


@pytest.fixture
def recorded():
    """Load a recorded API response from tests/fixtures/."""
    return lambda name: json.loads((FIXTURES / name).read_text())
