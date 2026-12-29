"""Plans on disk, for the MCP tools (task 4.7).

A plan's JSON runs to tens of thousands of characters: too long for an agent to read, and slow and
error-prone to send back with every call. So the MCP tools save it here and hand out its path.

New plans go to wheeling's cache folder (``~/.cache/wheeling/plans``); a plan passed by path is
updated in place, like ``wheeling integrate plan.json`` does.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import tempfile
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from weakref import WeakValueDictionary

from pydantic import ValidationError

from wheeling.cache import default_cache_path
from wheeling.models import BuildPlan

# One lock per plan file: agents call tools in parallel, and two changes to one plan must not
# overwrite each other.
_locks: WeakValueDictionary[Path, asyncio.Lock] = WeakValueDictionary()


class BadPlan(Exception):
    """The plan given isn't one, or its file doesn't exist. The message says what to pass."""


def _parse(text: str, what: str) -> BuildPlan:
    try:
        return BuildPlan.model_validate_json(text)
    except ValidationError as e:
        first = e.errors()[0]
        where = ".".join(map(str, first["loc"])) or "the top level"
        raise BadPlan(f"{what} isn't a wheeling plan ({e.error_count()} problem(s), first: "
                      f"{first['msg']} at {where}).") from None


def load_plan(plan: str) -> tuple[BuildPlan, Path | None]:
    """A plan given as a file path or as its JSON, and the path if it was one."""
    if plan.lstrip().startswith("{"):
        return _parse(plan, "The JSON in `plan`"), None
    path = Path(plan.strip()).expanduser()
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        raise BadPlan(f"No readable plan file at '{plan.strip()[:300]}'. Pass the path build_reuse_plan returned, "
                      "or the plan's JSON.") from None
    return _parse(text, str(path)), path.resolve()


def _new_path(plan: BuildPlan) -> Path:
    slug = re.sub(r"[^a-z0-9]+", "-", plan.idea.lower()).strip("-")[:40].strip("-") or "plan"
    return default_cache_path().parent / "plans" / f"{slug}-{uuid.uuid4().hex[:8]}.json"


def _write(text: str, path: Path) -> Path:
    """Falls back to a temporary file when ``path`` can't be written, so minutes of work in the
    sandbox are never lost. Returns where the text went."""
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path
    fd, name = tempfile.mkstemp(prefix="plan-", suffix=path.suffix)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    return Path(name)


def save_plan(plan: BuildPlan, path: Path | None = None) -> Path:
    """Write the plan to ``path``, or to a new file in the cache folder."""
    return _write(plan.model_dump_json(indent=2), path or _new_path(plan))


def save_notices(markdown: str, plan: BuildPlan, path: Path | None = None) -> Path:
    """Write a plan's third-party notices next to its file: ``<plan>-notices.md``."""
    path = path or _new_path(plan)
    return _write(markdown, path.with_name(f"{path.stem}-notices.md"))


@asynccontextmanager
async def editing(plan: str) -> AsyncIterator[tuple[BuildPlan, Path | None]]:
    """``load_plan``, with other changes to the same file waiting until the block ends."""
    _, path = load_plan(plan)
    if path is None:
        yield load_plan(plan)
        return
    lock = _locks.setdefault(path, asyncio.Lock())
    async with lock:
        yield load_plan(plan)       # read again: an earlier call may have changed it
