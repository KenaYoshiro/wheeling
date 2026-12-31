"""The published plan schema (task 5.4): schema/v1/plan.json matches the models, and plans match it."""

import json
from pathlib import Path

import jsonschema
import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from wheeling import cli
from wheeling.decompose import load_components
from wheeling.models import SCHEMA_VERSION, BuildPlan, Candidate, Integration, IntegrationAttempt, Source, utcnow
from wheeling.pipeline import build_plan
from wheeling.planfile import BadPlan, load_plan
from wheeling.schema import SCHEMA_ID, plan_schema

ROOT = Path(__file__).parent.parent
FILE = ROOT / "schema" / f"v{SCHEMA_VERSION}" / "plan.json"
PUBLISHED = json.loads(FILE.read_text(encoding="utf-8"))
OLD_PLAN = (Path(__file__).parent / "fixtures" / "plan_v0.4.0.json").read_text(encoding="utf-8")


def validate(plan: dict) -> None:
    jsonschema.Draft202012Validator(PUBLISHED).validate(plan)


class OnePackage:
    name = "one"

    async def search(self, component, stack, limit=5):
        if component.id == "payments":
            return []
        return [Candidate(source=Source.PYPI, name=f"{component.id}-{n}", url="https://pypi.org/project/x/",
                          license_raw=lic, is_package=True, monthly_downloads=10**6, latest_version="1.0",
                          last_activity=utcnow(), search_rank=n)
                for n, lic in enumerate(["MIT", "GPL-3.0-only", None])]


async def generated_plan() -> BuildPlan:
    d = load_components(ROOT / "examples" / "invoicing-saas.yaml")
    return await build_plan(d, "MIT", providers=[OnePackage()], check_repo_licences=False, check_advisories=False,
                            check_dependencies=False)


def test_published_schema_is_up_to_date():
    assert plan_schema() == PUBLISHED, (
        "The models changed. Check docs/formats.md on which changes are allowed, then run "
        f"`wheeling schema -o {FILE.relative_to(ROOT)}`.")


def test_schema_is_valid_and_points_to_itself():
    jsonschema.Draft202012Validator.check_schema(PUBLISHED)
    assert PUBLISHED["$id"] == SCHEMA_ID and SCHEMA_ID.endswith(FILE.relative_to(ROOT).as_posix())


async def test_generated_plans_match_the_schema():
    plan = await generated_plan()
    assert plan.reused and plan.to_write
    for status in ("passed", "failed", "skipped", "pending"):
        plan.components[0].integration = Integration(
            status=status, attempts=[IntegrationAttempt(candidate="pypi:x", step="call", ok=status == "passed")])
        data = json.loads(plan.model_dump_json())
        validate(data)
        assert data["schema_version"] == SCHEMA_VERSION


def test_a_plan_from_0_4_still_validates_and_loads():
    data = json.loads(OLD_PLAN)
    assert "schema_version" not in data
    validate(data)
    plan, _ = load_plan(OLD_PLAN)
    assert plan.schema_version == 1 and [c.status for c in plan.components] == ["reuse", "write"]


def test_unknown_fields_are_accepted():
    """Later releases may add optional fields without a new version."""
    data = json.loads(OLD_PLAN) | {"added_later": 1}
    validate(data)
    BuildPlan.model_validate(data)


def test_a_newer_format_is_refused_with_advice():
    data = json.loads(OLD_PLAN) | {"schema_version": SCHEMA_VERSION + 1}
    with pytest.raises(jsonschema.ValidationError):
        validate(data)
    with pytest.raises(BadPlan, match="upgrade wheeling"):
        load_plan(json.dumps(data))
    with pytest.raises(ValidationError):
        BuildPlan.model_validate(data)


def test_schema_command(tmp_path):
    runner = CliRunner()
    printed = runner.invoke(cli.app, ["schema"])
    assert printed.exit_code == 0 and json.loads(printed.stdout) == PUBLISHED
    out = tmp_path / "v1" / "plan.json"
    assert runner.invoke(cli.app, ["schema", "-o", str(out)]).exit_code == 0
    assert out.read_text(encoding="utf-8") == FILE.read_text(encoding="utf-8")
