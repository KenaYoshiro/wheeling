# Contributing

Thanks for helping! The project is young, so small PRs are very welcome.

## Setup

```bash
git clone https://github.com/KenaYoshiro/wheeling && cd wheeling
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest && ruff check src tests
```

Tests run offline. Network providers are tested with fakes or `respx` mocks, so please don't
add tests that call real APIs.

## Good first contributions

- **Licence aliases**: found a licence string wheeling gets wrong? Add it to `_ALIASES` in
  `src/wheeling/licenses/spdx.py` with a test in `tests/test_licenses.py`. Run
  `python tests/test_license_dataset.py` to see what the normaliser still gets wrong on real
  strings, and raise the baseline in that test when you improve it. To add a string to the
  dataset, see [benchmark/licenses/README.md](benchmark/licenses/README.md).
- **Search providers**: crates.io, Go, Maven, GitLab, Codeberg (see `search/base.py`).
- **Benchmark ideas**: add realistic project ideas to `benchmark/ideas.yaml`. For a task that coding agents can be measured on,
  add its spec, hidden checks and a reference solution under `benchmark/tasks/`, and run
  `python benchmark/compare.py --self-test <id>` (needs Docker, costs nothing).
- **Docs**: `pip install -e ".[docs]" && mkdocs serve`.

## Licence rule changes

Licence rules affect real decisions, so PRs that change `licenses/compatibility.py` must:

1. cite a source (FSF, OSI, the licence text, or the licence steward's FAQ);
2. include a test for the new behaviour;
3. err on the conservative side when sources disagree.

## Conventions

- Python 3.11+, type hints everywhere, `ruff` for lint and imports.
- Add user-visible changes to `CHANGELOG.md` under *Unreleased*.
- Stages communicate only through the models in `models.py`. They are the published plan format: read
  [docs/formats.md](docs/formats.md) before changing them, then run `wheeling schema -o schema/v1/plan.json`.
- Providers must not raise on network errors (log and return `[]`).
- By contributing you agree your work is licensed under Apache-2.0.
