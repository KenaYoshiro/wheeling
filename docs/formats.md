# Plan format and stability

`wheeling plan`, and the MCP tools, save a plan as JSON. Other tools can rely on that format: it has a
published [JSON Schema](https://raw.githubusercontent.com/KenaYoshiro/wheeling/main/schema/v1/plan.json)
and a version number in the plan's `schema_version` field.

```bash
wheeling schema                    # print the schema of the version you have installed
wheeling schema -o plan.schema.json
```

To check a plan from Python (`pip install jsonschema`):

```python
import json, jsonschema

schema = json.load(open("plan.schema.json"))
plan = json.load(open("wheeling-plan.json"))
jsonschema.validate(plan, schema)
```

## What's in a plan

| Field | What it holds |
|---|---|
| `schema_version` | `1`. Plans from before wheeling 0.5 don't have the field; they are version 1 too. |
| `idea`, `stack`, `target_license` | What was planned, and your project's licence |
| `components[]` | One entry per component |
| `components[].status` | `reuse` or `write` |
| `components[].pick` | The chosen candidate with its licence, health, advisories, dependencies and `reuse_mode`; `null` if there is none |
| `components[].alternatives[]` | The other candidates, best first |
| `components[].integration` | What happened in the sandbox: `passed`, `failed`, `skipped` or `pending`, and every attempt |
| `compatibility[]` | Licence conflicts between picks, or with your licence (`error` or `warning`) |
| `obligations[]` | What the licences ask of you when you distribute the project |
| `warnings[]` | Searches or checks that failed. If there are any, the plan may be incomplete. |

The schema describes every field.

## What can change

| Change | Allowed in version 1? |
|---|---|
| A new optional field | Yes. Ignore fields you don't know. |
| A new value in `source` (another registry or forge) | Yes. Treat an unknown source as "somewhere else". |
| New wording in `reasons`, `warnings`, `obligations`, `note` and other text | Yes. Don't parse these. |
| Removing or renaming a field, changing its type or its meaning | No: that needs version 2. |
| A new required field, or a new value in `status`, `step`, `severity` or `reuse_mode` | No: that needs version 2. |

Every wheeling release reads all plans of its own format version, whichever release wrote them. A plan
in a newer format is refused with a message that says to upgrade, rather than read wrongly.

## Deprecation policy

This covers the plan format, the CLI (commands, options and exit codes) and the MCP server (tool names
and parameters).

**From 1.0:**

1. Something that will go away is marked deprecated first: in the changelog, in these docs, and with a
   warning when you use it.
2. It keeps working for at least two minor releases and at least three months after that.
3. It's removed only in a major version (2.0).
4. A new plan format version gets its own schema (`schema/v2/plan.json`). The old schema stays
   published, and that major version still reads plans in the previous format.

**Before 1.0 (now, in the beta):** a minor version (0.x) may still break the CLI or the MCP tools. Each
break is listed under *Breaking* in the
[changelog](https://github.com/KenaYoshiro/wheeling/blob/main/CHANGELOG.md). The plan format already follows
the rules above.

**Exceptions:** a security fix, or a licence verdict that turns out to be wrong, is corrected in the next
release. Verdicts, scores and picks aren't part of the format: they change as licences, packages and
wheeling's rules do.
