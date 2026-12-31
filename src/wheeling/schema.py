"""The published JSON Schema of the plan (task 5.4): schema/v1/plan.json.

It's generated from the models, so it can't drift from what wheeling writes; a test compares the
file in the repository with ``plan_schema()``. After changing the models, regenerate it with
``wheeling schema -o schema/v1/plan.json`` and read docs/formats.md on which changes are allowed.
"""

from __future__ import annotations

from wheeling.models import SCHEMA_VERSION, BuildPlan

SCHEMA_ID = f"https://raw.githubusercontent.com/KenaYoshiro/wheeling/main/schema/v{SCHEMA_VERSION}/plan.json"


def plan_schema() -> dict:
    """JSON Schema (draft 2020-12) of a plan. Only fields without a default are required, so every
    plan of this version validates, including ones written before a field was added."""
    schema = BuildPlan.model_json_schema(mode="validation")
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": SCHEMA_ID, **schema,
            "title": "wheeling plan", "description": "A reuse plan written by `wheeling plan` or build_reuse_plan."}
